#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Jonathan George
"""
test-commit-guard - decision table for the personal-tree and private-address
rules of commit-guard.py.

Drives scan(), the function the guard itself runs, on one added line at a time.

    python3 tools/test-commit-guard.py [-v|--verbose] [--module PATH]

--module PATH tests another copy of the guard (default: tools/commit-guard.py).
Exit 0 all pass, 1 any failure, 64 bad argument.
"""

import importlib.util
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
USAGE = ("usage: test-commit-guard.py [-v|--verbose] [--module PATH]\n"
         "  -v, --verbose   list every case, not only failures\n"
         "  --module PATH   guard file to test (default tools/commit-guard.py)\n"
         "  -h, --help      this text\n")

# (line, expected number of findings, why). A flagged case writes its folder
# as {Documents}, filled in at run time from the guard's PERSONAL_DIRS, so this
# file's own text names no personal folder and passes the guard it tests.
# (line, the one finding label expected or "" for none, why): checks which rule fired
LABEL_CASES = [
    ("alice" + "@" + "192.168.1.5", "user at host address", "user at IPv4 is its own finding"),
    ("jdoe" + "@" + "example.com", "email address", "email keeps its label"),
    ("mn_sony_tag2010e_c4728" + "@" + "00.10;x", "", "key with all-digit final label has no finding"),
]

