#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0 OR LGPL-2.1-or-later
"""Tests for commit-alias.py: an id a map lists as old is dead unless a branch
or tag reaches it, and an id a map withdrew is a state of its own.

Each case builds a throwaway repository (`--template=`, so no hook from the
machine runs) holding commits A, B, C; rewrites main with plumbing to A then C'
(parent A); and writes a map saying B goes to 40 zeros and C goes to C'. No gc
runs, so B and C stay as objects: presence must not decide liveness.

TOOL overrides the tool under test (default: the commit-alias.py beside this
file). Run: python3 tools/test-commit-alias.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = os.environ.get("TOOL") or str(Path(__file__).resolve().parent / "commit-alias.py")
NULL = "0" * 40
MAPNAME = "test.commit-map"
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def git(repo, *args, stdin=None):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=ENV, input=stdin)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr}")
    return r.stdout.strip()


def tool(repo, *args, stdin=None):
    r = subprocess.run([sys.executable, TOOL, *args], cwd=repo, capture_output=True, text=True,
                       env=ENV, input=stdin, timeout=30)
    return r.returncode, r.stdout, r.stderr


class Rewritten(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="alias-liveness-"))
        self.repo = self.tmp / "repo"
        subprocess.run(["git", "init", "-q", "--template=", "-b", "main", str(self.repo)], check=True, env=ENV)
        for name in "ABC":
            git(self.repo, "commit", "-q", "--allow-empty", "-m", f"commit {name}")
            setattr(self, name, git(self.repo, "rev-parse", "HEAD"))
        tree = git(self.repo, "rev-parse", f"{self.C}^{{tree}}")
        self.C2 = git(self.repo, "commit-tree", tree, "-p", self.A, "-m", "commit C prime")
        git(self.repo, "update-ref", "refs/heads/main", self.C2)
        (self.repo / "tools" / "history").mkdir(parents=True)
        (self.repo / "tools" / "history" / MAPNAME).write_text(
            f"old new\n{self.A} {self.A}\n{self.B} {NULL}\n{self.C} {self.C2}\n")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def stage(self, name, text):
        (self.repo / name).write_text(text)
        git(self.repo, "add", name)

    # a
    def test_a_rewritten_id_with_surviving_object_is_dead(self):
        rc, out, _ = tool(self.repo, "resolve", self.C[:7])
        self.assertRegex(out, rf"DEAD\s+now {self.C2[:7]}")

    # b
    def test_b_withdrawn_id_is_withdrawn(self):
        rc, out, _ = tool(self.repo, "resolve", self.B[:7])
        self.assertIn(f"WITHDRAWN by {MAPNAME}", out)
        self.assertNotIn(NULL[:7], out)
        self.assertNotIn("unknown", out)

    # c
    def test_c_stale_staged_refuses_rewritten_id(self):
        self.stage("note.md", f"see {self.C[:7]} for why\n")
        rc, out, _ = tool(self.repo, "stale", "--staged")
        self.assertEqual(rc, 1, out)
        self.assertIn(self.C2[:7], out)

    # d
    def test_d_stale_staged_refuses_withdrawn_id(self):
        self.stage("note.md", f"see {self.B[:7]} for why\n")
        rc, out, _ = tool(self.repo, "stale", "--staged")
        self.assertEqual(rc, 1, out)
        self.assertIn(self.B[:7], out)
        self.assertIn("withdrawn", out.lower())

    def test_d2_whole_tree_stale_reports_withdrawn(self):
        self.stage("note.md", f"see {self.B[:7]} for why\n")
        git(self.repo, "commit", "-q", "-m", "add note")
        rc, out, _ = tool(self.repo, "stale")
        self.assertEqual(rc, 1, out)
        self.assertIn("withdrawn", out.lower())

    # e
    def test_e_translate_rewrites_dead_and_lists_withdrawn(self):
        self.stage("c.md", f"cites {self.C[:7]}\n")
        self.stage("b.md", f"cites {self.B[:7]}\n")
        rc, out, _ = tool(self.repo, "translate")
        self.assertEqual((self.repo / "c.md").read_text(), f"cites {self.C2[:7]}\n")
        self.assertEqual((self.repo / "b.md").read_text(), f"cites {self.B[:7]}\n")
        self.assertIn("b.md", out)
        self.assertIn("withdrawn", out.lower())

    # f
    def test_f_a_branch_reaching_the_old_id_makes_it_live(self):
        git(self.repo, "branch", "keep", self.C)
        rc, out, _ = tool(self.repo, "resolve", self.C[:7])
        self.assertRegex(out, r"\blive\b")
        self.assertNotIn("DEAD", out)
        self.stage("note.md", f"see {self.C[:7]}\n")
        rc, out, _ = tool(self.repo, "stale", "--staged")
        self.assertEqual(rc, 0, out)

    def test_f2_a_tag_reaching_a_withdrawn_id_makes_it_live(self):
        git(self.repo, "tag", "keep", self.B)
        rc, out, _ = tool(self.repo, "resolve", self.B[:7])
        self.assertRegex(out, r"\blive\b")
        self.assertNotIn("WITHDRAWN", out)

    # g
    def test_g_alias_ok_line_is_not_refused(self):
        self.stage("note.md", f"the old id {self.C[:7]} alias-ok\nand {self.B[:7]} alias-ok\n")
        rc, out, _ = tool(self.repo, "stale", "--staged")
        self.assertEqual(rc, 0, out)

    # h
    def test_h_md5_and_unmapped_present_commit_are_left_alone(self):
        tree = git(self.repo, "rev-parse", f"{self.A}^{{tree}}")
        D = git(self.repo, "commit-tree", tree, "-m", "unmapped")
        md5 = "d41d8cd98f00b204e9800998ecf8427e"
        text = f"md5 {md5} and {D[:7]}\n"
        self.stage("n.md", text)
        rc, out, _ = tool(self.repo, "stale", "--staged")
        self.assertEqual(rc, 0, out)
        tool(self.repo, "translate")
        self.assertEqual((self.repo / "n.md").read_text(), text)
        rc, out, _ = tool(self.repo, "resolve", D[:7])
        self.assertRegex(out, r"\blive\b")

    # i
    def hook(self, command):
        payload = json.dumps({"tool_input": {"command": command}, "cwd": str(self.repo)})
        rc, out, _ = tool(self.repo, "hook", stdin=payload)
        self.assertEqual(rc, 0)
        return out

    def test_i_hook_names_the_live_id_for_a_rewritten_id(self):
        out = self.hook(f"git show {self.C[:7]}")
        self.assertIn(self.C2[:7], out)

    def test_i_hook_says_withdrawn_for_a_withdrawn_id(self):
        out = self.hook(f"git show {self.B[:7]}")
        self.assertIn("withdrawn", out.lower())

    def test_i_hook_is_silent_for_a_reachable_old_id(self):
        git(self.repo, "branch", "keep", self.C)
        self.assertEqual(self.hook(f"git show {self.C[:7]}"), "")

    # j, j2, k: a live commit named by a short id that also prefixes absent map ids
    def add_rows(self, *rows):
        with open(self.repo / "tools" / "history" / MAPNAME, "a") as f:
            for o, n in rows:
                f.write(f"{o} {n}\n")

    def assert_live_and_untouched(self, l7):
        rc, out, _ = tool(self.repo, "resolve", l7)
        self.assertRegex(out, r"\blive\b")
        self.assertNotIn("DEAD", out)
        self.assertNotIn("WITHDRAWN", out)
        text = f"see {l7}\n"
        self.stage("n.md", text)
        rc, out, _ = tool(self.repo, "stale", "--staged")
        self.assertEqual(rc, 0, out)
        tool(self.repo, "translate")
        self.assertEqual((self.repo / "n.md").read_text(), text)
        self.assertEqual(self.hook(f"git show {l7}"), "")

    def test_j_live_short_id_sharing_a_prefix_with_an_absent_old_id(self):
        l7 = self.C2[:7]
        self.add_rows((l7 + "f" * 33, self.A))
        self.assert_live_and_untouched(l7)

    def test_j2_the_same_with_a_withdrawn_absent_old_id(self):
        l7 = self.C2[:7]
        self.add_rows((l7 + "f" * 33, NULL))
        self.assert_live_and_untouched(l7)

    def test_k_two_absent_old_ids_sharing_the_prefix(self):
        l7 = self.C2[:7]
        self.add_rows((l7 + "e" * 33, self.A), (l7 + "f" * 33, NULL))
        self.assert_live_and_untouched(l7)

    # cost: a token no map knows must not cost a git subprocess
    def test_l_unknown_hex_costs_no_subprocess(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("commit_alias_under_test", TOOL)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        m = mod.AliasMap(self.repo)
        text = "\n".join(f"{i:032x}" for i in range(0x1000000, 0x1000000 + 50))
        calls = []
        real = mod.subprocess.run
        mod.subprocess.run = lambda *a, **k: (calls.append(a), real(*a, **k))[1]
        try:
            hits = mod.scan_blob(m, text)
        finally:
            mod.subprocess.run = real
        self.assertEqual(hits, {})
        self.assertEqual(len(calls), 0, f"{len(calls)} git calls for 50 unknown tokens")


if __name__ == "__main__":
    unittest.main()
