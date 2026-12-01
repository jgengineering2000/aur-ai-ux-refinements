#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Jonathan George
"""
test-focus: executable decision table for focus.py, the hook and CLI that inject a FOCUS.md (and the stale skills) into the model's context per session.
Every hook is run as the harness runs it: a process named `claude` (a symlink to python) is the parent, so the hook's
session-process lookup is real. Fixtures are synthetic: no real transcript text, no picture names, no home path.

    test-focus.py [-v|--verbose]      exit 0 iff every case holds
    FOCUS_UNDER_TEST=<file>           run the table against another implementation (e.g. a stub, to see it fail first)
"""
import json
import os
import random
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

FOCUS = Path(os.environ.get("FOCUS_UNDER_TEST") or Path(__file__).resolve().parent / "focus.py")
USAGE = "usage: test-focus.py [-v|--verbose]\n  -v, --verbose   list every case\n  -h, --help      this text\n"
DRIVER = (
    "import json, subprocess, sys, time\n"
    "payload = sys.stdin.read()\n"
    "t = time.perf_counter()\n"
    "r = subprocess.run([sys.argv[1]] + sys.argv[2:], input=payload, capture_output=True, text=True)\n"
    "print(json.dumps({'rc': r.returncode, 'out': r.stdout, 'err': r.stderr, 'ms': (time.perf_counter() - t) * 1000}))\n"
)
QUOTE1 = "Make the picture closer to the original and say so plainly"
QUOTE2 = "never reprint a thing the owner did not ask for"
B1 = '"{}" (docs/src.md:2, 2026-11-12)'.format(QUOTE1)      # a FOCUS.md bullet as the fixture's goal() writes it
B2 = '"{}" (docs/src.md:2, 2026-11-12)'.format(QUOTE2)