CASES = [
    ("| AIFF | https://www.mmsp.ece.mcgill.ca/Documents/AudioFormats/AIFF/Docs/AIFF-1.3.pdf |",
     0, "remote URL path holding Documents/ names nothing local"),
    ("https://example.org/Pictures/a.png", 0, "remote URL, Pictures/"),
    ("see (https://example.org/Downloads/x.zip) now", 0, "remote URL closed by )"),
    ("`https://example.org/Music/y.mp3`", 0, "remote URL closed by backtick"),
    ("file:///{Documents}/x", 1, "file:// URL stays flagged"),
    ("http://localhost/{Documents}/x", 1, "localhost stays flagged"),
    ("http://localhost:8080/{Documents}/x", 1, "localhost with port stays flagged"),
    ("http://127.0.0.1/{Pictures}/x", 1, "127.x.x.x stays flagged"),
    ("http://127.1.2.3:80/{Pictures}/x", 1, "127.x.x.x with port stays flagged"),
    ("http://[::1]/{Desktop}/x", 1, "[::1] stays flagged"),
    ("~/{Documents}/x", 1, "bare ~ path stays flagged"),
    ("/{Documents}/x", 1, "bare absolute path stays flagged"),
    ("see ~/{Documents}/x and https://example.org/Documents/y", 1,
     "personal path elsewhere on the line still one finding"),
    ("https://example.org/Documents/y and /{Pictures}/z", 1,
     "personal path after a remote URL still flagged"),
    ("grep ~/.claude/projects/-home-{USER}-develop-x/abc.jsonl", 1,
     "dash-encoded transcript path past the claude exemption"),
    ("-home-{USER}-develop", 1, "dash-encoded home path"),
    ("/home/{USER}/x", 1, "slash-form home path"),
    ("written by {USER} today", 1, "bare username as a word"),
    ("written by {USER_UPPER} today", 1, "username is case-insensitive"),
    ("the {USER}x file", 0, "username as prefix of a longer word"),
    ("the x{USER} file", 0, "username as suffix of a longer word"),
    ("see ~/.claude/settings.json", 0, "unrelated claude config path"),
    ("~/.local/aur/threads.py", 0, "AUR shared root path"),
    ("~/.vscode/extensions/a.b-1.0/x.js", 0, "VS Code vendor extensions dir"),
    ("~/.antigravity/extensions/a.b-1.0/x.js", 0, "Antigravity vendor extensions dir"),
    ("~/.config/Code/User/keybindings.json", 0, "VS Code vendor user dir"),
    ("~/.config/Antigravity/User/keybindings.json", 0, "Antigravity vendor user dir"),
    ("~" + "/develop/x", 1, "personal workspace path stays flagged"),
    ("user" + "@" + "1000.service", 0, "systemd template unit is not an email"),
    ("user" + "@" + "1000.service.", 0, "systemd unit ending a sentence is not an email"),
    ("user" + "@" + "1.scope", 0, "systemd scope template is not an email"),
    ("alice" + "@" + "example.com", 1, "real email address stays flagged"),
    ("alice" + "@" + "mail.service.com", 1, "subdomain after .service stays flagged"),
    ("bob" + "@" + "ubuntu.com.example.org", 1, "subdomain after ubuntu.com stays flagged"),
    ("mn_sony_tag2010e_c4728" + "@" + "00.10;x", 0, "dictionary key with an all-digit final label is not an email"),
    ("abc" + "@" + "01.12;", 0, "dictionary key variant 01.12 is not an email"),
    ("jdoe" + "@" + "example.com", 1, "plain email stays flagged"),
    ("a.b" + "@" + "mail.example.co.uk", 1, "multi-label email stays flagged"),
    ("alice" + "@" + "192.168.1.5", 1, "user at IPv4 address is flagged"),
    ("foo" + "@" + "gnome.org", 0, "extension id is not an email"),
    ("git" + "@" + "host:org/repo.git", 0, "scp-style git remote is not an email"),
    # Private IPv4 (owner ruling 2026-10-28, second): four parts exactly; not
    # counted when a neighbor is a double quote or semicolon, or a period
    # follows. Every other neighbor counts. {A} 10/8, {B} 172.16/12,
    # {C} 192.168/16, {Q1}/{Q2} clause numbers, filled in at run time.
    ("{A}", 1, "10/8 alone on the line"),
    ("{B}", 1, "172.16/12 alone on the line"),
    ("{C}", 1, "192.168/16 alone on the line"),
    ("host {A}", 1, "space before, line end after"),
    ("{A} up", 1, "line start before, space after"),
    ("x\t{A}\ty", 1, "tab on both sides"),
    ("ssh {A}:22", 1, "colon after"),
    ("addr:{A}", 1, "colon before"),
    ("//{A}/share", 1, "slash on both sides"),
    ("{A}/24", 1, "slash after"),
    ("a {B} b {C}", 1, "two addresses on one line: one finding per line"),
    ("HOST={A}", 1, "equals before"),
    ("{A}=k", 1, "equals after"),
    ("u @{A}", 1, "at sign before"),
    ("{A}@x", 1, "at sign after"),
    ("x,{A}", 1, "comma before"),
    ("{A},", 1, "comma after"),
    ("x-{A}", 1, "hyphen before"),
    ("{A}-x", 1, "hyphen after"),
    ("'{A}", 1, "single quote before"),
    ("{A}'", 1, "single quote after"),
    ("`{A}`", 1, "back quotes"),
    ("({A}", 1, "open parenthesis before"),
    ("{A})", 1, "close parenthesis after"),
    ("{{{A}", 1, "open brace before"),
    ("{A}}}", 1, "close brace after"),
    ("[{A}", 1, "open bracket before"),
    ("{A}]", 1, "close bracket after"),
    ("({C})", 0, "192.168/16 whole content of parentheses"),
    ("v{A}", 1, "letter before"),
    ("{A}x", 1, "letter after"),
    ("a.{A}", 1, "period before (not a fifth part)"),
    ('"{A}', 0, "double quote before"),
    ('{A}"', 0, "double quote after"),
    (';{A}', 0, "semicolon before"),
    ('{A};', 0, "semicolon after"),
    ("x;{A} y", 0, "semicolon before, space after"),
    ("{A}.", 0, "terminal period after"),
    ("see {B}. Next", 0, "period after, sentence continues"),
    ("1.{A}", 0, "fifth part before"),
    ("{A}.7", 0, "fifth part after"),
    ("9{C}", 0, "digit before: part of a longer number"),
    ("{A}5", 1, "digit after is the last octet, still an address"),
    ("See clause {Q1}./{Q2}.", 0, "two clause numbers, period after each"),
    ('a quoted "clause {Q2}"', 0, "clause number in double quotes"),
    # Third ruling: a number that is the whole content of a matching bracket
    # pair is excluded; beside anything else inside a pair, the neighbors decide.
    ("({A})", 0, "whole content of parentheses"),
    ("{{{A}}}", 0, "whole content of braces"),
    ("[{A}]", 0, "whole content of brackets"),
    ("see ({B}) now", 0, "parenthesised in a sentence"),
    ("({A}5)", 0, "whole content with a longer last octet"),
    ("(x={A})", 1, "inside parentheses beside other text"),
    ("{{x: {A}}}", 1, "inside braces beside other text"),
    ("({A}:22)", 1, "inside parentheses with a port"),
    ("({A} and {C})", 1, "two numbers in one pair"),
    ("({A}", 1, "open parenthesis alone"),
    ("{A})", 1, "close parenthesis alone"),
    ("({A}]", 1, "mismatched pair ( ]"),
    ("[{A})", 1, "mismatched pair [ )"),
    ("{{{A}]", 1, "mismatched pair { ]"),
    ("{A} then (cite {Q1}.)", 1, "a real address still counts beside a citation"),
]


