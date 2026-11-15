#!/usr/bin/env python3
"""
commit-alias — resolve a commit id across a history rewrite, in either direction.

    commit-alias.py resolve  [repo] <id>...       old→live or live→formerly
    commit-alias.py stale    [repo] [ref...]      dead ids inside tracked FILE content
    commit-alias.py stale    [repo] --staged      dead ids in the lines a commit ADDS (the gate)
    commit-alias.py translate [repo] [path...]    rewrite dead ids in the WORKTREE to live ones
    commit-alias.py notes    [repo]               attach "formerly <old>" notes to rewritten commits
    commit-alias.py hook                          PreToolUse(Bash) body: read JSON on stdin, warn on dead ids

WHY. `git filter-repo` rewrites the ids it finds in commit MESSAGES through its
commit-map and leaves file content, session transcripts and every other
reference alone. After a purge, an id written into a doc comment, a spec, a
memory or a transcript names an object that no longer exists — and the same
fact can be cited by two ids that look unrelated (measured 2026-08-28: a commit
body said `0db13bf`, the doc comment it wrote said `323e017`; same commit).

THE MAP IS THE AUTHORITY, AND IT IS TRACKED. filter-repo leaves its map at
`.git/filter-repo/commit-map`, untracked and lost by any fresh clone. Each
project keeps the maps it has accumulated under `tools/history/*.commit-map`
(the filter-repo format verbatim: header line, then `old new` per row) and
this tool chains them in filename order, so a second rewrite is a second file
rather than a second mechanism. The untracked filter-repo copy is read as well
and reported as such, so a project that has not yet moved its map is warned
instead of silently unresolvable.

LIVENESS IS REACHABILITY, NOT PRESENCE. An id a map lists as old (its new id
differs from it) is DEAD unless a local branch or tag reaches it. Presence of
the object cannot decide: it is a side effect of how the rewrite was made.
filter-repo expires reflogs and prunes, so the old object vanishes; plumbing
(`commit-tree`, `update-ref`), a rebase, `filter-repo --no-gc` or a clone that
still holds the objects leave them behind, kept reachable by reflogs for 90
days, and an id that reads as live because its object survives is the exact
id the rewrite meant to retire. The reachable set (`git rev-list --branches
--tags`) is computed once per run, and only when a map-known old id is met, so
an ordinary command pays nothing.

A WITHDRAWN id is one a map row sends to 40 zeros: the rewrite removed it and
named no successor. It is a state of its own, reported with the map that
withdrew it and never with a live id to cite; a branch or tag that still
reaches it makes it live, as for any old id.

An id no map lists as old keeps the presence test: live if the repository
holds it, otherwise not this tool's business and left alone, which is what
keeps `translate` from touching md5 sums and other hex that merely looks like
a commit.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HEX = re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{7,40}(?![0-9a-fA-F])")
NULL = "0" * 40
MAP_DIR = Path("tools/history")
MAP_GLOB = "*.commit-map"


def die(msg: str, code: int = 2) -> "NoReturn":  # noqa: F821
    print(f"commit-alias: {msg}", file=sys.stderr)
    sys.exit(code)


def git(repo: Path, *args: str, check: bool = True, binary: bool = False):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    if check and r.returncode != 0:
        die(f"git {' '.join(args)} failed: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout if binary else r.stdout.decode(errors="replace")


def repo_root(start: Path) -> Path:
    r = subprocess.run(["git", "-C", str(start), "rev-parse", "--show-toplevel"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        die(f"{start} is not inside a git repository")
    return Path(r.stdout.strip())


# ---------------------------------------------------------------- the map ---

class AliasMap:
    """old→new over every rewrite this repository has recorded, chained.

    `sources` names where each map came from so a report can say which are
    tracked and which are the untracked filter-repo leftovers.
    """

    def __init__(self, repo: Path):
        self.repo = repo
        self.old2new: dict[str, str] = {}
        self.withdrawn: dict[str, str] = {}   # old id -> file name of the map that withdrew it
        self._reach: set[str] | None = None
        self.new2old: dict[str, list[str]] = {}
        self.sources: list[tuple[Path, bool]] = []   # (path, tracked)
        for p in sorted((repo / MAP_DIR).glob(MAP_GLOB)):
            self._load(p, tracked=True)
        # A linked worktree's .git is a FILE pointing at the shared git dir;
        # filter-repo's leftovers live in the common dir, so ask git where
        # that is rather than assuming ".git/" is a directory.
        common = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())
        fr = common / "filter-repo" / "commit-map"
        if fr.exists():
            tracked_copies = [p for p, _ in self.sources if p.read_bytes() == fr.read_bytes()]
            if not tracked_copies:
                self._load(fr, tracked=False)
        # chain: if a→b and b→c, a resolves to c
        for old in list(self.old2new):
            seen = {old}
            cur = self.old2new[old]
            while cur in self.old2new and cur not in seen:
                seen.add(cur)
                cur = self.old2new[cur]
            if cur in self.withdrawn:      # its successor was withdrawn later
                self.withdrawn[old] = self.withdrawn[cur]
                del self.old2new[old]
            else:
                self.old2new[old] = cur
        self.new2old = {}
        for o, n in self.old2new.items():
            self.new2old.setdefault(n, []).append(o)
        # prefix index for short ids
        self.by_prefix: dict[str, set[str]] = {}
        for full in list(self.old2new) + list(self.withdrawn) + list(self.new2old):
            self.by_prefix.setdefault(full[:7], set()).add(full)

    def _load(self, path: Path, tracked: bool):
        rows = 0
        for line in path.read_text().splitlines():
            parts = line.split()
            if len(parts) != 2 or parts[0] == "old":
                continue
            o, n = parts
            if o == n:
                continue           # untouched by the rewrite
            if n == NULL:
                self.withdrawn[o] = path.name
                continue
            if o in self.old2new and self.old2new[o] != n:
                die(f"{path}: {o} maps to both {self.old2new[o]} and {n}")
            self.old2new[o] = n
            rows += 1
        self.sources.append((path, tracked))

    def old_ids(self) -> set[str]:
        return set(self.old2new) | set(self.withdrawn)

    def candidates(self, token: str) -> list[str]:
        return sorted(f for f in self.by_prefix.get(token[:7], ()) if f.startswith(token))

    def present(self, token: str) -> bool:
        r = subprocess.run(["git", "-C", str(self.repo), "cat-file", "-e", f"{token}^{{commit}}"],
                           capture_output=True)
        return r.returncode == 0

    def reachable(self) -> set[str]:
        """Every commit a local branch or tag reaches; computed on first use."""
        if self._reach is None:
            self._reach = set(git(self.repo, "rev-list", "--branches", "--tags").split())
        return self._reach

    def reaches(self, full: str) -> bool:
        """An object the repository no longer holds is reached by nothing, so
        the (costly) reachable set is built only for an old id still present."""
        return self.present(full) and full in self.reachable()

    def old_candidates(self, token: str) -> list[str]:
        return [c for c in self.candidates(token) if c in self.old2new or c in self.withdrawn]

    def resolve_full(self, token: str) -> str | None:
        """The unique commit git resolves the token to, or None."""
        r = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "--verify", "--quiet",
                            f"{token}^{{commit}}"], capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None

    def _gone(self, old: str) -> dict:
        if old in self.withdrawn:
            return {"state": "withdrawn", "full": old, "by": self.withdrawn[old]}
        return {"state": "dead", "full": old, "now": self.old2new[old]}

    def judge(self, token: str) -> dict | None:
        """The one decision, git first and the map second.

        1. git resolves the token to a commit no map lists as old: live.
        2. it resolves to one a map lists as old: live if a branch or tag
           reaches it, else dead (successor named) or withdrawn.
        3. it resolves to nothing: exactly one map-listed old id matching, with
           its object absent, is dead or withdrawn; one matching with its
           object present means the token also names another object, so it is
           ambiguous and nothing is flagged (`quiet`); several matching are
           ambiguous; none matching is not this tool's business (None).
        """
        full = self.resolve_full(token)
        if full:
            if full in self.old2new or full in self.withdrawn:
                if full in self.reachable():
                    return {"state": "live", "full": full}
                return self._gone(full)
            return {"state": "live", "full": full}
        olds = self.old_candidates(token)
        if not olds:
            return None
        if len(olds) > 1:
            return {"state": "ambiguous", "full": olds}
        if self.present(olds[0]):
            return {"state": "ambiguous", "full": olds, "quiet": True}
        return self._gone(olds[0])

    def verdict(self, token: str) -> tuple[str, str] | None:
        """("dead", live id) or ("withdrawn", map file), else None."""
        if not self.old_candidates(token):
            return None   # a token resolving to an old id F prefixes F, so F would be a candidate
        j = self.judge(token)
        if j and j["state"] == "withdrawn":
            return ("withdrawn", j["by"])
        if j and j["state"] == "dead":
            return ("dead", j["now"])
        return None

    def classify(self, token: str) -> dict | None:
        """None if the token is not a commit this map or repo knows about."""
        j = self.judge(token)
        if j is None:
            return None
        j["id"] = token
        if j["state"] == "live":
            j["formerly"] = self.new2old.get(j["full"], [])
        return j

    def subject(self, full: str) -> str:
        return git(self.repo, "log", "-1", "--format=%s", full, check=False).strip()


# --------------------------------------------------------------- commands ---

def cmd_resolve(m: AliasMap, ids: list[str], as_json: bool) -> int:
    out, rc = [], 0
    for tok in ids:
        c = m.classify(tok)
        if c is None:
            out.append({"id": tok, "state": "unknown"}); rc = 1
        else:
            out.append(c)
    if as_json:
        print(json.dumps(out, indent=1)); return rc
    for c in out:
        if c["state"] == "live":
            f = ", ".join(x[:7] for x in c["formerly"]) or "—"
            print(f"{c['id']}  live   formerly {f}   {m.subject(c['full'])}")
        elif c["state"] == "dead":
            print(f"{c['id']}  DEAD   now {c['now'][:7]}   {m.subject(c['now'])}")
        elif c["state"] == "withdrawn":
            print(f"{c['id']}  WITHDRAWN by {c['by']}")
        elif c["state"] == "ambiguous":
            print(f"{c['id']}  ambiguous among {', '.join(x[:12] for x in c['full'])}")
        else:
            print(f"{c['id']}  unknown — not a commit this repository or its maps know")
    return rc


def is_map_path(path: str) -> bool:
    """The maps are the one place old ids belong; every scan skips them."""
    p = Path(path)
    return p.parent == MAP_DIR and p.match(MAP_GLOB)


ALLOW = "alias-ok"   # a line carrying this token names a dead id ON PURPOSE


WD = "withdrawn by "   # scan value prefix: the id has no live successor


def scan_blob(m: AliasMap, text: str) -> dict[str, str]:
    """token → live id (or `withdrawn by <map>`), for every dead id in the text.

    A dead id is sometimes the right thing to write: a directory NAMED by it
    (the frozen `build/compare/<old id>` arms), a map row, a sentence about the
    rewrite itself. Such a line says so with the ALLOW token, which is visible
    and greppable, so an exemption is a statement rather than a gap.
    """
    hits = {}
    kept = "\n".join(l for l in text.split("\n") if ALLOW not in l)
    for tok in set(HEX.findall(kept)):
        v = m.verdict(tok)
        if v and v[0] == "withdrawn":
            hits[tok] = WD + v[1]
        elif v:
            hits[tok] = v[1][:len(tok)]
    return hits


def cmd_stale_staged(m: AliasMap) -> int:
    """Dead ids in the lines this commit ADDS — the pre-commit gate's form.

    Added lines only, like commit-guard: a whole-tree scan reports the same
    legacy findings every run, and a gate that cries wolf is one you skip.
    """
    diff = git(m.repo, "diff", "--cached", "--unified=0", "--no-color")
    report: dict[str, dict[str, str]] = {}
    path = None
    for line in diff.split("\n"):
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
            if path and is_map_path(path):
                path = None
        elif line.startswith("+") and path:
            hits = scan_blob(m, line[1:])
            if hits:
                report.setdefault(path, {}).update(hits)
    for f, hits in sorted(report.items()):
        for tok, new in sorted(hits.items()):
            if new.startswith(WD):
                print(f"{f}: `{tok}` was {new}; there is no live id to cite")
            else:
                print(f"{f}: `{tok}` is a pre-rewrite id; the live id is {new}")
    total = sum(len(v) for v in report.values())
    if total:
        print(f"\n{total} dead id(s) in added lines — translate with `commit-alias.py translate <path>`")
    return 1 if total else 0


def cmd_stale(m: AliasMap, refs: list[str], as_json: bool) -> int:
    if refs == ["--staged"]:
        return cmd_stale_staged(m)
    refs = refs or ["HEAD"]
    report = {}
    for ref in refs:
        for f in git(m.repo, "ls-tree", "-r", "--name-only", ref).split("\n"):
            if not f or is_map_path(f):
                continue
            blob = git(m.repo, "show", f"{ref}:{f}", binary=True)
            try:
                text = blob.decode()
            except UnicodeDecodeError:
                continue
            hits = scan_blob(m, text)
            if hits:
                report[f"{ref}:{f}"] = hits
    total = sum(len(v) for v in report.values())
    if as_json:
        print(json.dumps(report, indent=1))
    else:
        for k, hits in sorted(report.items()):
            print(k)
            for tok, new in sorted(hits.items()):
                print(f"    {tok} {new}" if new.startswith(WD) else f"    {tok} -> {new}")
        print(f"\n{len(report)} file(s), {total} dead id(s)")
        for p, tracked in m.sources:
            if not tracked:
                print(f"NOTE: {p} is untracked — copy it to {MAP_DIR}/ so a clone can resolve these")
    return 1 if total else 0


def cmd_translate(m: AliasMap, paths: list[str]) -> int:
    files = paths or git(m.repo, "ls-files").split("\n")
    changed = 0
    for f in files:
        if not f or is_map_path(f):
            continue
        p = m.repo / f
        if not p.is_file() or p.is_symlink():
            continue
        raw = p.read_bytes()
        try:
            text = raw.decode()
        except UnicodeDecodeError:
            continue
        hits = scan_blob(m, text)
        if not hits:
            continue
        for tok, v in sorted(hits.items()):
            if v.startswith(WD):
                print(f"{f}: `{tok}` {v} (no live id; left in place)")
        live = {t: v for t, v in hits.items() if not v.startswith(WD)}
        new = "\n".join(
            l if ALLOW in l else HEX.sub(lambda mo: live.get(mo.group(0), mo.group(0)), l)
            for l in text.split("\n"))
        if new != text:
            p.write_text(new)
            changed += 1
            print(f"{f}: {len(live)} id(s) translated")
    print(f"\n{changed} file(s) rewritten")
    return 0


def cmd_notes(m: AliasMap) -> int:
    added = kept = 0
    for new, olds in sorted(m.new2old.items()):
        if not m.present(new):
            continue
        existing = git(m.repo, "notes", "show", new, check=False)
        line = "formerly " + " ".join(olds) + " (history rewrite; see tools/history/)"
        if line.split(" (")[0] in existing:
            kept += 1
            continue
        git(m.repo, "notes", "append", "-m", line, new)
        added += 1
    print(f"notes: {added} added, {kept} already present")
    return 0


def cmd_hook() -> int:
    """PreToolUse(Bash): never blocks; injects the translation as context."""
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    cmd = payload.get("tool_input", {}).get("command") or ""
    cwd = payload.get("cwd") or os.getcwd()
    toks = set(HEX.findall(cmd))
    if not toks:
        return 0
    # The payload's cwd is the shell's, not the command's: `cd <repo> && git
    # show <id>` runs in <repo>, and judging it from the shell's directory
    # resolves the id against the wrong map — silently, which measured as
    # the hook "not firing". Every cd target in the command is a candidate
    # repository; `git -C <dir>` likewise.
    dirs = [Path(cwd)]
    for mo in re.finditer(r"(?:^|&&|;|\|\|)\s*cd\s+(\S+)|git\s+-C\s+(\S+)", cmd):
        d = mo.group(1) or mo.group(2)
        d = os.path.expanduser(d.strip("'\""))
        dirs.append(Path(d) if os.path.isabs(d) else Path(cwd) / d)
    maps: dict[Path, AliasMap] = {}
    for d in dirs:
        try:
            root = repo_root(d)
        except SystemExit:
            continue
        if root not in maps:
            m = AliasMap(root)
            if m.old2new:
                maps[root] = m
    if not maps:
        return 0
    lines = []
    for tok in sorted(toks):
        for root, m in maps.items():
            c = m.classify(tok)
            tag = f" [{root.name}]" if len(maps) > 1 else ""
            if c and c["state"] == "dead":
                lines.append(f"{tok} is a PRE-REWRITE id{tag}; it is now {c['now'][:7]} — {m.subject(c['now'])}")
                break
            if c and c["state"] == "withdrawn":
                lines.append(f"{tok} was WITHDRAWN by {c['by']}{tag}; it has no successor")
                break
            if c and c["state"] == "ambiguous" and not c.get("quiet"):
                lines.append(f"{tok} is ambiguous{tag} among pre-rewrite ids {', '.join(x[:12] for x in c['full'])}")
                break
    if lines:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "additionalContext": "commit-alias: " + "; ".join(lines)
            + ". Resolve with `commit-alias.py resolve <id>`; a doc or log naming the old id predates the rewrite."}}))
    return 0


USAGE = __doc__.split("WHY.")[0]


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(USAGE); return 0 if argv else 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "hook":
        return cmd_hook()
    as_json = "--json" in rest
    rest = [a for a in rest if a != "--json"]
    if cmd not in ("resolve", "stale", "translate", "notes"):
        print(f"unknown command `{cmd}`\n{USAGE}", file=sys.stderr); return 2
    repo = Path.cwd()
    if rest and Path(rest[0]).is_dir():
        repo = Path(rest.pop(0))
    m = AliasMap(repo_root(repo))
    if cmd == "resolve":
        if not rest:
            print("resolve needs at least one id\n" + USAGE, file=sys.stderr); return 2
        return cmd_resolve(m, rest, as_json)
    if cmd == "stale":
        return cmd_stale(m, rest, as_json)
    if cmd == "translate":
        return cmd_translate(m, rest)
    return cmd_notes(m)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