class Fx:
    def __init__(self, root):
        self.root = Path(root)
        self.home = self.root / "home"
        self.state = self.root / "state"
        self.repo = self.root / "repo"
        self.bin = self.root / "bin"
        for d in (self.home, self.repo / "docs", self.bin):
            d.mkdir(parents=True)
        os.symlink(sys.executable, self.bin / "claude")
        (self.root / "driver.py").write_text(DRIVER)
        (self.repo / ".git").mkdir()
        (self.repo / "docs" / "src.md").write_text("first line\nThe owner said: {} and also {} today.\nlast\n".format(QUOTE1, QUOTE2))
        self.n = 0

    def env(self):
        e = dict(os.environ)
        e.update(HOME=str(self.home), XDG_STATE_HOME=str(self.state), TZ="Etc/GMT+6")   # UTC-6: a late-evening UTC stamp is the day before
        return e

    def goal(self, name, quotes=((QUOTE1, "docs/src.md:2"),), ours="our notes", focus=True):
        d = self.repo / name
        d.mkdir(parents=True, exist_ok=True)
        body = "# Goal: {}\n\n## The owner's words\n\n".format(name)
        for q, src in quotes:
            body += '- "{}" ({}, 2026-11-12)\n'.format(q, src)
        body += "\n## Checks\n\nthe auditor card: briefs/AUDITOR.md\n\n## Working notes\n\n{}\n".format(ours)
        (d / "GOAL.md").write_text(body)
        if focus:                                    # the reprint carries only a FOCUS.md: one of the same quotes, the owner's words
            fb = "# Focus: {}\n\nStatus: drafted by the supervisor, not yet approved.\n\n## Foundation\n\n".format(name)
            fb += "".join('- "{}" ({}, 2026-11-12)\n'.format(q, src) for q, src in quotes)
            (d / "FOCUS.md").write_text(fb)
        return str(d / "GOAL.md")

    # ---- running
    def run(self, payload, args=(), stdin=None, via_claude=True):
        raw = stdin if stdin is not None else json.dumps(payload)
        cmd = [str(self.bin / "claude"), str(self.root / "driver.py"), str(FOCUS), *args] if via_claude else [str(FOCUS), *args]
        r = subprocess.run(cmd, input=raw, env=self.env(), capture_output=True, text=True, timeout=60)
        if not via_claude:
            return {"rc": r.returncode, "out": r.stdout, "err": r.stderr, "ms": 0}
        if r.returncode != 0:
            raise RuntimeError("driver failed: " + r.stderr[:300])
        return json.loads(r.stdout)

    def popen(self, payload):
        return subprocess.Popen([str(self.bin / "claude"), str(self.root / "driver.py"), str(FOCUS)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                env=self.env(), text=True)

    # ---- transcripts
    def tpath(self, sid):
        return self.root / (sid + ".jsonl")

    def append(self, sid, *objs):
        with open(self.tpath(sid), "a") as fh:
            for o in objs:
                fh.write(json.dumps(o, separators=(",", ":")) + "\n")

    def asst(self, sid, tokens=None, text=None, bash=None, cwd=None):
        self.n += 1
        content = []
        if text:
            content.append({"type": "text", "text": text})
        if bash:
            content.append({"type": "tool_use", "id": "tu{}".format(self.n), "name": "Bash", "input": {"command": bash}})
        msg = {"role": "assistant", "model": "m", "content": content}
        if tokens:
            msg["usage"] = {"input_tokens": 3, "cache_creation_input_tokens": 0, "cache_read_input_tokens": tokens - 3}
        self.append(sid, {"type": "assistant", "isSidechain": False, "cwd": cwd or str(self.repo), "message": msg})
        return "tu{}".format(self.n)

    def result(self, sid, tuid, err=False, out="x"):
        self.append(sid, {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tuid, "is_error": err, "content": out}]}})

    def cli(self, cmd, cwd=None):
        """run a shell command with the CLI under test as `focus.py` (the way a session's Bash call runs it): its stdout"""
        e = self.env()
        e["PATH"] = str(self.bin) + os.pathsep + e.get("PATH", "")
        link = self.bin / "focus.py"
        if not link.exists():
            os.symlink(FOCUS, link)
        return subprocess.run(cmd, shell=True, cwd=str(cwd or self.repo), env=e, capture_output=True, text=True, timeout=60).stdout

    def call(self, sid, cmd, tokens=None, cwd=None):
        """one Bash call as the harness records it: the assistant's tool_use, the CLI's real run, PostToolUse, the result"""
        tu = self.asst(sid, tokens=tokens, bash=cmd, cwd=cwd)
        out = self.cli(cmd, cwd)
        r = self.post(sid, bash=cmd, tool_response={"stdout": out, "stderr": "", "interrupted": False})
        self.result(sid, tu, out=out)
        return r

    def human(self, sid, text, ts=None):
        o = {"type": "user", "origin": {"kind": "human"}, "turnOrigin": "human", "message": {"role": "user", "content": text}}
        if ts:
            o["timestamp"] = ts
        self.append(sid, o)

    def inject(self, sid, text):
        self.append(sid, {"type": "attachment", "attachment": {"type": "hook_additional_context", "content": [text], "hookName": "PostToolUse:Bash", "hookEvent": "PostToolUse"}})

    def pad(self, sid, nbytes):
        line = {"type": "system", "subtype": "filler", "content": "x" * 1000}
        with open(self.tpath(sid), "a") as fh:
            for _ in range(nbytes // 1050):
                fh.write(json.dumps(line) + "\n")

    # ---- events
    def ev(self, event, sid, **kw):
        p = {"hook_event_name": event, "session_id": sid, "transcript_path": str(self.tpath(sid)), "cwd": str(self.repo)}
        p.update(kw)
        return p

    def post(self, sid, bash=None, **kw):
        p = self.ev("PostToolUse", sid, tool_name="Bash" if bash else "Read", tool_input={"command": bash} if bash else {"file_path": "/x"}, **kw)
        return self.run(p)

    def bind(self, sid, *goals, tokens=None):
        return self.call(sid, "focus.py bind {}".format(" ".join(goals)), tokens=tokens)

    def drop(self, sid):
        try:
            os.remove(self.state / "aur" / "focus" / sid)
        except OSError:
            pass

    def cache(self, sid):
        p = self.state / "aur" / "focus" / sid
        return json.loads(p.read_text()) if p.exists() else None

    def log(self):
        p = self.state / "aur" / "focus.log"
        return p.read_text().splitlines() if p.exists() else []


def ctx_of(r):
    """the additionalContext of a hook result, or ''"""
    try:
        return json.loads(r["out"])["hookSpecificOutput"]["additionalContext"]
    except (ValueError, KeyError):
        return ""


def cg(f, sid, key="goals"):
    """a field of the session's cache, or None when there is no cache"""
    c = f.cache(sid)
    return c.get(key) if c else None


def paths_in(text):
    return [l.split(": ", 1)[1] for l in text.splitlines() if l.startswith("FOCUS-GOAL-PATH: ")]


def fof(goal):
    """the FOCUS.md beside a goal: the file a reprint of that goal names"""
    return str(Path(goal).parent / "FOCUS.md")


def goals_of(text):
    """the GOAL.md beside each FOCUS.md a reprint carries (the fixtures' goals are bound; the reprint names their FOCUS.md)"""
    return [p[:-len("FOCUS.md")] + "GOAL.md" if p.endswith("FOCUS.md") else p for p in paths_in(text)]


def me():
    with open("/proc/{}/stat".format(os.getpid()), "rb") as fh:
        raw = fh.read().decode()
    return int(raw[raw.rindex(")") + 2:].split()[19])


def main():
    verbose = False
    for a in sys.argv[1:]:
        if a in ("-v", "--verbose"):
            verbose = True
        elif a in ("-h", "--help"):
            sys.stdout.write(USAGE)
            return 0
        else:
            sys.stderr.write(USAGE)
            return 64
    fails = total = 0

    def check(ok, label, detail=""):
        nonlocal fails, total
        total += 1
        fails += 0 if ok else 1
        if verbose or not ok:
            print("  [{}] {}".format("ok  " if ok else "FAIL", label))
            if not ok and detail:
                print("         " + str(detail)[:400])

    def fx():
        return tempfile.TemporaryDirectory()

    # ---------------------------------------------------------------- isolation
    with fx() as d:
        f = Fx(d)
        g1, g2 = f.goal("one"), f.goal("two", ours="other notes")
        r1, r2 = f.bind("s1", g1, tokens=10000), f.bind("s2", g2, tokens=10000)
        check(goals_of(ctx_of(r1)) == [g1] and goals_of(ctx_of(r2)) == [g2], "bind reprints only the session's own goal", (r1["out"][:200], r2["out"][:200]))
        check("our notes" not in ctx_of(r1) and "other notes" not in ctx_of(r1) and "our notes" not in ctx_of(r2) and "other notes" not in ctx_of(r2),
              "the reprint never carries a goal's Working notes: only the focus")
        check("auditor card" not in ctx_of(r1) and "closer to the original" in ctx_of(r1), "the checks section is not in the reprint, the owner's words are")
        f.asst("s1", tokens=95000)
        f.asst("s2", tokens=95000)
        a, b = f.post("s1"), f.post("s2")
        check(goals_of(ctx_of(a)) == [g1] and goals_of(ctx_of(b)) == [g2], "each session reprints only its own goal at the cadence", (a["out"][:100], b["out"][:100]))
        f.asst("s3", tokens=10000)
        r3 = f.bind("s3", g1, tokens=10000)
        r1b = f.bind("s1", g1, tokens=100000)
        check(goals_of(ctx_of(r3)) == [g1] and goals_of(ctx_of(r1b)) == [g1], "two sessions bound to one goal both reprint it")
        f.asst("s1", tokens=190000)
        f.asst("s3", tokens=100000)
        check(goals_of(ctx_of(f.post("s1"))) == [g1] and goals_of(ctx_of(f.post("s3"))) == [g1], "both reprint it again at their own crossing")
        check(cg(f, "s1") == [g1] and cg(f, "s2") == [g2], "each cache holds only its own binding")

    # ---------------------------------------------------------------- no loss
    with fx() as d:
        f = Fx(d)
        g1, g2 = f.goal("one"), f.goal("two")
        f.bind("sa", g1, tokens=10000)
        f.asst("sa", tokens=20000)
        rnd = random.Random(7)
        ok = True
        for i in range(8):
            if rnd.random() < 0.7:
                f.drop("sa")
            ev = rnd.choice(["post", "stop", "start"])
            if ev == "post":
                f.post("sa")
            elif ev == "stop":
                f.run(f.ev("Stop", "sa", stop_hook_active=False))
            else:
                f.run(f.ev("SessionStart", "sa", source="resume"))
            ok = ok and cg(f, "sa") == [g1]
        check(ok, "after cache deletions at random points, every next event re-derives the binding from the transcript")
        # the binding is what the CLI reported: newest bind/unbind wins, a failed bind does not count, and a `cd`, a
        # relative path or a refusal is resolved by the CLI alone (REVIEW.md finding 1)
        f.bind("sb", g1, tokens=5000)
        cmd = "focus.py bind {}".format(g2)
        tu = f.asst("sb", bash=cmd)
        f.result("sb", tu, err=True, out=f.cli(cmd))
        f.drop("sb")
        f.run(f.ev("SessionStart", "sb", source="resume"))
        check(cg(f, "sb") == [g1], "a bind that failed (is_error) is not the binding", f.cache("sb"))
        gx = f.goal("x/two")
        f.goal("two")
        f.call("sb", "cd x && focus.py bind two/GOAL.md")
        check(cg(f, "sb") == [gx], "after `cd x &&` the hook binds the file the CLI bound (x/two), not the session cwd's", f.cache("sb"))
        f.drop("sb")
        f.run(f.ev("SessionStart", "sb", source="resume"))
        check(cg(f, "sb") == [gx], "recovery from the transcript binds the same file the CLI bound", f.cache("sb"))
        f.call("sb", "echo settle")                      # the rebuilt cache holds no hash of the focus: its first call reprints it once
        notes = f.repo / "NOTES.md"
        notes.write_text("not a goal\n")
        r = f.call("sb", "focus.py bind {}; echo done".format(notes))
        check(ctx_of(r) == "" and cg(f, "sb") == [gx], "a bind the CLI refused (not a GOAL.md) binds and reprints nothing", (ctx_of(r)[:80], f.cache("sb")))
        r = f.call("sb", "focus.py bind {} {}; echo done".format(g1, f.repo / "missing" / "GOAL.md"))
        check(ctx_of(r) == "" and cg(f, "sb") == [gx], "a bind the CLI refused in part binds nothing", f.cache("sb"))
        r = f.call("sb", "cat <<'EOF'\nfocus.py bind {}\nEOF".format(g1))
        check(ctx_of(r) == "" and cg(f, "sb") == [gx], "a heredoc that merely contains a bind line binds nothing", f.cache("sb"))
        f.call("sb", "focus.py unbind")
        f.drop("sb")
        f.run(f.ev("SessionStart", "sb", source="resume"))
        check(cg(f, "sb") == [], "the newest unbind leaves the session unbound", f.cache("sb"))
        f.call("sb", "echo python3 focus.py bind {}".format(g1))
        f.drop("sb")
        f.run(f.ev("SessionStart", "sb", source="resume"))
        check(cg(f, "sb") == [], "a command that merely mentions focus.py is not a bind", f.cache("sb"))

    # ---------------------------------------------------------------- pruning, agents, end
    with fx() as d:
        f = Fx(d)
        g1 = f.goal("one")
        before = Path(g1).read_bytes()
        cd = f.state / "aur" / "focus"
        cd.mkdir(parents=True)
        (cd / "dead").write_text(json.dumps({"pid": 4194303, "tau": 5, "goals": [g1], "c_last": 0}))
        (cd / "reused").write_text(json.dumps({"pid": os.getpid(), "tau": me() + 1, "goals": [g1], "c_last": 0}))
        (cd / "alive").write_text(json.dumps({"pid": os.getpid(), "tau": me(), "goals": [g1], "c_last": 0}))
        f.run(f.ev("SessionStart", "newone", source="startup"))
        check(not (cd / "dead").exists(), "a cache whose process is gone is pruned at SessionStart")
        check(not (cd / "reused").exists(), "a cache whose pid is live but whose starttime differs is pruned")
        check((cd / "alive").exists() and (cd / "newone").exists(), "a live session's cache and the new session's cache stay")
        check(Path(g1).read_bytes() == before, "the goal file is never touched by pruning")
        f.run(f.ev("SessionEnd", "newone"))
        check(not (cd / "newone").exists() and (cd / "alive").exists(), "SessionEnd deletes this session's cache only")
        (cd / "dead2").write_text(json.dumps({"pid": 4194303, "tau": 5, "goals": [], "c_last": None}))
        r = f.run(None, args=("prune",), stdin="", via_claude=False)
        check(r["rc"] == 0 and not (cd / "dead2").exists() and (cd / "alive").exists(), "focus.py prune removes the dead and keeps the live", r)
        r = f.run(f.ev("PostToolUse", "ag", tool_name="Bash", tool_input={"command": "python3 /x/focus.py bind " + g1}, agent_id="a1"))
        check(r["out"] == "" and f.cache("ag") is None, "an event that carries agent_id is ignored", r)

    # ---------------------------------------------------------------- the event's own shape is logged (PROCESS 10)
    with fx() as d:
        f = Fx(d)
        f.run(f.ev("SessionStart", "shp", source="compact", model="m", agent_type="x"))
        ln = [l for l in f.log() if "event=hook-event" in l]
        check(len(ln) == 1 and 'hook_event_name="SessionStart"' in ln[0] and 'source="compact"' in ln[0] and "transcript_path=" in ln[0], "a SessionStart logs its name, source and transcript_path", ln)
        check(len(ln) == 1 and 'keys="agent_type,cwd,hook_event_name,model,session_id,source,transcript_path"' in ln[0], "and the payload's key names, sorted, never their values", ln)
        f.run(f.ev("Stop", "shp", stop_hook_active=False, agent_id="a9"))
        ln = [l for l in f.log() if "event=hook-event" in l and 'hook_event_name="Stop"' in l]
        check(len(ln) == 1 and "agent_id" in ln[0], "an event that carries agent_id is logged with that key, then ignored", ln)

    # ---------------------------------------------------------------- status on a timer (a goal folder's STATUS.cmd)
    def status_case(cmd, name):
        d_ = tempfile.TemporaryDirectory()
        fxs = Fx(Path(d_.name))
        g = fxs.goal(name)
        (Path(g).parent / "STATUS.cmd").write_text(cmd + "\n")
        return d_, fxs, g

    def status_lines(fxs):
        return [l for l in fxs.log() if "event=status" in l]

    d_, f, g = status_case("echo STATUSLINE-A", "st1")
    with d_:
        r = f.bind("ss", g, tokens=100000)
        check("STATUSLINE-A" in ctx_of(r) and "FOCUS-BEGIN" in ctx_of(r), "the bind's reprint carries the goal folder's STATUS.cmd output", ctx_of(r)[:200])
        ln = status_lines(f)
        check(len(ln) == 1 and "rule=bound this session" in ln[0] and "bytes=" in ln[0] and "ms=" in ln[0], "every status run goes to focus.log with the reason, the bytes and the time", ln)
        check(ctx_of(f.post("ss")) == "", "a call soon after the status: nothing")
        c = f.cache("ss")
        c["status_t"] = time.time() - 1799 + 60
        (f.state / "aur" / "focus" / "ss").write_text(json.dumps(c))
        check(ctx_of(f.post("ss")) == "", "29 minutes after the last status: nothing")
        c["status_t"] = time.time() - 1801
        (f.state / "aur" / "focus" / "ss").write_text(json.dumps(c))
        out = ctx_of(f.post("ss"))
        check("STATUSLINE-A" in out and "FOCUS-BEGIN" not in out, "30 minutes after the last status: the status alone, at the next tool call", out[:200])
        check(ctx_of(f.post("ss")) == "", "and then nothing until 30 minutes pass again")
        check(len(status_lines(f)) == 2 and any("timer" in l for l in status_lines(f)), "the timer run is logged with its reason", status_lines(f))
    d_, f, g = status_case("sh -c 'echo oops 1>&2; exit 3'", "st2")
    with d_:
        out = ctx_of(f.bind("sf", g, tokens=100000))
        lines = [l for l in out.splitlines() if "STATUS" in l and "exit 3" in l]
        check(len(lines) == 1 and "oops" in lines[0] and "echo oops" in lines[0], "a non-zero exit injects one line naming the command, the exit and the stderr tail", out[:300])
    d_, f, g = status_case("sleep 30", "st3")
    with d_:
        os.environ["FOCUS_STATUS_TIMEOUT"] = "1"
        try:
            out = ctx_of(f.bind("sg", g, tokens=100000))
        finally:
            os.environ.pop("FOCUS_STATUS_TIMEOUT", None)
        check(any("STATUS" in l and "timed out" in l and "sleep 30" in l for l in out.splitlines()), "a timeout injects one line naming the command", out[:300])
    d_, f, g = status_case("python3 -c \"print('x' * 12000)\"", "st4")
    with d_:
        out = ctx_of(f.bind("sh", g, tokens=100000))
        check(len(out) <= 9800 and "STATUS" in out and "x" * 100 not in out and "FOCUS-BEGIN" in out, "output over the budget injects a pointer line, not the output", (len(out), out[-300:]))
        ln = status_lines(f)
        check(len(ln) == 1 and 'bytes="12001"' in ln[0], "the log records the bytes of the run", ln)

    # ---------------------------------------------------------------- a pinned ## Status section, and the status when the main thread settles
    def with_status_section(fxs, g):
        fp = Path(g).parent / "FOCUS.md"
        fp.write_text(fp.read_text().replace("## Foundation", '## Status\n\n- "{}" (docs/src.md:2, 2026-11-12)\n\n## Foundation'.format(QUOTE2)))
        return fp

    d_, f, g = status_case("echo GEN-OUT", "ss1")
    with d_:
        with_status_section(f, g)
        out = ctx_of(f.bind("sx", g, tokens=100000))
        i_sec, i_out, i_found = out.find("## Status"), out.find("STATUS-OUTPUT (generated "), out.find("## Foundation")
        check(0 < i_sec < i_out < i_found and "GEN-OUT" in out[i_out:i_found] and out.count("GEN-OUT") == 1,
              "the injection puts STATUS-OUTPUT (generated <time>) right after the ## Status section, before Foundation", out[:600])
        check(len(out) <= 9800, "the injection with the status output stays within the budget", len(out))
    d_, f, g = status_case("echo GEN-OUT", "ss2")
    with d_:
        out = ctx_of(f.bind("sy", g, tokens=100000))
        check("STATUS-OUTPUT" not in out and "GEN-OUT" in out, "a focus without a ## Status section keeps today's injection (STATUS after the focus)", out[-300:])
    d_, f, g = status_case("echo GEN-SETTLED", "ss3")
    with d_:
        with_status_section(f, g)
        f.bind("sz", g, tokens=100000)
        base = len(status_lines(f))
        def age(sid, secs):
            c_ = f.cache(sid)
            c_["status_t"] = time.time() - secs
            (f.state / "aur" / "focus" / sid).write_text(json.dumps(c_))
        age("sz", 300)
        f.run(f.ev("Stop", "sz", stop_hook_active=False, background_tasks=[], session_crons=[]))
        check(not (f.cache("sz") or {}).get("status_pending"), "a settled Stop within 10 minutes of the last status records nothing", f.cache("sz"))
        age("sz", 601)
        r = f.run(f.ev("Stop", "sz", stop_hook_active=False, background_tasks=[], session_crons=[]))
        check(r["out"] == "" and "block" not in r["out"], "a settled Stop sends nothing back (it never makes the model continue)", r["out"][:200])
        check(len(status_lines(f)) == base and (f.cache("sz") or {}).get("status_pending"), "a settled Stop with no running agents records a pending status and runs nothing yet", f.cache("sz"))
        r = f.run(f.ev("UserPromptSubmit", "sz", prompt="go on"))
        out = ctx_of(r)
        check("GEN-SETTLED" in out and "FOCUS-BEGIN" not in out, "the next prompt injects the pending status", r["out"][:300])
        check(not (f.cache("sz") or {}).get("status_pending") and ctx_of(f.run(f.ev("UserPromptSubmit", "sz", prompt="again"))) == "",
              "the pending status is spent by that injection and the timer restarts")
        check(any("settled" in l for l in status_lines(f)), "the settled run is logged with its rule", status_lines(f))
        age("sz", 601)
        f.run(f.ev("Stop", "sz", stop_hook_active=False, background_tasks=[], session_crons=[]))
        out = ctx_of(f.post("sz"))
        check("GEN-SETTLED" in out, "a pending status is also injected at the next tool call", out[:200])
        c = f.cache("sz")
        c["status_t"] = time.time() - 1801
        (f.state / "aur" / "focus" / "sz").write_text(json.dumps(c))
        check("GEN-SETTLED" in ctx_of(f.run(f.ev("UserPromptSubmit", "sz", prompt="after a while"))), "the timer also fires at the next prompt, 30 minutes after the last status")
    d_, f, g = status_case("echo GEN-BUSY", "ss4")
    with d_:
        f.bind("sw", g, tokens=100000)
        f.run(f.ev("Stop", "sw", stop_hook_active=False, background_tasks=[{"id": "b1", "type": "subagent", "status": "running", "description": "worker"}], session_crons=[]))
        check(not (f.cache("sw") or {}).get("status_pending"), "a settled-looking Stop with a running agent records nothing", f.cache("sw"))
        f.run(f.ev("Stop", "sw", stop_hook_active=False, agent_id="a1", background_tasks=[], session_crons=[]))
        check(not (f.cache("sw") or {}).get("status_pending"), "a subagent's Stop records nothing", f.cache("sw"))

    # ---------------------------------------------------------------- cadence
    with fx() as d:
        f = Fx(d)
        g1 = f.goal("one")
        f.bind("sc", g1, tokens=100000)
        f.asst("sc", tokens=150000)
        check(ctx_of(f.post("sc")) == "", "+50k since the last reprint: nothing")
        f.asst("sc", tokens=179000)
        check(ctx_of(f.post("sc")) == "", "+79k: nothing")
        f.asst("sc", tokens=180000)
        procs = [f.popen(None) for _ in range(8)]
        outs = []
        for p in procs:
            p.stdin.write(json.dumps(f.ev("PostToolUse", "sc", tool_name="Read", tool_input={"file_path": "/x"})))
            p.stdin.close()
        for p in procs:
            outs.append(ctx_of(json.loads(p.stdout.read())))
            p.wait()
        n = sum(1 for o in outs if o)
        check(n == 1, "8 concurrent calls on one assistant message across the +80k crossing: exactly one reprint", "reprints={}".format(n))
        check(cg(f, "sc", "c_last") == 180000, "the crossing sets c_last to the context", f.cache("sc"))
        f.asst("sc", tokens=259000)
        check(ctx_of(f.post("sc")) == "", "+79k after the crossing: nothing")
        f.asst("sc", tokens=260000)
        check(goals_of(ctx_of(f.post("sc"))) == [g1], "the next +80k reprints again")
        # an unbound session never reprints; an unbound-by-command session stops
        f.asst("su", tokens=500000)
        check(ctx_of(f.post("su")) == "" and cg(f, "su") == [], "an unbound session never reprints at any size")
        f.call("sc", "focus.py unbind", tokens=400000)
        f.asst("sc", tokens=900000)
        check(ctx_of(f.post("sc")) == "" and cg(f, "sc") == [], "after unbind the session reprints nothing")

    # ---------------------------------------------------------------- compaction
    # The design in symbols. S is the bound session, T its transcript (append-only bytes, |T| its length now). A_i are
    # the contexts the platform runs under S's session id (delegates). Recorded shape: A_i's PostToolUse and Stop carry
    # agent_id (dropped at the door); A_i's SessionStart(compact) does not, and it names S's session id and S's T.
    #   SS(off)   a SessionStart with source=compact while |T| = off: from S or from some A_i, indistinguishable here
    #   b(beta)   a record {type: system, subtype: compact_boundary} as its own line of T at byte beta. S's own
    #             compaction writes one after its SS returns and before S's next event (beta > off); an A_i writes none
    #             to T (it writes its boundary to its own transcript)
    #   E         S's own next event: PostToolUse (a Stop settles nothing: it is never sent back)
    # State kappa (the claim, an offset or none), c_last (the context at the last reprint, or none).
    #   SS(off):  kappa := kappa if kappa is set else off; nothing emitted; c_last unchanged
    #   E:        if kappa is set: B := {beta in T : beta >= min(sigma, kappa)} (Round 4, below); kappa := none;
    #             B nonempty -> c_last := none and E carries one injection (as PostToolUse context)
    #             B empty    -> nothing emitted, c_last unchanged, logged INFO with the route
    #   every own E (and bind, unbind): sigma := |T| after it is handled
    #   bind / unbind: kappa := none (the bind's own reprint is the one the context needs; an unbound session owes none)
    # Invariant: between two of S's own events, one or more own compactions give exactly one reprint, at the later event;
    # compactions of other contexts alone give none and leave c_last as it was. Event orders, and the case for each:
    #   O1 own SS, b, PostToolUse                  "sk"   O2 delegate SS, PostToolUse             "dg"
    #   O3 delegate SS, own SS, b, PostToolUse      "do"   O4 own SS, b, delegate SS, PostToolUse  "od"
    #   O5 own SS, b, Stop with no tool between (silent), PostToolUse "st"   O6 delegate SS, Stop with no tool        "ds"
    #   O7 own SS, b, own SS, b (second compaction before confirmation), PostToolUse                "tw"
    #   O8 own SS, b, SessionStart(resume), PostToolUse "rs"   O9 delegate SS, a boundary quoted in a tool result "qt"
    #   O10 own SS, b, then a bind or an unbind as the next event "bd", "ub"   O11 manual /compact then Stop: "mc" below
    #   O12 own SS, b, the claim judged while T is unreadable (kept, WARNING), then a readable event "ur"
    #   O13 own b written BEFORE its SS (beta < off: the order is a realization window, not a guarantee), PostToolUse "bb";
    #       and a delegate SS after an own boundary an earlier own event already observed: nothing "bo"
    # Round 4: sigma, the length of T at S's previous own event (recorded at every own PostToolUse and Stop), is where the
    # search starts: B := {beta in T : beta >= min(sigma, kappa)} (kappa alone when sigma is unknown). Every boundary
    # in T belongs to S (a delegate writes its own to its own transcript), and every one before sigma was in T at an own
    # event already, so B holds exactly S's compactions since its last own event, whichever side of SS they were written.
    # Every O-case was run against the hook before the claim design (it reprinted at SS and reset c_last there) and fails
    # on it: a reprint at a claim, c_last reset, or two reprints for one boundary. O10 also fails on the first claim
    # design (a bind or unbind left the claim to reprint again).
    with fx() as d:
        f = Fx(d)
        g1 = f.goal("one")
        BOUNDARY = {"type": "system", "subtype": "compact_boundary"}

        def shown(r):
            """1 when a hook result carries a compaction reprint of g1 (as context, or as a Stop sent back with it)"""
            t = ctx_of(r)
            if not t and r["out"]:
                try:
                    o = json.loads(r["out"])
                    t = o.get("reason", "") if o.get("decision") == "block" else ""
                except ValueError:
                    t = ""
            return 1 if fof(g1) in t and "compaction" in t else 0

        def own(sid):                       # S's own compaction: SS, then the boundary it writes before its next event
            r = f.run(f.ev("SessionStart", sid, source="compact"))
            f.append(sid, BOUNDARY)
            return shown(r)

        def deleg(sid):                     # another context's compaction under S's id: SS only (recorded: agent_type set)
            return shown(f.run(f.ev("SessionStart", sid, source="compact", agent_type="worker")))

        # O1
        f.bind("sk", g1, tokens=150000)
        n = own("sk")
        check(n == 0, "O1 SessionStart(compact) emits nothing: it cannot tell its own compaction from a delegate's", n)
        m = shown(f.post("sk")) + shown(f.post("sk"))
        check(n + m == 1 and m == 1, "O1 own compaction: exactly one reprint, at the next own PostToolUse", (n, m))
        check(any('route="confirmed-by-own-boundary"' in l for l in f.log()), "O1 logged as confirmed by the session's own boundary")
        f.asst("sk", tokens=20000)
        check(ctx_of(f.post("sk")) == "" and cg(f, "sk", "c_last") == 20000, "O1 c_last is reset and seeds from the shrunken context", f.cache("sk"))
        f.asst("sk", tokens=99000)
        check(ctx_of(f.post("sk")) == "", "O1 and the cadence counts from there")
        f.asst("sk", tokens=101000)
        check(goals_of(ctx_of(f.post("sk"))) == [g1], "O1 +81k after the seed reprints")
        r = f.run(f.ev("SessionStart", "unb", source="compact"))
        check(ctx_of(r) == "", "a compaction in an unbound session prints nothing")

        # O2: the field symptom; the cadence must keep counting from the supervisor's own c_last
        f.bind("dg", g1, tokens=150000)
        n = deleg("dg")
        f.asst("dg", tokens=151000)
        n += shown(f.post("dg"))
        check(n == 0, "O2 a delegate's compaction reprints nothing", n)
        check(cg(f, "dg", "c_last") == 150000, "O2 and leaves c_last where the supervisor's own reprint set it", f.cache("dg"))
        ln = [l for l in f.log() if 'route="no-compact-boundary-in-own-transcript"' in l and "session=dg " in l]
        check(len(ln) == 1 and 'agent_type="worker"' in ln[0], "O2 logged at INFO with the route and the payload's agent_type", ln)
        f.asst("dg", tokens=230500)
        check(goals_of(ctx_of(f.post("dg"))) == [g1], "O2 the cadence fires at +80k from the supervisor's c_last, not from a reseed", f.cache("dg"))

        # O3, O4: interleaved, one boundary, one reprint
        for sid, first, second in (("do", deleg, own), ("od", own, deleg)):
            f.bind(sid, g1, tokens=150000)
            n = first(sid) + second(sid)
            n += sum(shown(f.post(sid)) for _ in range(3))
            check(n == 1, "{} delegate and own compactions interleaved ({} first): one reprint".format(
                "O3" if sid == "do" else "O4", first.__name__), n)

        # O5: no tool between the compaction and the stop: the Stop sends nothing back and keeps the claim; the next tool call carries it once
        f.bind("st", g1, tokens=150000)
        n = own("st")
        r1 = f.run(f.ev("Stop", "st", stop_hook_active=False, last_assistant_message="a"))
        r2 = f.run(f.ev("Stop", "st", stop_hook_active=False, last_assistant_message="a"))
        check(n == 0 and r1["out"] == "" and r2["out"] == "", "O5 a compaction then a stop with no tool: the Stop prints and blocks nothing", (r1["out"][:100], r2["out"][:100]))
        check(cg(f, "st", "claim_off") is not None, "O5 and the claim is kept for the next tool call", f.cache("st"))
        m = shown(f.post("st")) + shown(f.post("st"))
        check(m == 1, "O5 the next tool call carries the compaction's injection once", m)

        # O6: a delegate's compaction then the supervisor's stop: nothing owed, nothing lost
        f.inject("ds", ctx_of(f.bind("ds", g1, tokens=150000)))
        f.asst("ds", tokens=151000, text="{} and {}".format(B1, B2))
        n = deleg("ds")
        f.asst("ds", tokens=152000, text="an answer")
        r = f.run(f.ev("Stop", "ds", stop_hook_active=False, last_assistant_message="an answer"))
        check(n + shown(r) == 0 and '"block"' not in r["out"], "O6 a delegate's compaction then a stop: no reprint, no send-back", r["out"][:150])
        check(cg(f, "ds", "c_last") == 150000, "O6 and c_last is unchanged", f.cache("ds"))  # no PostToolUse ran, so only a reset moves it

        # O7: a second own compaction before the first is confirmed
        f.bind("tw", g1, tokens=150000)
        n = own("tw") + own("tw")
        n += sum(shown(f.post("tw")) for _ in range(3))
        check(n == 1, "O7 two own compactions before one own event: one reprint", n)

        # O8: a resume between the compaction and the next own event
        f.bind("rs", g1, tokens=150000)
        n = own("rs")
        n += shown(f.run(f.ev("SessionStart", "rs", source="resume")))
        check(n == 0, "O8 neither the compaction nor the resume emits", n)
        m = shown(f.post("rs")) + shown(f.post("rs"))
        check(n == 0 and m == 1, "O8 the resumed session's next own event carries the reprint once", (n, m))

        # O9: a boundary quoted (escaped) inside a tool result is not a boundary
        f.bind("qt", g1, tokens=150000)
        n = deleg("qt")
        f.result("qt", f.asst("qt", tokens=151000), out='{"type":"system","subtype":"compact_boundary"}')
        n += shown(f.post("qt"))
        check(n == 0 and cg(f, "qt", "c_last") == 150000, "O9 a quoted boundary inside a tool result confirms nothing", (n, f.cache("qt")))

        # O12: the own transcript cannot be read when the claim is judged: the claim is kept (never silently spent) and
        # the next own event that can read it settles it
        f.bind("ur", g1, tokens=150000)
        own("ur")
        k = len(f.log())
        os.chmod(f.tpath("ur"), 0)
        try:
            r = f.run(f.ev("PostToolUse", "ur", tool_name="Read", tool_input={"file_path": "/x"}))
        finally:
            os.chmod(f.tpath("ur"), 0o600)
        ln = [l for l in f.log()[k:] if "payload-shape" not in l]
        check(cg(f, "ur", "claim_off") is not None, "O12 an unreadable own transcript keeps the claim", f.cache("ur"))
        check(any("level=ERROR " in l and "rule=fault " in l and str(f.tpath("ur")) in l and "Permission" in l for l in ln),
              "O12 logged at ERROR with the path and the error", [l[40:220] for l in ln])
        n = shown(f.post("ur")) + shown(f.post("ur"))
        check(n == 1, "O12 the next own event that reads the transcript reprints once", n)
        # O13: the boundary is written before SessionStart runs
        f.bind("bb", g1, tokens=150000)
        f.post("bb")
        f.append("bb", BOUNDARY)
        n = shown(f.run(f.ev("SessionStart", "bb", source="compact")))
        m = shown(f.post("bb")) + shown(f.post("bb"))
        check(n == 0 and m == 1, "O13 a boundary written before its SessionStart still confirms the claim: one reprint", (n, m, f.cache("bb")))
        # an own boundary already observed by an own event is never re-counted for a later delegate's claim
        f.bind("bo", g1, tokens=150000)
        own("bo")
        m = shown(f.post("bo"))
        f.asst("bo", tokens=30000)
        f.post("bo")
        n = deleg("bo") + shown(f.post("bo")) + shown(f.post("bo"))
        check(m == 1 and n == 0, "O13 a delegate's claim after an own boundary already observed reprints nothing", (m, n))
        # O13: sigma costs nothing per call: a bound call that changes nothing writes no cache, and the rule still holds
        # after a run of them (sigma is set where boundaries are accounted for: at a settle and at a bind or unbind)
        f.inject("ns", ctx_of(f.bind("ns", g1, tokens=150000)))
        f.asst("ns", tokens=150200, text="{} and {}".format(B1, B2))
        f.run(f.ev("Stop", "ns", stop_hook_active=False, last_assistant_message="ok"))   # the bind's own reprint, judged
        cp = f.state / "aur" / "focus" / "ns"
        st0 = os.stat(cp)
        for t in (150500, 151000, 151500):
            f.asst("ns", tokens=t)
            f.post("ns")
        f.run(f.ev("Stop", "ns", stop_hook_active=False, last_assistant_message="ok"))
        f.run(f.ev("Stop", "ns", stop_hook_active=False, last_assistant_message="ok"))
        st1 = os.stat(cp)
        check((st1.st_ino, st1.st_mtime_ns) == (st0.st_ino, st0.st_mtime_ns),
              "O13 bound calls that change nothing write no cache (sigma adds no per-call write)", (st0.st_mtime_ns, st1.st_mtime_ns))
        f.append("ns", BOUNDARY)
        n = shown(f.run(f.ev("SessionStart", "ns", source="compact")))
        m = shown(f.post("ns")) + shown(f.post("ns"))
        check(n == 0 and m == 1, "O13 after no-write calls, a boundary written before its SessionStart still reprints once", (n, m))
        f.asst("ns", tokens=30000)
        f.post("ns")
        n = deleg("ns") + shown(f.post("ns"))
        check(n == 0, "O13 and a later delegate's claim finds that consumed boundary behind sigma: nothing", n)
        # O10: the next own event after a compaction is a bind (its reprint is the one) or an unbind (none owed)
        f.bind("bd", g1, tokens=150000)
        n = own("bd")
        r = f.bind("bd", g1, tokens=40000)
        n += shown(f.post("bd")) + shown(f.post("bd"))
        check(goals_of(ctx_of(r)) == [g1] and n == 0, "O10 a bind as the next event reprints once and the compaction adds none", n)
        f.bind("ub", g1, tokens=150000)
        n = own("ub")
        f.call("ub", "focus.py unbind", tokens=40000)
        r = f.bind("ub", g1, tokens=50000)
        n += shown(f.post("ub")) + shown(f.post("ub"))
        check(goals_of(ctx_of(r)) == [g1] and n == 0, "O10 an unbind then a later bind: the old compaction owes nothing", n)

    # ---------------------------------------------------------------- injection only (owner, 2026-11-29: never print the foundation again)
    two = ((QUOTE1, "docs/src.md:2"), (QUOTE2, "docs/src.md:2"))

    def skill_file(f, name, body):
        p = f.repo / ".claude" / "skills" / name / "SKILL.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("---\nname: {}\n---\n{}\n".format(name, body))
        return p

    def invoke(f, sid, name, tokens):
        """the Skill tool call as the transcript records it (the usage is the context at that call)"""
        f.n += 1
        msg = {"role": "assistant", "model": "m", "content": [{"type": "tool_use", "id": "sk{}".format(f.n), "name": "Skill", "input": {"skill": name}}],
               "usage": {"input_tokens": 3, "cache_creation_input_tokens": 0, "cache_read_input_tokens": tokens - 3}}
        f.append(sid, {"type": "assistant", "isSidechain": False, "cwd": str(f.repo), "message": msg})

    with fx() as d:
        f = Fx(d)
        g = f.goal("one", quotes=two)
        r = f.bind("in1", g, tokens=20000)
        t = ctx_of(r)
        check(QUOTE1 in t and QUOTE2 in t and "FOCUS-BEGIN" in t, "the injection carries the focus", t[:200])
        check("do NOT print" in t, "the injection carries a do-not-print line", t[:300])
        check(all(w in t for w in ("track the plan", "self-evident", "audit against the brief", "audit against the plan", "Never continue against a plan", "thinking skill")),
              "the injection carries the divergence ladder", t[:900])
        check(not any(w in t.lower() for w in ("put each", "in your next reply", "link line", "stop hook", "verbatim in your")), "and no instruction to print it in the reply", t[:400])
        check("Link line" not in t and "[{}]".format(fof(g)) not in t, "and no link line to end a reply with")
        # the Stop is never sent back for the focus, whatever the reply holds
        f.human("in1", "go")
        f.inject("in1", t)                               # the injection is in the transcript, as the harness records it
        f.asst("in1", tokens=21000, text="a reply that carries none of the focus")
        quiet = True
        for hook_active in (False, True):
            r = f.run(f.ev("Stop", "in1", stop_hook_active=hook_active, last_assistant_message="a reply that carries none of the focus"))
            quiet = quiet and r["out"] == ""
        f.drop("in1")
        r = f.run(f.ev("Stop", "in1", stop_hook_active=False, last_assistant_message="again nothing"))
        quiet = quiet and r["out"] == ""
        check(quiet, "the Stop never blocks for a missing focus block (reply without it, with stop_hook_active, after a cache rebuild)", r["out"][:200])
        check(not any("block-once" in l or "owed" in l for l in f.log()), "and the log holds no read-back line", [l[40:160] for l in f.log() if "owed" in l or "block" in l])
        # the log keeps one line per injection: the event, the bytes, the skills
        ln = [l for l in f.log() if "event=inject " in l and "session=in1 " in l]
        check(len(ln) == 1 and "reason=" in ln[0] and 'bytes="{}"'.format(len(t.encode())) in ln[0] and "skills=- " in ln[0] and "pointers=- " in ln[0] and "bound this session" in ln[0],
              "the log line of an injection names the event, the bytes, the skills and the pointers", ln)

    # R(e): the invoked skills that are stale
    with fx() as d:
        f = Fx(d)
        g = f.goal("one", quotes=two)
        for n in ("alpha", "beta", "gamma"):
            skill_file(f, n, "{}-BODY".format(n.upper()))
        invoke(f, "re", "beta", 19999)                   # 80,001 behind the event at 100,000: stale
        f.bind("re", g, tokens=20000)
        invoke(f, "re", "alpha", 20000)                  # exactly 80,000 behind: not more than, so held
        f.asst("re", tokens=99000)
        check(ctx_of(f.post("re")) == "", "no event before +80k")
        f.asst("re", tokens=100000)
        t = ctx_of(f.post("re"))
        check(goals_of(t) == [g] and "BETA-BODY" in t and "ALPHA-BODY" not in t and "GAMMA-BODY" not in t,
              "R(e) holds an invoked skill exactly when it is more than 80,000 tokens back (80,001 in, 80,000 out, never invoked out)", t[-300:])
        check("do NOT print" in t, "the cadence injection carries the do-not-print line too")
        ln = [l for l in f.log() if "event=inject " in l and "session=re " in l]
        check(len(ln) == 2 and 'skills="beta"' in ln[1] and "pointers=- " in ln[1] and 'bytes="{}"'.format(len(t.encode())) in ln[1] and "context +80k" in ln[1],
              "the log line names the event, the bytes and the skills refreshed", ln)
        f.asst("re", tokens=180000)
        t = ctx_of(f.post("re"))
        check(goals_of(t) == [g] and "BETA-BODY" not in t and "ALPHA-BODY" in t, "the next event: beta was refreshed 80,000 ago (held), alpha is now stale", t[-300:])
        f.asst("re", tokens=260000)
        t = ctx_of(f.post("re"))
        check("BETA-BODY" in t and "ALPHA-BODY" not in t, "a refreshed skill is stale again 80,001 tokens after its refresh", t[-300:])
    with fx() as d:
        f = Fx(d)
        g = f.goal("one", quotes=two)
        for n in ("gamma", "delta"):
            skill_file(f, n, "{}-BODY".format(n.upper()))
        f.bind("rc", g, tokens=150000)
        invoke(f, "rc", "gamma", 150500)
        f.run(f.ev("SessionStart", "rc", source="compact"))
        f.append("rc", {"type": "system", "subtype": "compact_boundary"})
        invoke(f, "rc", "delta", 21000)                  # loaded after the compaction
        f.asst("rc", tokens=22000)
        t = ctx_of(f.post("rc"))
        check("after a compaction" in t and "GAMMA-BODY" in t and "DELTA-BODY" not in t,
              "after a compaction R(e) holds the skill loaded before it and not the one loaded after", t[-300:])
    # over the limit: pointer lines
    with fx() as d:
        f = Fx(d)
        g = f.goal("one", quotes=two)
        big = skill_file(f, "huge", "H" * 12000)
        skill_file(f, "small", "SMALL-BODY")
        invoke(f, "ov", "huge", 100)
        invoke(f, "ov", "small", 100)
        invoke(f, "ov", "plugin:other", 100)
        f.bind("ov", g, tokens=10000)
        f.asst("ov", tokens=90000)
        t = ctx_of(f.post("ov"))
        check(len(t) <= 9800, "the injection stays under the 9,800-character limit", len(t))
        check("re-read the huge skill: {}".format(big) in t and "HHHH" not in t, "a skill that does not fit gets one pointer line with its path, not its body", t[-400:])
        check("SMALL-BODY" in t, "a skill that fits is still injected whole", t[-700:])
        check("re-read the plugin:other skill: " in t, "a skill with no file here gets a pointer line too", t[-300:])
        ln = [l for l in f.log() if "event=inject " in l and "session=ov " in l]
        check(ln and 'skills="small"' in ln[-1] and 'pointers="huge,plugin:other"' in ln[-1], "the log line names the skills and the pointers apart", ln[-1:])
    # a manual /compact's reprint
    with fx() as d:
        f = Fx(d)
        g = f.goal("one", quotes=two)
        f.human("mc", "first")
        f.bind("mc", g, tokens=150000)
        f.asst("mc", tokens=151000, text="{} and {}".format(B1, B2))
        f.run(f.ev("SessionStart", "mc", source="compact"))
        f.append("mc", {"type": "system", "subtype": "compact_boundary"},
                 {"type": "user", "isCompactSummary": True, "message": {"role": "user", "content": "summary"}})
        f.human("mc", "next question after the compaction")
        f.asst("mc", tokens=20000, text="an answer without the goal")
        r = f.run(f.ev("Stop", "mc", stop_hook_active=False, last_assistant_message="an answer without the goal"))
        check(r["out"] == "", "a manual /compact's Stop is not sent back", r["out"][:200])
        t = ctx_of(f.post("mc"))
        check(goals_of(t) == [g] and "after a compaction" in t, "its injection comes with the next tool call", t[:200])

    # ---------------------------------------------------------------- checker
    with fx() as d:
        f = Fx(d)
        tdir = f.home / ".claude" / "projects" / "p"
        tdir.mkdir(parents=True)
        sid = "0a1b2c3d-1111-2222-3333-444455556666"
        (tdir / (sid + ".jsonl")).write_text(
            json.dumps({"type": "user", "timestamp": "2026-11-12T12:00:00.000Z", "message": {"role": "user", "content": "line one"}}) + "\n"
            + json.dumps({"type": "user", "timestamp": "2026-11-12T12:00:00.000Z", "message": {"role": "user", "content": [{"type": "text", "text": "the owner wants   the thing\nwrapped over lines"}]}}) + "\n")

        def chk(quotes):
            g = f.goal("c", quotes=quotes)
            return f.run(None, args=("check", g), stdin="", via_claude=False)
        r = chk(((QUOTE1, "docs/src.md:2"), ("the owner wants the thing wrapped over lines", "transcript 0a1b2c3d line 2")))
        check(r["rc"] == 0 and "ok: 2" in r["out"], "verbatim fragments pass, both source kinds (whitespace normalised)", r)
        r = chk(((QUOTE1 + " ... and also " + QUOTE2, "docs/src.md:2"),))
        check(r["rc"] == 0, "a quote with `...` is checked fragment by fragment", r)
        r = chk((("Make the picture nearer to the original", "docs/src.md:2"),))
        check(r["rc"] == 1 and "not verbatim" in r["err"] and "docs/src.md:2" in r["err"], "a paraphrase is refused, naming fragment and source", r)
        r = chk(((QUOTE1, "docs/src.md:3"),))
        check(r["rc"] == 1 and "not verbatim" in r["err"], "a wrong line is refused", r)
        r = chk(((QUOTE1, "docs/nothere.md:2"),))
        check(r["rc"] == 1 and "no such file" in r["err"], "a missing source file is refused", r)
        r = chk(((QUOTE1, "docs/src.md:99"),))
        check(r["rc"] == 1 and "lines" in r["err"], "a line past the end is refused", r)
        r = chk((("x", "transcript ffffffff line 1"),))
        check(r["rc"] == 1 and "no transcript" in r["err"], "a missing transcript is refused", r)
        r = chk((("line one", "transcript 0a1b2c3d line 2"),))
        check(r["rc"] == 1 and "not verbatim" in r["err"], "a wrong transcript line is refused", r)
        r = chk((("line one", "transcript 0a1b2c3d line 9"),))
        check(r["rc"] == 1, "a transcript line past the end is refused", r)
        r = chk(((QUOTE1, str(f.repo / "docs" / "src.md") + ":2"),))
        check(r["rc"] == 1 and "absolute" in r["err"], "an absolute path as a source is refused", r)
        # corrected quotes: spelling and grammar slips are accepted and listed; a change of meaning is refused
        (f.repo / "docs" / "slips.md").write_text(
            "is can be sorted here\n"
            "since Its the colection of it\n"
            "do this if not proparly resolved now\n"
            "you should be painted a small fence today\n"
            "do it quikly and a HTTP managed way\n"
            "the owner rejected the plan\n"
            "it is working fine\n"
            "it is not working fine\n"
            "send 5 images now\n")

        def slip(q, n):
            return chk(((q, "docs/slips.md:{}".format(n)),))
        for q, n, shown, name in (
                ("it can be sorted", 1, "is -> it", "a slip in a function word"),
                (", since it's the collection", 2, "colection -> collection", "an apostrophe and a spelling slip"),
                ("if it is not properly resolved", 3, "proparly -> properly", "inserted function words and a spelling slip"),
                ("you should be painting a small fence", 4, "painted -> painting", "an inflection"),
                ("quickly", 5, "quikly -> quickly", "a one-word spelling fix"),
                ("an HTTP-managed", 5, "a -> an", "an article and a hyphen")):
            r = slip(q, n)
            check(r["rc"] == 0 and "corrections" in r["out"] and shown in r["out"], "corrected quote passes and lists its correction: " + name, r)
        for q, n, name in (
                ("the owner refused the plan", 6, "a content word replaced"),
                ("it is not working fine", 7, "a negation added"),
                ("it is working fine", 8, "a negation dropped"),
                ("send 3 images now", 9, "a number changed"),
                ("the owner liked cheese", 6, "words absent from the source")):
            r = slip(q, n)
            check(r["rc"] == 1 and "not verbatim" in r["err"], "refused: " + name, r)
        g = f.goal("c2")
        t = Path(g).read_text().replace("## Working notes", "## Notes")
        Path(g).write_text(t)
        r = f.run(None, args=("check", g), stdin="", via_claude=False)
        check(r["rc"] == 1 and "last section" in r["err"], "a goal file whose last section is not Working notes is refused", r)
        g = f.goal("c2w")
        base = Path(g).read_text().replace("## Working notes", "## Ours")
        Path(g).write_text(base.replace("## Ours", "## Working notes"))
        r = f.run(None, args=("check", g), stdin="", via_claude=False)
        check(r["rc"] == 0, "a goal file whose last section is `## Working notes` passes the check", r)
        Path(g).write_text(base)
        r = f.run(None, args=("check", g), stdin="", via_claude=False)
        check(r["rc"] == 1 and "## Working notes" in r["err"] and "last section" in r["err"],
              "a goal file whose last section is `## Ours` is refused, naming `## Working notes`", r)
        g = f.goal("c3")
        fp3 = Path(g).parent / "FOCUS.md"
        fp3.write_text(fp3.read_text().replace("not yet approved.", "not yet approved. " + "y" * 12000))
        r = f.run(None, args=("check", g), stdin="", via_claude=False)
        check(r["rc"] == 1 and "10,000" in r["err"], "a focus whose reprint is over the platform's additionalContext limit is refused", r)
        r = f.run(None, args=("bind", g), stdin="", via_claude=False)
        check(r["rc"] == 1 and r["out"] == "", "and its bind is refused", r)

    # ---------------------------------------------------------------- paragraph form and the full-list section
    def pgoal(f, name, words_body, full=None):
        d = f.repo / name
        d.mkdir(parents=True, exist_ok=True)
        body = "# Goal: {}\n\n## The owner's words\n\n{}\n\n".format(name, words_body)
        if full is not None:
            body += "## The owner's words, in full\n\n{}\n\n".format(full)
        body += "## Checks\n\nthe auditor card: briefs/AUDITOR.md\n\n## Working notes\n\nour notes\n"
        (d / "GOAL.md").write_text(body)
        (d / "FOCUS.md").write_text("# Focus: {}\n\nStatus: drafted by the supervisor, not yet approved.\n\n## Foundation\n\n- {}\n- {}\n".format(name, B1, B2))
        return str(d / "GOAL.md")
    F1 = '"{}" (docs/src.md:2, 2026-11-12)'.format(QUOTE1)
    F2 = '"{}" (docs/src.md:2, 2026-11-13)'.format(QUOTE2)
    BUL = '- "{}" (docs/src.md:2, 2026-11-12)'.format(QUOTE1)
    with fx() as d:
        f = Fx(d)

        def pchk(words_body, full=None):
            return f.run(None, args=("check", pgoal(f, "p", words_body, full)), stdin="", via_claude=False)
        r = pchk(F1 + " " + F2)
        check(r["rc"] == 0 and "ok: 2" in r["out"], "a paragraph of fragments passes", r)
        r = pchk(F1 + "\n" + F2.replace(" (", "\n(", 1))
        check(r["rc"] == 0, "a paragraph wrapped over lines passes", r)
        r = pchk('"Make the picture nearer to the original" (docs/src.md:2, 2026-11-12) ' + F2)
        check(r["rc"] == 1 and "not verbatim" in r["err"] and "docs/src.md:2" in r["err"], "a paraphrased fragment in a paragraph is refused", r)
        r = pchk(F1 + " and then some words of ours " + F2)
        check(r["rc"] == 1 and "and then some words of ours" in r["err"], "stray paragraph text is refused, named", r)
        r = pchk(F1 + " " + F2 + " trailing words")
        check(r["rc"] == 1 and "trailing words" in r["err"], "stray text after the last fragment is refused, named", r)
        r = pchk(F1 + "\n\n" + BUL)
        check(r["rc"] == 1 and "mixed" in r["err"], "a paragraph followed by a bullet is refused as mixed", r)
        r = pchk(BUL + "\n\n" + F2)
        check(r["rc"] == 1 and "mixed" in r["err"], "a bullet followed by paragraph text is refused as mixed", r)
        r = pchk(BUL)
        check(r["rc"] == 0, "bullet form stays valid", r)
        r = pchk(F1, full=BUL + "\n" + BUL.replace(QUOTE1, QUOTE2))
        check(r["rc"] == 0 and "ok: 3" in r["out"], "the full-list section is checked and counted", r)
        r = pchk(F1, full='- "Make the picture nearer to the original" (docs/src.md:2, 2026-11-12)')
        check(r["rc"] == 1 and "not verbatim" in r["err"], "a paraphrase in the full-list section is refused", r)
        r = pchk(F1, full=F2)
        check(r["rc"] == 1 and "malformed" in r["err"], "the full-list section takes bullet form only", r)
        g = pgoal(f, "q", F1)
        t = Path(g).read_text()
        t = t.replace("## The owner's words\n", "## The owner's words, in full\n\n" + BUL + "\n\n## The owner's words\n", 1)
        Path(g).write_text(t)
        r = f.run(None, args=("check", g), stdin="", via_claude=False)
        check(r["rc"] == 1 and "order" in r["err"], "the full-list section before the words is refused", r)
    with fx() as d:
        f = Fx(d)
        FULLQ = "a full-list line the reprint must not carry"
        with open(f.repo / "docs" / "src.md", "a") as fh:
            fh.write("{}\n".format(FULLQ))
        g = pgoal(f, "r", F1 + " " + F2, full='- "{}" (docs/src.md:4, 2026-11-12)'.format(FULLQ))
        r = f.call("pr", "focus.py bind {}".format(g), tokens=20000)
        ctx = ctx_of(r)
        check(QUOTE1 in ctx and QUOTE2 in ctx and FULLQ not in ctx and "in full" not in ctx and "auditor card" not in ctx,
              "the reprint carries the paragraph, not the full-list section nor Checks", ctx[:300])
        check(r["rc"] == 0 and FULLQ not in ctx, "bind accepts the goal", r["out"][:100])
        f.human("pr2", "go")
        r = f.call("pr2", "focus.py bind {}".format(g), tokens=20000)
        f.inject("pr2", ctx_of(r))
        f.asst("pr2", tokens=21000, text="goal: " + B1)
        r = f.run(f.ev("Stop", "pr2", stop_hook_active=False, last_assistant_message="goal: " + B1))
        out = json.loads(r["out"]) if r["out"] else {}
        check(r["out"] == "", "a reply missing a fragment of a paragraph focus is not sent back", r["out"][:200])

    # ---------------------------------------------------------------- queued owner messages (typed during a running turn)
    with fx() as d:
        f = Fx(d)
        tdir = f.home / ".claude" / "projects" / "p"
        tdir.mkdir(parents=True)
        sid = "5a4b3c2d-aaaa-bbbb-cccc-ddddeeeeffff"
        T = tdir / (sid + ".jsonl")

        def queued(prompt, mode, origin, human=None):
            a = {"type": "queued_command", "prompt": prompt, "source_uuid": "u", "delivery_id": "d", "commandMode": mode, "origin": origin, "timestamp": "2026-11-12T12:02:03.000Z"}
            if human is not None:
                a["humanTurn"] = human
            return {"type": "attachment", "attachment": a, "timestamp": "2026-11-12T12:02:03.000Z"}
        L = [
            {"type": "user", "origin": {"kind": "human"}, "message": {"role": "user", "content": "typed first"}},
            queued([{"type": "text", "text": "mid turn ruling <pasted_content>MIDPASTE</pasted_content> end"}], "prompt", {"kind": "human"}, True),
            queued("TASKNOTE finished", "task-notification", {"kind": "task-notification", "producer": "session-task"}),
            queued([{"type": "text", "text": "[Subagent hand-back] PEERQUEUED"}], "prompt", {"kind": "peer", "name": "w", "body": "hand-back"}),
            queued([{"type": "text", "text": "<task-notification>TAGGED</task-notification>"}], "prompt", {"kind": "human"}, True),
            queued([{"type": "text", "text": "<pasted_content>ONLYQPASTE</pasted_content>"}], "prompt", {"kind": "human"}, True),
            {"type": "attachment", "attachment": {"type": "hook_success", "content": "HOOKATT"}},
        ]
        T.write_text("".join(json.dumps(o) + "\n" for o in L))
        r = f.run(None, args=("owner", "5a4b3c2d"), stdin="", via_claude=False)
        out = r["out"]
        check("--- line 2 " in out and "mid turn ruling" in out and " end" in out, "a queued owner message is listed under its line number", out)
        bad = [w for w in ("MIDPASTE", "TASKNOTE", "PEERQUEUED", "TAGGED", "ONLYQPASTE", "HOOKATT") if w in out]
        check(not bad, "queued task notifications, hand-backs, tagged text, pasted blocks and hook attachments stay excluded", bad)
        g = f.goal("q", quotes=(("mid turn ruling", "transcript 5a4b3c2d line 2"),))
        r = f.run(None, args=("check", g), stdin="", via_claude=False)
        check(r["rc"] == 0 and "ok: 1" in r["out"], "check accepts a quote cited at a queued owner message", r)
        g = f.goal("q2", quotes=(("TASKNOTE finished", "transcript 5a4b3c2d line 3"),))
        r = f.run(None, args=("check", g), stdin="", via_claude=False)
        check(r["rc"] == 1 and "not verbatim" in r["err"], "check refuses a quote cited at a queued task notification", r)
        g = f.goal("q3", quotes=(("PEERQUEUED", "transcript 5a4b3c2d line 4"),))
        r = f.run(None, args=("check", g), stdin="", via_claude=False)
        check(r["rc"] == 1 and "not verbatim" in r["err"], "check refuses a quote cited at a queued hand-back", r)

    # ---------------------------------------------------------------- extraction
    with fx() as d:
        f = Fx(d)
        tdir = f.home / ".claude" / "projects" / "p"
        tdir.mkdir(parents=True)
        sid = "9f8e7d6c-aaaa-bbbb-cccc-ddddeeeeffff"
        T = tdir / (sid + ".jsonl")
        L = [
            {"type": "user", "origin": {"kind": "human"}, "turnOrigin": "human", "message": {"role": "user", "content": "typed one"}},
            {"type": "user", "origin": {"kind": "human"}, "message": {"role": "user", "content": [{"type": "text", "text": "typed two <pasted_content>KICKOFF SECRET</pasted_content> tail"}]}},
            {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "x", "content": "TOOLOUT"}]}},
            {"type": "user", "isMeta": True, "message": {"role": "user", "content": "<system-reminder>HOOKTEXT</system-reminder>"}},
            {"type": "user", "isCompactSummary": True, "message": {"role": "user", "content": "SUMMARY of the session"}},
            {"type": "user", "origin": {"kind": "peer", "body": "hand-back"}, "message": {"role": "user", "content": "PEERTEXT"}},
            {"type": "user", "turnOrigin": "scheduled", "message": {"role": "user", "content": "SCHEDULED"}},
            {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "ASSISTANT"}]}},
            {"type": "user", "message": {"role": "user", "content": "typed three (older line, no origin field)"}},
            {"type": "user", "origin": {"kind": "human"}, "message": {"role": "user", "content": "<pasted_content>ONLY A PASTE</pasted_content>"}},
        ]
        T.write_text("".join(json.dumps(o) + "\n" for o in L))
        r = f.run(None, args=("owner", "9f8e7d6c"), stdin="", via_claude=False)
        out = r["out"]
        check("typed one" in out and "typed two" in out and "tail" in out and "typed three" in out, "extraction keeps what the owner typed", out)
        bad = [w for w in ("KICKOFF SECRET", "TOOLOUT", "HOOKTEXT", "SUMMARY", "PEERTEXT", "SCHEDULED", "ASSISTANT", "ONLY A PASTE") if w in out]
        check(not bad, "no pasted block, tool result, hook text, compact summary, peer or scheduled text, assistant text", bad)
        check("--- line 1 " in out and "--- line 2 " in out and "--- line 9 " in out, "transcript line numbers are kept", out[:200])
        r = f.run(None, args=("owner", "nonesuch"), stdin="", via_claude=False)
        check(r["rc"] == 1 and "no transcript" in r["err"], "an unknown session is refused", r)

    # ---------------------------------------------------------------- the reprint body (REVIEW.md findings 2 and 3)
    with fx() as d:
        f = Fx(d)
        g = f.goal("rechecks", ours="### Cross-checks we owe\n\nkeep this line")
        body = ctx_of(f.bind("rb", g, tokens=10000))
        check(QUOTE1 in body and "keep this line" not in body and "Cross-checks" not in body and "auditor card" not in body,
              "a goal titled with `checks` binds and reprints only its focus, never its Working notes", body[-300:])
        g = f.goal("fence", ours="plan:\n```\n# run the checks first\nmake x\n```\nlast line of ours")
        r = f.run(None, args=("check", g), stdin="", via_claude=False)
        check(r["rc"] == 0, "a `# comment` inside a code fence in Working notes is not a heading: check passes", r)
        body = ctx_of(f.bind("rf", g, tokens=10000))
        check("# run the checks first" not in body and "last line of ours" not in body and QUOTE1 in body, "a fenced block in the goal's notes is not in the focus reprint", body[-300:])

    # ---------------------------------------------------------------- CLI and faults
    with fx() as d:
        f = Fx(d)
        g1 = f.goal("one")
        r = f.run(None, args=("bind", g1), stdin="", via_claude=False)
        check(r["rc"] == 0 and r["out"].strip() == "focus: bind 1\nbound: " + g1 + "\nfocus: " + fof(g1), "bind prints `focus: bind <N>`, the absolute path it bound, then its FOCUS.md", r)
        (f.repo / "NOTGOAL.md").write_text("x")
        r = f.run(None, args=("bind", str(f.repo / "NOTGOAL.md")), stdin="", via_claude=False)
        check(r["rc"] == 1 and "GOAL.md" in r["err"], "bind refuses a path that is not a GOAL.md", r)
        r = f.run(None, args=("bind", str(f.repo / "none" / "GOAL.md")), stdin="", via_claude=False)
        check(r["rc"] == 1, "bind refuses a GOAL.md that does not exist", r)
        before, logbefore = sorted(p.name for p in f.root.rglob("*")), f.log()
        r = f.run(None, args=("--bogus",), stdin="", via_claude=False)
        check(r["rc"] == 64 and "usage" in r["err"] and sorted(p.name for p in f.root.rglob("*")) == before and f.log() == logbefore,
              "an unknown argument prints help and exits 64 with no side effect", r)
        r = f.run(None, args=("bind",), stdin="", via_claude=False)
        check(r["rc"] == 64, "bind with no path is a bad invocation", r)
        r = f.run(None, args=("--help",), stdin="", via_claude=False)
        check(r["rc"] == 0 and "usage" in r["out"], "--help prints the help and exits 0", r)
        r = f.run(None, stdin="{ not json")
        check(r["rc"] == 0 and any("level=ERROR" in l and "fault" in l for l in f.log()), "malformed hook input: the session continues and the fault is logged", (r, f.log()))
        r = f.run(f.ev("Notification", "zz"))
        check(r["rc"] == 0 and any("unhandled-event" in l for l in f.log()), "an unhandled event is logged, not silently dropped")

    # REVIEW.md finding 7: the 10,000-character limit bounds the whole injection, not one goal
    with fx() as d:
        f = Fx(d)
        big = "a line of our own reading, long enough to count. " * 110
        ga, gb = f.goal("a"), f.goal("b")
        for gg in (ga, gb):
            fq = Path(fof(gg))
            fq.write_text(fq.read_text().replace("not yet approved.", "not yet approved. " + big))
        ra = f.run(None, args=("check", ga), stdin="", via_claude=False)
        r = f.run(None, args=("bind", ga, gb), stdin="", via_claude=False)
        check(ra["rc"] == 0 and r["rc"] == 1 and "10,000" in r["err"] and "bound: " not in r["out"],
              "two goals that each pass check but reprint over 10,000 together: bind refuses", (ra["rc"], r))
        f.bind("lim", ga, tokens=10000)
        with open(fof(ga), "a") as fh:
            fh.write(big * 2)
        f.asst("lim", tokens=100000)
        f.post("lim")
        check(any("reprint-over-limit" in l and "level=ERROR" in l for l in f.log()), "a reprint that has grown over the limit is logged ERROR at emit", f.log()[-2:])

    # REVIEW.md finding 8: every decision logs its route
    with fx() as d:
        f = Fx(d)
        g = f.goal("one")
        f.human("lg", "q")
        f.bind("lg", g)                                   # an assistant line without usage: the context is unknown
        f.post("lg")
        check(any("no-context-tokens" in l for l in f.log()), "a bound tool call with no context size in the transcript is logged", f.log()[-2:])
        f.run(f.ev("Stop", "lg", stop_hook_active=False, last_assistant_message="x"))
        f.run(f.ev("Stop", "lg", stop_hook_active=False, last_assistant_message="x"))
        check(not any("event=stop" in l for l in f.log()), "a bound session's Stop decides nothing, so it logs no decision", [l[40:160] for l in f.log() if "event=stop" in l])
        f.asst("lg", tokens=10000)
        f.post("lg")
        os.remove(fof(g))
        f.asst("lg", tokens=100000)
        f.post("lg")
        check(any("event=reprint" in l and "focus-missing" in l and "level=ERROR" in l for l in f.log()), "a reprint of a focus deleted after the bind is logged ERROR where it happens", f.log()[-2:])
        g2 = f.goal("two")
        r = f.post("lg", bash="focus.py bind {} {}".format(g2, f.repo / "gone" / "GOAL.md"),
                   tool_response={"stdout": "focus: bind 2\nbound: {}\nbound: {}\n".format(g2, f.repo / "gone" / "GOAL.md")})
        check(cg(f, "lg") == [g2] and any("reported-goal-file-missing" in l for l in f.log()), "a reported goal that no longer exists is dropped and logged", (f.cache("lg"), f.log()[-1:]))

    # REVIEW.md finding 9: P14, an argument the CLI does not take is refused before anything runs
    with fx() as d:
        f = Fx(d)
        for args in (("show", "a", "b"), ("owner", "--x"), ("check", "-q"), ("bind", "-x"), ("show", "--all")):
            r = f.run(None, args=args, stdin="", via_claude=False)
            check(r["rc"] == 64 and "usage" in r["err"], "`{}` is refused with help and exit 64".format(" ".join(args)), r)

    # ---------------------------------------------------------------- FOCUS.md beside a GOAL.md
    FB1 = "Trace one failing case and one working case to the line where they part"
    FB2 = "Do less at once: one case, one divergence"

    def fgoal(f, name, bullets=None, status="Status: drafted by the supervisor, not yet approved.", head=None, extra=""):
        """a thread dir with a goal and a FOCUS.md; sources cite the synthetic transcript ab12cd34 (lines 1 and 3 are the owner's)"""
        g = f.goal(name)
        tdir = f.home / ".claude" / "projects" / "p"
        tdir.mkdir(parents=True, exist_ok=True)
        if not (tdir / "ab12cd34.jsonl").exists():
            hum = {"type": "user", "origin": {"kind": "human"}, "turnOrigin": "human", "timestamp": "2026-11-12T12:00:00.000Z",
                   "message": {"role": "user", "content": FB1 + ". A second sentence."}}
            asst = {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "an answer"}]}}
            hum3 = dict(hum, timestamp="2026-11-13T12:00:00.000Z", message={"role": "user", "content": FB2 + ". Another sentence."})
            (tdir / "ab12cd34.jsonl").write_text("\n".join(json.dumps(o) for o in (hum, asst, hum3)) + "\n")
        if bullets is None:
            secs = '## Foundation\n\n- "{}" (transcript ab12cd34 line 3, 2026-11-13)\n\n## Support\n\n- "{}" (transcript ab12cd34 line 1, 2026-11-12)\n'.format(FB2, FB1)
        else:
            secs = "## Foundation\n\n" + "\n".join("- " + b for b in bullets) + "\n"
        body = (head or "# Focus: {}".format(name)) + "\n\n" + status + "\n\n" + secs + extra
        (Path(g).parent / "FOCUS.md").write_text(body)
        return g, str(Path(g).parent / "FOCUS.md")

    def logs(f, needle):
        return [l for l in f.log() if needle in l]
    with fx() as d:
        f = Fx(d)
        g, fp = fgoal(f, "fa")
        r = f.bind("fs1", g, tokens=10000)
        ctx = ctx_of(r)
        check(paths_in(ctx) == [fp] and FB1 in ctx and FB2 in ctx and QUOTE1 not in ctx and "our notes" not in ctx,
              "bind with a FOCUS.md beside the goal reprints the focus in place of the goal", ctx[:300])
        check("focus" in ctx.split("FOCUS-BEGIN")[0].lower() and "the goal is reprinted" not in ctx and "FOCUS-END" in ctx.rstrip().splitlines()[-1],
              "the instruction text says focus, and the injection ends with the focus block itself (no link line to print)", ctx[:200])
        out = f.cli("focus.py bind {}".format(g))
        check("focus: {}".format(fp) in out.splitlines() and out.splitlines()[:2] == ["focus: bind 1", "bound: {}".format(g)], "bind prints a `focus: <path>` line after the bound lines", out)
        check(any("event=bind" in l and "source=" in l and "FOCUS.md" in l for l in f.log()), "the bind's log line names source=FOCUS.md", f.log()[-3:])
        # after the session's own compaction
        f.run(f.ev("SessionStart", "fs1", source="compact"))
        f.append("fs1", {"type": "system", "subtype": "compact_boundary"})
        rc = f.post("fs1")
        check(paths_in(ctx_of(rc)) == [fp] and FB1 in ctx_of(rc) and "compaction" in ctx_of(rc), "the focus is reprinted after the session's own compaction", rc["out"][:200])
        check(any("reprint-after-compaction" in l and "source=" in l and "FOCUS.md" in l for l in f.log()), "the compaction reprint's log line names its source", f.log()[-3:])
        # the 80k cadence
        f.asst("fs1", tokens=100000)
        f.post("fs1")                                   # the compaction left c_last unknown: this call seeds it
        f.asst("fs1", tokens=180000)
        rcad = f.post("fs1")
        check(paths_in(ctx_of(rcad)) == [fp] and FB2 in ctx_of(rcad), "the focus is reprinted at +80k", rcad["out"][:200])
        check(any("rule=cadence" in l and "source=" in l and "FOCUS.md" in l for l in f.log()), "the cadence reprint's log line names its source", f.log()[-3:])
    with fx() as d:
        f = Fx(d)
        g, fp = fgoal(f, "fb")
        f.bind("fe", g, tokens=10000)
        f.asst("fe", tokens=11000)
        check(ctx_of(f.post("fe")) == "", "an unedited focus is not reprinted at the next call")
        Path(fp).write_text(Path(fp).read_text().replace(FB2, "Do far less at once"))
        f.asst("fe", tokens=12000)
        r = f.post("fe")
        check(paths_in(ctx_of(r)) == [fp] and "Do far less at once" in ctx_of(r), "an edited focus is reprinted at the next tool call", r["out"][:200])
        f.asst("fe", tokens=13000)
        check(ctx_of(f.post("fe")) == "", "and not again until it is edited again")
    # check
    with fx() as d:
        f = Fx(d)
        g, fp = fgoal(f, "fd")

        def chk(path):
            return f.run(None, args=("check", path), stdin="", via_claude=False)
        r = chk(fp)
        check(r["rc"] == 0 and "ok" in r["out"], "check FOCUS.md accepts a well-formed focus", r)
        r = chk(g)
        check(r["rc"] == 0, "check GOAL.md with a good sibling FOCUS.md passes", r)
        def nb(q, src):
            return '"{}" ({}, 2026-11-12)'.format(q, src)
        cases = [
            ("a bullet with no source", ['"{}" (2026-11-12)'.format(FB1)], "malformed", {}),
            ("a source that is an assistant line", [nb(FB1, "transcript ab12cd34 line 2")], "owner message", {}),
            ("a line past the end of the transcript", [nb(FB1, "transcript ab12cd34 line 9")], "owner message", {}),
            ("an unknown transcript", [nb(FB1, "transcript ffffffff line 1")], "transcript", {}),
            ("no Status paragraph", None, "Status", {"status": "Notes: none."}),
            ("a wrong first heading", None, "# Focus:", {"head": "# Goal: fd"}),
            ("a focus over 9,800 characters", [nb(FB1 + " " + "w" * 10000, "transcript ab12cd34 line 1")], "9,800", {}),
        ]
        for label, bl, want, kw in cases:
            g2, fp2 = fgoal(f, "fx", bullets=bl, **kw)
            r = chk(fp2)
            check(r["rc"] == 1 and want in r["err"], "check refuses {}".format(label), r)
        g2, fp2 = fgoal(f, "fx", bullets=['"{}" (2026-11-12)'.format(FB1)])
        r = chk(g2)
        check(r["rc"] == 1 and "malformed" in r["err"], "check GOAL.md refuses when its sibling FOCUS.md is bad", r)
        r = f.run(None, args=("bind", g2), stdin="", via_claude=False)
        check(r["rc"] == 1 and r["out"] == "" and "malformed" in r["err"], "bind refuses a FOCUS.md that fails check, printing no binding", r)

    # ---------------------------------------------------------------- A: the focus hook carries only the focus (owner, option A)
    NSID = "cd01ef23"
    NA, NB, NC = "Keep each change small and trace one case to its line", "Trace one failing case beside one working case", "go on"
    NSTATUS = "Status: drafted by the supervisor, not yet approved."

    def ntrans(f):
        """the session cd01ef23's own transcript, cited by the focus too (owner lines 1, 3, 5; local zone UTC-6)"""
        f.human(NSID, NA + ". A second sentence follows.", "2026-03-05T03:00:00.000Z")
        f.asst(NSID, tokens=5000, text="an answer")
        f.human(NSID, NB + ". A third sentence here.", "2026-03-07T15:00:00.000Z")
        f.asst(NSID, tokens=6000, text="another answer")
        f.human(NSID, NC, "2026-03-09T15:00:00.000Z")
        tdir = f.home / ".claude" / "projects" / "p"
        tdir.mkdir(parents=True, exist_ok=True)
        if not (tdir / (NSID + ".jsonl")).exists():
            os.symlink(f.tpath(NSID), tdir / (NSID + ".jsonl"))

    def nbul(q, n, d, s=NSID):
        return '- "{}" (transcript {} line {}, {})'.format(q, s, n, d)

    def nfocus(f, name, body=None, status=NSTATUS, secs=None):
        """a thread dir with a goal and a FOCUS.md of verified quotes; returns (goal, focus)"""
        g = f.goal(name)
        fp = Path(g).parent / "FOCUS.md"
        if secs is None:
            secs = [("Foundation", [nbul(NB, 3, "2026-03-07")]), ("Support", [nbul(NA, 1, "2026-03-04")])]
        text = "# Focus: {}\n\n{}\n\n".format(name, status) + "".join("## {}\n\n{}\n\n".format(h, "\n".join(b)) for h, b in secs)
        fp.write_text(body if body is not None else text)
        return g, str(fp)

    def nchk(f, path):
        return f.run(None, args=("check", path), stdin="", via_claude=False)

    # 1. the reprint source is only a FOCUS.md; bind refuses otherwise
    with fx() as d:
        f = Fx(d)
        ntrans(f)
        g = f.goal("nofocus", focus=False)
        r = f.run(None, args=("bind", g), stdin="", via_claude=False)
        check(r["rc"] == 1 and r["out"] == "" and "FOCUS.md" in r["err"] and "focus.py quote" in r["err"],
              "A: bind on a goal with no FOCUS.md refuses, binds nothing, and says how to write one", r)
        check(any("level=ERROR" in l and "cli-bind" in l and "no-focus" in l for l in f.log()), "A: that refusal is an ERROR log line naming the rule", f.log()[-2:])
        old = Path(g).parent / "FOCUS.md"
        old.write_text("# FOCUS: old thread\n\nReading this file arms the reminder.\n\n**Goal** (owner verbatim)\n- \"some words\"\n")
        r = f.run(None, args=("bind", g), stdin="", via_claude=False)
        check(r["rc"] == 1 and r["out"] == "" and "old format" in r["err"], "A: an old-format FOCUS.md is named as that format in the refusal", r)
    with fx() as d:
        f = Fx(d)
        ntrans(f)
        g, fp = nfocus(f, "ok")
        r = f.run(None, args=("bind", g), stdin="", via_claude=False)
        check(r["rc"] == 0 and "focus: {}".format(fp) in r["out"], "A: bind of a goal with a valid FOCUS.md succeeds", r)
        rr = f.bind(NSID, g, tokens=10000)
        ctx = ctx_of(rr)
        check(paths_in(ctx) == [fp] and NB in ctx and "our notes" not in ctx and QUOTE1 not in ctx, "A: the reprint carries the focus and never the goal", ctx[:300])
        check(any("event=bind" in l and 'source="FOCUS.md"' in l for l in f.log()) and not any("GOAL.md (no FOCUS.md" in l for l in f.log()), "A: the log's source is always FOCUS.md", f.log()[-3:])
        # the FOCUS.md goes away after the bind: nothing from the goal is reprinted in its place
        os.remove(fp)
        f.asst(NSID, tokens=100000)
        f.post(NSID)
        f.asst(NSID, tokens=200000)
        rr = f.post(NSID)
        check("our notes" not in ctx_of(rr) and QUOTE1 not in ctx_of(rr) and any("level=ERROR" in l and "focus-missing" in l for l in f.log()),
              "A: a FOCUS.md that vanished after the bind reprints nothing of the goal and logs an ERROR", (rr["out"][:200], f.log()[-2:]))
    # 2. the focus is the owner's words
    with fx() as d:
        f = Fx(d)
        ntrans(f)
        g, fp = nfocus(f, "w")
        r = nchk(f, fp)
        check(r["rc"] == 0 and "ok: 2 quotes" in r["out"] and "0 corrections" in r["out"], "A: check accepts a focus of verified quotes", r)
        g2, fp2 = nfocus(f, "w2", secs=[("Foundation", [nbul("Trace one failing case beside one unrelated invented case", 3, "2026-03-07")])])
        r = nchk(f, fp2)
        check(r["rc"] == 1 and "not verbatim" in r["err"] and "line 3" in r["err"], "A: a bullet whose words are not in its source is refused, naming it", r)
        g3, fp3 = nfocus(f, "w3", secs=[("Foundation", [nbul("Trace one failing case beside the one working case", 3, "2026-03-07")])])
        r = nchk(f, fp3)
        check(r["rc"] == 0 and "1 corrections" in r["out"] and "the" in r["out"], "A: a correction the goal rule accepts is accepted here and listed in the ok line", r)
        g4, fp4 = nfocus(f, "w4", secs=[("Foundation", [nbul("Trace one failing case ... A third sentence here", 3, "2026-03-07")])])
        check(nchk(f, fp4)["rc"] == 0, "A: `...` skips text between two fragments of a quote")
        g5, fp5 = nfocus(f, "w5", body=Path(fp).read_text().replace("## Support", "My own summary of the plan goes here.\n\n## Support"))
        r = nchk(f, fp5)
        check(r["rc"] == 1 and "outside a bullet" in r["err"], "A: prose besides the heading, the status and bullets is refused", r)
    # 2b. dates
    with fx() as d:
        f = Fx(d)
        ntrans(f)
        g, fp = nfocus(f, "dt", secs=[("Foundation", [nbul(NB, 3, "2026-03-07")]), ("Support", [nbul(NA, 1, "2026-03-05")])])
        r = nchk(f, fp)
        check(r["rc"] == 1 and "2026-03-05" in r["err"] and "2026-03-04" in r["err"], "A: a date that is the UTC day, not the local day, is refused naming both dates", r)
        g, fp = nfocus(f, "dt2", secs=[("Foundation", [nbul(NB, 3, "2026-03-07")]), ("Support", ['- "{}" (transcript {} line 1)'.format(NA, NSID)])])
        r = nchk(f, fp)
        check(r["rc"] == 1 and "date" in r["err"], "A: a FOCUS.md bullet with no date is refused", r)
        g, fp = nfocus(f, "dt3", secs=[("Foundation", ['- "{}" (docs/src.md:2, 2020-01-01)'.format(QUOTE1)])])
        check(nchk(f, fp)["rc"] == 0, "A: a path source is not date-checked (its date is the owner's statement)")
        gg = f.goal("gd", quotes=((NB, "transcript {} line 3".format(NSID)),), focus=False)
        txt = Path(gg).read_text()
        Path(gg).write_text(txt.replace("2026-11-12", "2026-03-08"))
        r = nchk(f, gg)
        check(r["rc"] == 1 and "2026-03-08" in r["err"] and "2026-03-07" in r["err"], "A: GOAL.md's check verifies a transcript quote's date against the local day", r)
        Path(gg).write_text(txt.replace("2026-11-12", "2026-03-07"))
        check(nchk(f, gg)["rc"] == 0, "A: and accepts the right local date")
    with fx() as d:
        f = Fx(d)
        ntrans(f)
        g, fp = nfocus(f, "pre")
        Path(fp).write_text(Path(fp).read_text().replace("## Foundation", "- {}\n\n## Foundation".format(nbul(NB, 3, "2026-03-07")[2:]), 1))
        r = nchk(f, fp)
        check(r["rc"] == 1 and "Status" in r["err"], "A: a bullet before the first section is refused (text besides the Status paragraph)", r)
    # 3. newest is the foundation
    with fx() as d:
        f = Fx(d)
        ntrans(f)
        sw = [("Support", [nbul(NA, 1, "2026-03-04")]), ("Foundation", [nbul(NB, 3, "2026-03-07")])]
        g, fp = nfocus(f, "o1", secs=sw)
        r = nchk(f, fp)
        check(r["rc"] == 1 and "Foundation" in r["err"] and "order" in r["err"], "A: Support before Foundation is refused", r)
        g, fp = nfocus(f, "o2", secs=[("Foundation", [nbul(NA, 1, "2026-03-04"), nbul(NB, 3, "2026-03-07")])])
        r = nchk(f, fp)
        check(r["rc"] == 1 and "newest first" in r["err"], "A: a section that is not newest first is refused", r)
        g, fp = nfocus(f, "o3", secs=[("Foundation", [nbul(NA, 1, "2026-03-04")]), ("Support", [nbul(NB, 3, "2026-03-07")])])
        r = nchk(f, fp)
        check(r["rc"] == 1 and "Foundation" in r["err"] and "older" in r["err"], "A: a Foundation older than the Support is refused", r)
        g, fp = nfocus(f, "o4", secs=[("Foundation", [nbul(NB, 3, "2026-03-07"), nbul(NB, 3, "2026-03-07")])])
        check(nchk(f, fp)["rc"] == 0, "A: equal timestamps pass")
        g, fp = nfocus(f, "o5", secs=[("Now", [nbul(NB, 3, "2026-03-07")])])
        r = nchk(f, fp)
        check(r["rc"] == 1 and "Foundation" in r["err"], "A: a section other than Foundation and Support is refused", r)
        g, fp = nfocus(f, "m1", secs=[("Method", [nbul(NA, 1, "2026-03-04")]), ("Foundation", [nbul(NB, 3, "2026-03-07")]),
                                      ("Support", [nbul(NA, 1, "2026-03-04")])])
        r = nchk(f, fp)
        check(r["rc"] == 0, "A: a Method older than Foundation and Support, placed first, passes", r)
        g, fp = nfocus(f, "m2", secs=[("Foundation", [nbul(NB, 3, "2026-03-07")]), ("Method", [nbul(NA, 1, "2026-03-04")])])
        r = nchk(f, fp)
        check(r["rc"] == 1 and "Method" in r["err"] and "order" in r["err"], "A: a Method after Foundation is refused", r)
        g, fp = nfocus(f, "m3", secs=[("Method", [nbul(NA, 1, "2026-03-04"), nbul(NB, 3, "2026-03-07")]), ("Foundation", [nbul(NB, 3, "2026-03-07")])])
        r = nchk(f, fp)
        check(r["rc"] == 1 and "newest first" in r["err"] and "Method" in r["err"], "A: Method bullets not newest first are refused", r)
        g, fp = nfocus(f, "s1", secs=[("Method", [nbul(NA, 1, "2026-03-04")]), ("Status", [nbul(NA, 1, "2026-03-04")]), ("Foundation", [nbul(NB, 3, "2026-03-07")]),
                                      ("Support", [nbul(NA, 1, "2026-03-04")])])
        r = nchk(f, fp)
        check(r["rc"] == 0, "A: a FOCUS.md with Method, Status, Foundation and Support passes check", r)
        g, fp = nfocus(f, "s2", secs=[("Status", [nbul(NA, 1, "2026-03-04")]), ("Foundation", [nbul(NB, 3, "2026-03-07")])])
        check(nchk(f, fp)["rc"] == 0, "A: a Status older than Foundation passes (pinned: exempt from the newest-first rule against Foundation and Support)")
        g, fp = nfocus(f, "s3", secs=[("Foundation", [nbul(NB, 3, "2026-03-07")]), ("Status", [nbul(NA, 1, "2026-03-04")])])
        r = nchk(f, fp)
        check(r["rc"] == 1 and "Status" in r["err"] and "order" in r["err"], "A: a Status placed after Foundation is refused", r)
        g, fp = nfocus(f, "s4", secs=[("Status", [nbul(NA, 1, "2026-03-04"), nbul(NB, 3, "2026-03-07")]), ("Foundation", [nbul(NB, 3, "2026-03-07")])])
        r = nchk(f, fp)
        check(r["rc"] == 1 and "newest first" in r["err"] and "Status" in r["err"], "A: Status bullets not newest first are refused", r)
    # 4. keeping the focus current: a status line, never a block
    with fx() as d:
        f = Fx(d)
        ntrans(f)
        g, fp = nfocus(f, "st")
        rr = f.bind(NSID, g, tokens=10000)
        ctx = ctx_of(rr)
        check("FOCUS-STATUS" in ctx and "1 owner message" in ctx and "line 5" in ctx and "line 3" in ctx,
              "A: the reprint carries a status line counting owner messages after the focus's newest cited line (a 5-character one counts)", ctx[-400:])
        f.inject(NSID, ctx)
        r = f.run(f.ev("Stop", NSID, stop_hook_active=False, last_assistant_message="the focus:\n{}\n{}".format(nbul(NB, 3, "2026-03-07"), nbul(NA, 1, "2026-03-04"))))
        check(r["out"] == "", "A: the status line never blocks a Stop", r["out"][:200])
    with fx() as d:
        f = Fx(d)
        f.human(NSID, NA + ". A second sentence follows.", "2026-03-05T03:00:00.000Z")
        f.asst(NSID, tokens=5000, text="an answer")
        f.human(NSID, NB + ". A third sentence here.", "2026-03-07T15:00:00.000Z")
        tdir = f.home / ".claude" / "projects" / "p"
        tdir.mkdir(parents=True)
        os.symlink(f.tpath(NSID), tdir / (NSID + ".jsonl"))
        g, fp = nfocus(f, "st2")
        ctx = ctx_of(f.bind(NSID, g, tokens=10000))
        check("FOCUS-STATUS" in ctx and "no owner message since" in ctx, "A: with no newer owner message the status line says so", ctx[-300:])
    # 2c. focus.py quote
    with fx() as d:
        f = Fx(d)
        ntrans(f)
        f.human(NSID, "The recive step is the the first. It runs once. Then stop for now", "2026-03-10T15:00:00.000Z")
        f.human(NSID, "1 why\n2 why\nYou have it. Do it now.", "2026-03-11T15:00:00.000Z")
        def q(*a):
            return f.run(None, args=("quote", *a), stdin="", via_claude=False)
        r = q(NSID, "6", "--sentences", "1")
        check(r["rc"] == 0 and r["out"].strip() == '- "The receive step is the first." (transcript cd01ef23 line 6, 2026-03-10)', "A: quote prints a corrected bullet with the local date", r)
        r = q(NSID, "6", "--sentences", "1,3", "--ruling", "stop=>halt")
        check(r["rc"] == 0 and 'first. ... Then halt for now"' in r["out"] and "ruling" in r["err"] and "stop=>halt" in r["err"], "A: sentences join with `...`, a ruling is applied and echoed", r)
        r = q(NSID, "6", "--sentences", "1", "--from", "step is")
        check(r["rc"] == 0 and '"step is the first."' in r["out"], "A: --from starts the quote at the named words", r)
        r = q(NSID, "7", "--sentences", "2")
        check(r["rc"] == 0 and '"Do it now."' in r["out"], "A: a list-marker line is not a sentence", r)
        r = q(NSID, "6", "--sentences", "1", "--ruling", "absent=>x")
        check(r["rc"] == 1 and "absent" in r["err"], "A: a ruling whose words are not in the quote is refused", r)
        r = q(NSID, "2")
        check(r["rc"] == 1 and "owner" in r["err"], "A: a line that is not an owner message is refused", r)
        r = q(NSID, "6", "--bogus")
        check(r["rc"] == 64 and r["out"] == "" and "usage" in r["err"], "A: an unknown argument is refused with help and exit 64", r)
        bad = []
        for root, _, names in os.walk(d):
            for n in names:
                fp_ = os.path.join(root, n)
                if os.path.islink(fp_) or n == "driver.py":
                    continue
                try:
                    s = open(fp_, encoding="utf-8", errors="replace").read()
                except OSError:
                    continue
                if "recive" in s and not n.endswith(".jsonl"):
                    bad.append(fp_)
        check(not bad, "A: the owner's raw words are in no file or log the quote command wrote", bad)

    # ---------------------------------------------------------------- R: a ruling recorded per bullet (a supervisor's reading of a slip by meaning)
    RSRC = "There generalized rule is should hold. Both cases don't fail here."
    RQ = "The generalized rule it should hold. Both cases do fail here."
    RR = "; ruling: There=>The; ruling: is should=>it should; ruling: don't=>do"

    def rtrans(f):
        ntrans(f)
        f.human(NSID, RSRC, "2026-03-10T15:00:00.000Z")           # line 6
        f.human(NSID, "A tight reaggregation here.", "2026-03-11T15:00:00.000Z")   # line 7

    with fx() as d:
        f = Fx(d)
        rtrans(f)

        def rf(name, q, rulings):
            return nfocus(f, name, secs=[("Foundation", ['- "{}" (transcript {} line 6, 2026-03-10{})'.format(q, NSID, rulings)])])[1]
        r = nchk(f, rf("r1", RQ, ""))
        check(r["rc"] == 1 and "not verbatim" in r["err"], "R: a locked change (a negation, a function word of another group) is refused without a ruling", r)
        r = nchk(f, rf("r2", RQ, RR))
        check(r["rc"] == 0 and "3 rulings" in r["out"] and "0 corrections" in r["out"] and "don't=>do" in r["out"], "R: and accepted with a ruling naming each pair; the ok line lists rulings apart", r)
        r = nchk(f, rf("r3", RQ.replace("do fail", "did fail"), "; ruling: There=>The; ruling: is should=>it should; ruling: don't=>do"))
        check(r["rc"] == 1, "R: a ruling covers only its own pair (don't=>do does not allow don't=>did)", r)
        r = nchk(f, rf("r4", RQ, RR + "; ruling: fail=>pass"))
        check(r["rc"] == 1 and "stale" in r["err"] and "fail=>pass" in r["err"], "R: a ruling the bullet's match does not use is refused as stale", r)
        r = nchk(f, rf("r5", RQ, "; ruling: is should=>it should; ruling: don't=>do"))
        check(r["rc"] == 1 and "not verbatim" in r["err"], "R: a ruling list missing a needed pair is refused", r)
        # GOAL.md takes the same syntax, in bullet and paragraph form
        gg = f.goal("rg", quotes=((RQ, "transcript {} line 6".format(NSID)),), focus=False)
        txt = Path(gg).read_text().replace("2026-11-12)", "2026-03-10" + RR + ")")
        Path(gg).write_text(txt)
        r = nchk(f, gg)
        check(r["rc"] == 0 and "3 rulings" in r["out"], "R: GOAL.md accepts the same ruling syntax in bullet form", r)
        para = txt.replace("- \"" + RQ, "\"" + RQ).replace("## The owner's words\n\n", "## The owner's words\n\n", 1)
        Path(gg).write_text(para)
        r = nchk(f, gg)
        check(r["rc"] == 0, "R: and in paragraph form", r)
        Path(gg).write_text(txt.replace("; ruling: There=>The", ""))
        check(nchk(f, gg)["rc"] == 1, "R: GOAL.md refuses the same text when a needed ruling is missing")
        # quote writes its rulings into the source group, so its output passes check
        def q(*a):
            return f.run(None, args=("quote", *a), stdin="", via_claude=False)
        r = q(NSID, "6", "--ruling", "There=>The", "--ruling", "is should=>it should", "--ruling", "don't=>do")
        check(r["rc"] == 0 and r["out"].strip() == '- "{}" (transcript cd01ef23 line 6, 2026-03-10{})'.format(RQ, RR), "R: quote --ruling writes the rulings into the source group it prints", r)
        g, fp = nfocus(f, "rq", body=None, secs=[("Foundation", [r["out"].strip()])])
        check(nchk(f, fp)["rc"] == 0, "R: quote's output passes check by construction")
        r = q(NSID, "7", "--ruling", "re aggregation=>reaggregation")
        check(r["rc"] == 0 and r["out"].strip() == '- "A tight reaggregation here." (transcript cd01ef23 line 7, 2026-03-11)' and "not needed" in r["err"],
              "R: a ruling the corrected text does not need is not written into the source group, and is said so", r)
        f.human(NSID, "The recive step runs once.", "2026-03-12T15:00:00.000Z")    # line 8
        r = q(NSID, "8", "--ruling", "receive=>obtain")
        check(r["rc"] == 1 and r["out"] == "" and "check" in r["err"], "R: quote refuses a text its own check would refuse (a ruling on words the owner did not type)", r)
        r = q(NSID, "8")
        check(r["rc"] == 0 and '"The receive step runs once."' in r["out"], "R: and prints the plain correction", r)

    # ---------------------------------------------------------------- speed
    with fx() as d:
        f = Fx(d)
        g1 = f.goal("one")
        f.pad("sp", 3 * 1024 * 1024)
        f.asst("sp", tokens=10000, text="ok")
        f.run(f.ev("SessionStart", "sp", source="startup"))          # unbound cache, empty goals
        times = {"unbound PostToolUse": [], "unbound Stop": []}
        for _ in range(30):
            times["unbound PostToolUse"].append(f.post("sp")["ms"])
            times["unbound Stop"].append(f.run(f.ev("Stop", "sp", stop_hook_active=False))["ms"])
        f.bind("sp", g1, tokens=10000)
        f.human("sp", "q")
        f.asst("sp", tokens=10500, text="a")
        times["bound PostToolUse (3 MB)"] = []
        times["bound Stop (3 MB)"] = []
        for _ in range(30):
            times["bound PostToolUse (3 MB)"].append(f.post("sp")["ms"])
            times["bound Stop (3 MB)"].append(f.run(f.ev("Stop", "sp", stop_hook_active=False, last_assistant_message="a"))["ms"])
        # REVIEW.md finding 4: Stop's cost is bounded by the text after the pending reprint, never by the turn's length
        f.human("sp60", "one long turn")
        f.pad("sp60", 60 * 1024 * 1024)
        r = f.bind("sp60", g1, tokens=10000)
        f.inject("sp60", ctx_of(r))
        f.asst("sp60", tokens=10500, text="a reply without the quote")
        times["bound Stop (60 MB one turn)"] = []
        blocked = 0
        for _ in range(10):
            r = f.run(f.ev("Stop", "sp60", stop_hook_active=False, last_assistant_message="a reply without the quote"))
            times["bound Stop (60 MB one turn)"].append(r["ms"])
            blocked += '"block"' in r["out"]
        check(blocked == 0, "the 60 MB turn's Stop never blocks", "blocked={}".format(blocked))
        for k, v in times.items():
            v = sorted(v)
            mean, p90, mx = statistics.mean(v), v[int(len(v) * 0.9) - 1], v[-1]
            bound = 50 if k.startswith("unbound") else 100
            print("  speed {:<26} mean {:6.1f} ms  p90 {:6.1f} ms  max {:6.1f} ms  (bound {} ms on the mean, 3 MB transcript where stated)".format(k, mean, p90, mx, bound))
            check(mean < bound, "{} mean under {} ms".format(k, bound), "mean {:.1f}".format(mean))

    print("{}/{} passed".format(total - fails, total))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