def load(path):
    spec = importlib.util.spec_from_file_location("commit_guard_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def worktree_cases(proj="projx", branch="lab"):
    """Own-folder exemption must hold in a linked worktree named <proj>-<branch>.
    Returns (cases, tmpdir); cases = (repo, line, want, why)."""
    tmp = tempfile.TemporaryDirectory(prefix="cg-wt-")
    main_repo = Path(tmp.name) / proj
    wt = Path(tmp.name) / f"{proj}-{branch}"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t" + "@" + "localhost.invalid"]
    for cmd in (git + ["init", "-q", str(main_repo)],
                git + ["-C", str(main_repo), "commit", "-q", "--allow-empty", "-m", "i"],
                git + ["-C", str(main_repo), "worktree", "add", "-q", "-b", branch, str(wt)]):
        subprocess.run(cmd, check=True, capture_output=True)
    tilde, home = "~" + "/", "$" + "HOME/"
    lines = [
        (tilde + f".config/{proj}/x", 0, "own config dir"),
        (tilde + f".local/share/{proj}/y.log", 0, "own data dir"),
        (tilde + f".local/share/{proj}-extra/y.log", 0, "own suffixed dir"),
        (tilde + "Pictures/a.jpg", 1, "personal folder stays flagged"),
        (tilde + ".config/other/x", 1, "another project's config stays flagged"),
        (tilde + ".local/other/x", 1, "another .local subdir stays flagged"),
        (home + "x", 1, "bare home variable stays flagged"),
    ]
    out = []
    for repo in (main_repo, wt):
        for line, want, why in lines:
            out.append((str(repo), line, want, f"{repo.name}: {why}"))
    return out, tmp


def main():
    verbose, module = False, HERE / "commit-guard.py"
    args = sys.argv[1:]
    while args:
        a = args.pop(0)
        if a in ("-h", "--help"):
            sys.stdout.write(USAGE)
            return 0
        if a in ("-v", "--verbose"):
            verbose = True
        elif a == "--module" and args:
            module = Path(args.pop(0))
        else:
            sys.stderr.write(f"unknown option `{a}`\n{USAGE}")
            return 64
    t0 = time.perf_counter()
    guard = load(module)
    repo = str(HERE.parent)
    fails = 0
    folders = {d: d for d in guard.PERSONAL_DIRS}
    folders.update(A="10.1.2.3", B="172.16.0.5", C="192.168.1.9",
                   Q1="10.5.1.2", Q2="10.5.1.3")
    folders["USER"] = Path.home().name
    folders["USER_UPPER"] = Path.home().name.upper()
    for template, want, why in CASES:
        line = template.format_map(folders)
        found = guard.scan(repo, {"f.md": [(1, line)]}, [], print)
        ok = len(found) == want
        if not ok:
            fails += 1
        if not ok or verbose:
            print(f"{'ok  ' if ok else 'FAIL'} {why}: want {want}, got {len(found)}: {line}")
    for line, label, why in LABEL_CASES:
        found = guard.scan(repo, {"f.md": [(1, line)]}, [], print)
        labels = sorted({f[3] for f in found})
        ok = labels == [label] if label else not labels
        if not ok:
            fails += 1
        if not ok or verbose:
            print(f"{'ok  ' if ok else 'FAIL'} {why}: want {label!r}, got {labels}: {line}")
    wcases, tmp = worktree_cases()
    with tmp:
        for wrepo, line, want, why in wcases:
            found = guard.scan(wrepo, {"f.md": [(1, line)]}, [], lambda *_: None)
            ok = len(found) == want
            if not ok:
                fails += 1
            if not ok or verbose:
                print(f"{'ok  ' if ok else 'FAIL'} {why}: want {want}, got {len(found)}: {line}")
    # Same defect class: the shared-infrastructure leak check is keyed on the
    # project being "aur"; a worktree named aur-<branch> must still get it.
    atmp = tempfile.TemporaryDirectory(prefix="cg-aur-")
    with atmp:
        amain = Path(atmp.name) / "aur"
        awt = Path(atmp.name) / "aur-lab"
        g = ["git", "-c", "user.name=t", "-c", "user.email=t" + "@" + "localhost.invalid"]
        for cmd in (g + ["init", "-q", str(amain)],
                    g + ["-C", str(amain), "commit", "-q", "--allow-empty", "-m", "i"],
                    g + ["-C", str(amain), "worktree", "add", "-q", "-b", "lab", str(awt)]):
            subprocess.run(cmd, check=True, capture_output=True)
        for r in (amain, awt):
            found = guard.scan(str(r), {"tools/x.py": [(1, "uses projx here")]},
                               ["projx"], lambda *_: None)
            ok = len(found) == 1
            wcases.append(None)
            if not ok:
                fails += 1
                print(f"FAIL {r.name}: shared leak check, want 1, got {len(found)}")
    total = len(CASES) + len(LABEL_CASES) + len(wcases)
    print(f"\ntest-commit-guard: {total - fails}/{total} passed in "
          f"{time.perf_counter() - t0:.2f}s")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
