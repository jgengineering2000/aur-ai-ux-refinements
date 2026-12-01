#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Tests for git-scope.py: a repository is whatever git says it is, so a linked
worktree (its `.git` a file naming the git dir) is scoped and committed like a
checkout whose `.git` is a directory, and the tool's own files (the baseline
marker, the message) live in that worktree's git dir.

Each case builds a throwaway repository (`--template=`, so no hook from the
machine runs) with one commit, and, for the worktree cases, a linked worktree
of it. TOOL overrides the tool under test (default: the git-scope.py beside
this file). Run: python3 tools/test-git-scope.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = os.environ.get("TOOL") or str(Path(__file__).resolve().parent / "git-scope.py")
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def git(cwd, *args):
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env=ENV)
    if r.returncode:
        raise AssertionError(f"git {' '.join(args)}: {r.stderr}")
    return r.stdout


def scope(cwd, *args, stdin=None):
    return subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True,
                          env=ENV, input=stdin, cwd=str(cwd))


class Scope(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="git-scope-test-"))
        self.main = self.tmp / "main"
        git(self.tmp, "init", "-q", "--template=", "-b", "master", str(self.main))
        (self.main / "a.txt").write_text("a\n")
        (self.main / "theirs.txt").write_text("t\n")
        git(self.main, "add", "--", "a.txt", "theirs.txt")
        git(self.main, "commit", "-q", "-m", "first")

    def tearDown(self):
        subprocess.run(["rm", "-r", str(self.tmp)], check=True)

    def worktree(self):
        wt = self.tmp / "wt"
        git(self.main, "worktree", "add", "-q", "-b", "lab", str(wt))
        self.assertTrue((wt / ".git").is_file(), "a linked worktree's .git is a file")
        return wt

    def round_trip(self, repo):
        (repo / "theirs.txt").write_text("t edited by another session\n")
        r = scope(repo, "begin", str(repo))
        self.assertEqual(r.returncode, 0, r.stderr)
        (repo / "a.txt").write_text("a mine\n")
        r = scope(repo, "commit", str(repo), "-F", "-", stdin="mine\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(git(repo, "show", "--name-only", "--format=%s", "HEAD").split(), ["mine", "a.txt"])
        self.assertEqual(git(repo, "status", "--porcelain").split(), ["M", "theirs.txt"])

    def test_a_checkout_whose_git_is_a_directory_is_scoped_and_committed(self):
        self.round_trip(self.main)

    def test_a_linked_worktree_whose_git_is_a_file_is_scoped_and_committed(self):
        self.round_trip(self.worktree())

    def test_the_marker_lives_in_the_worktrees_own_git_dir(self):
        wt = self.worktree()
        r = scope(wt, "begin", str(wt))
        self.assertEqual(r.returncode, 0, r.stderr)
        gd = Path(git(wt, "rev-parse", "--absolute-git-dir").strip())
        self.assertTrue((gd / "aur-scope.json").is_file())
        self.assertFalse((self.main / ".git" / "aur-scope.json").exists(), "the main checkout's scope is its own")

    def two_sessions(self):
        """a linked worktree where a.txt holds session A's staged hunk (line 1) and session B's unstaged one (line 3)"""
        wt = self.worktree()
        (wt / "a.txt").write_text("one\ntwo\nthree\n")
        git(wt, "add", "--", "a.txt")
        git(wt, "commit", "-q", "-m", "three lines")
        (wt / "a.txt").write_text("one A\ntwo\nthree\n")
        git(wt, "add", "--", "a.txt")
        (wt / "a.txt").write_text("one A\ntwo\nthree B\n")
        return wt

    def test_commit_staged_commits_the_index_alone_and_leaves_the_other_sessions_lines_unstaged(self):
        wt = self.two_sessions()
        r = scope(wt, "commit-staged", str(wt), "--paths", "a.txt", "-F", "-", stdin="A's hunk\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(git(wt, "show", "HEAD:a.txt"), "one A\ntwo\nthree\n")
        self.assertEqual(git(wt, "log", "-1", "--format=%s"), "A's hunk\n")
        self.assertEqual(git(wt, "diff", "--cached", "--name-only"), "")
        self.assertIn("+three B", git(wt, "diff", "--", "a.txt"))
        self.assertEqual((wt / "a.txt").read_text(), "one A\ntwo\nthree B\n")

    def test_commit_staged_refuses_an_index_that_holds_a_path_outside_the_list(self):
        wt = self.two_sessions()
        (wt / "theirs.txt").write_text("staged by another session\n")
        git(wt, "add", "--", "theirs.txt")
        head = git(wt, "rev-parse", "HEAD")
        r = scope(wt, "commit-staged", str(wt), "--paths", "a.txt", "-F", "-", stdin="m\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("staged, not in the list: theirs.txt", r.stderr)
        self.assertEqual(git(wt, "rev-parse", "HEAD"), head)

    def test_commit_staged_refuses_a_listed_path_the_index_does_not_hold(self):
        wt = self.two_sessions()
        head = git(wt, "rev-parse", "HEAD")
        r = scope(wt, "commit-staged", str(wt), "--paths", "a.txt", "theirs.txt", "-F", "-", stdin="m\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("listed, not staged: theirs.txt", r.stderr)
        self.assertEqual(git(wt, "rev-parse", "HEAD"), head)

    def test_a_directory_outside_any_repository_is_refused(self):
        bare = self.tmp / "plain"
        bare.mkdir()
        r = scope(self.tmp, "status", str(bare))
        self.assertEqual(r.returncode, 2)
        self.assertIn("not a git repo", r.stderr)


if __name__ == "__main__":
    unittest.main()
