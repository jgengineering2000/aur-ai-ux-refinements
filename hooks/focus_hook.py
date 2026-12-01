# focus_hook: the module behind focus.py (imported, so the interpreter caches its bytecode; run it through focus.py)
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Jonathan George
"""
focus — keeps a line of work's FOCUS.md (the owner's own words) in front of the model, per session.

WHY. A supervisor under load drifts off the owner's direction. This tool injects the FOCUS.md beside a bound GOAL.md into the model's
context, isolated per session, and never into the reply. Grammar of GOAL.md and FOCUS.md and the procedure: the `focus` skill.

HOOK MODE (no arguments; one hook JSON object on stdin; the event is hook_event_name). Events that carry agent_id are ignored.
  PostToolUse   a Bash call of `focus.py bind|unbind` binds or unbinds this session and (bind) injects, and spends a pending
                compaction claim; any other call confirms a pending claim (one injection) or injects when the context has
                grown by DELTA tokens since the last one
  SessionStart  prunes dead sessions' caches; source=compact only records a claim (a delegate's compaction runs it too, under
                this session's id and transcript, without agent_id), confirmed by the session's own compact_boundary at its
                next PostToolUse, which injects once; a missing cache is re-derived (resume)
  SessionEnd    deletes this session's cache
  Stop          nothing: a reply is never sent back for the focus
The injection is additionalContext: the FOCUS.md, one line saying to keep it in view and NOT print it, and R(e), the skills this
session invoked whose last load lies before its last compaction or more than DELTA tokens back (each body while the total stays
under MAX_INJECT characters, else one line "re-read the <name> skill: <path>"). The log keeps one `inject` line per injection: the
reason (the event), the bytes, the skills and pointers.

TRUTH AND CACHE. The binding of a session is what the CLI reported binding in the output of the newest successful
`focus.py bind|unbind` Bash call in its transcript: the `bound: <absolute path>` lines under a `focus: bind <N>` line, or
the `focus: unbound` line. The command text is never re-parsed, so a `cd`, a relative path or a refusal is resolved by the
CLI alone. The cache ${XDG_STATE_HOME:-~/.local/state}/aur/focus/<session> {pid, tau, goals, c_last, fh, sk} is derived
from that and can be deleted at any time: a rebuild re-derives the binding in one pass over the transcript. A session whose process is gone (pid missing or its starttime differs) is pruned.

CLI.  focus.py bind GOAL.md...  | unbind | show [session] | owner SESSION | check GOAL.md | prune | --help
Exit: 0 ok, 1 refused, 64 bad invocation (an unrecognized argument runs nothing).
Log: ${XDG_STATE_HOME:-~/.local/state}/aur/focus.log, one line per decision that changes something or refuses (a
PostToolUse that does nothing is not logged): ts, level, session, event, rule and the values compared.
"""

import fcntl
import os
import sys
import time

# json, re and glob cost about 30 ms to import (measured 2026-11-12), more than the rest of an unbound session's
# hook call: they are loaded by heavy() only after the raw fast path (unbound_event) has had its say.
json = re = glob = None
PASTED = BULLET = FRAG = SRC_PATH = SRC_TR = None

DELTA = 80000                      # tokens between reprints (owner, 2026-11-12: "80k token increments")
MAX_INJECT = 9800                  # the platform moves an additionalContext over 10,000 characters to a file
LOG_CAP_BYTES = 8 * 1024 * 1024
STATUS_CMD = "STATUS.cmd"           # beside a goal: one command line, run from the repository root, its output injected with the focus and every STATUS_EVERY seconds
STATUS_EVERY = 1800                 # owner 2026-12-01: a generated status on a timer, so the purpose of the work is never forgotten
STATUS_TIMEOUT = 20
SETTLED_MIN = 600                  # owner 2026-12-01: a settled status within 10 minutes of the last status is not recorded (it fired twice in one minute)
TAIL_BYTES = 1 << 20
MARK = "FOCUS REPRINT"
BIND_HEAD = "focus: bind "
BOUND = "bound: "
UNBOUND_LINE = "focus: unbound"
PATH_KEY = "FOCUS-GOAL-PATH: "
HELP = """usage: focus.py                      (hook mode: one hook JSON object on stdin)
       focus.py bind GOAL.md...       bind this session to those goals and reprint the FOCUS.md beside each (refused, binding nothing, when one has none or fails check)
       focus.py unbind                unbind this session
       focus.py show [SESSION]        list the caches (session, process, liveness, goals)
       focus.py owner SESSION         print the text the owner typed in that session, with transcript line numbers
       focus.py check GOAL.md         verify the grammar, that every quote is verbatim in its source and every date is the source's local day; also a FOCUS.md beside it
       focus.py check FOCUS.md        the same for a focus (quoted bullets), Method (optional), Status (optional), Foundation, Support, each newest first
       focus.py quote SESSION LINE [--sentences A-B[,C]] [--from WORDS] [--ruling "from=>to"]...
                                      print the owner's words of that line as a corrected FOCUS.md bullet (textfix, in memory; nothing is written); the
                                      rulings it needed go into the source group as `; ruling: from=>to` (check accepts a locked change only so)
       focus.py prune                 delete the caches of sessions whose process is gone
       focus.py -h | --help           this text
exit 0 ok, 1 refused, 64 bad invocation
"""


def heavy():
    global json, re, glob, PASTED, BULLET, FRAG, SRC_PATH, SRC_TR
    import glob as _glob
    import json as _json
    import re as _re
    json, re, glob = _json, _re, _glob
    PASTED = re.compile(r"<pasted_content\b.*?</pasted_content>", re.S)
    BULLET = re.compile(r'^- "(.*)" \((.+), (\d{4}-\d\d-\d\d)((?:; ruling: [^;()]+=>[^;()]+)*)\)\s*$', re.S)
    FRAG = re.compile(r'"(.*?)" \(([^()]+?), (\d{4}-\d\d-\d\d)((?:; ruling: [^;()]+=>[^;()]+)*)\)', re.S)
    SRC_PATH = re.compile(r"^(?P<p>[^\s:][^:]*):(?P<a>\d+)(?:-(?P<b>\d+))?$")
    SRC_TR = re.compile(r"^transcript (?P<s>[0-9a-f-]{6,}) lines? (?P<a>\d+)(?:-(?P<b>\d+))?$")


def raw_field(raw, name):
    """the string value of a top-level-looking "name": "value" in raw JSON bytes, or None (no parsing: the fast path only)"""
    i = raw.find(b'"' + name + b'"')
    if i < 0:
        return None
    j = i + len(name) + 2
    while j < len(raw) and raw[j:j + 1] in b": \t\r\n":
        j += 1
    if raw[j:j + 1] != b'"':
        return None
    k = raw.find(b'"', j + 1)
    return raw[j + 1:k].decode("ascii", "replace") if k > j else None


def unbound_event(raw):
    """True when the hook event needs nothing: from an agent, or a PostToolUse/Stop/UserPromptSubmit of a session whose cache says unbound
    and that cannot be a bind (the payload never mentions focus.py). Reads the cache once; imports nothing."""
    if b'"agent_id"' in raw:
        return True
    if b"focus.py" in raw or raw_field(raw, b"hook_event_name") not in ("PostToolUse", "Stop", "UserPromptSubmit"):
        return False
    sid = raw_field(raw, b"session_id")
    if not sid or not all(c.isalnum() or c in "-_" for c in sid):
        return False
    try:
        with open(cache_path(sid), "rb") as fh:
            return b'"goals": []' in fh.read()
    except OSError:
        return False


def top_keys(raw):
    """the sorted top-level key names of a JSON object in raw bytes, by a scan that parses nothing and imports nothing"""
    keys, depth, i, n = [], 0, 0, len(raw)
    while i < n:
        ch = raw[i:i + 1]
        if ch == b'"':
            j = i + 1
            while j < n and raw[j:j + 1] != b'"':
                j += 2 if raw[j:j + 1] == b"\\" else 1
            if depth == 1:
                k = j + 1
                while k < n and raw[k:k + 1] in b" \t\r\n":
                    k += 1
                if raw[k:k + 1] == b":":
                    keys.append(raw[i + 1:j].decode("ascii", "replace"))
            i = j
        elif ch in b"{[":
            depth += 1
        elif ch in b"}]":
            depth -= 1
        i += 1
    return sorted(set(keys))


def log_event_shape(raw):
    """PROCESS 10: what the platform's payload states, so which field separates one session's event from another's is read
    from the log and never remembered. Names and the three routing fields only, never other values. PostToolUse is not
    logged (volume; it carries the tool's output, and the question is about SessionStart and Stop)."""
    name = raw_field(raw, b"hook_event_name")
    if name == "PostToolUse":
        return
    log("INFO", raw_field(raw, b"session_id"), "hook-event", "payload-shape", hook_event_name=name, source=raw_field(raw, b"source"),
        transcript_path=raw_field(raw, b"transcript_path"), keys=",".join(top_keys(raw)))


# ---------------------------------------------------------------- paths, log
def state_root():
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state"), "aur")


def log(level, session, event, rule, **kv):
    path = os.path.join(state_root(), "focus.log")
    line = "ts={} level={} session={} event={} rule={}".format(time.strftime("%Y-%m-%dT%H:%M:%S%z"), level, session or "-", event, rule)
    for k, v in kv.items():
        line += " {}={}".format(k, (json.dumps(str(v)) if json else '"{}"'.format(str(v).replace("\\", "\\\\").replace('"', '\\"'))) if v is not None else "-")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            if os.path.getsize(path) > LOG_CAP_BYTES:
                os.replace(path, path + ".1")
        except OSError:
            pass
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (line + "\n").encode("utf-8", "replace"))
        finally:
            os.close(fd)
    except OSError as e:
        sys.stderr.write("focus: WARNING could not write {}: {}; {}\n".format(path, e, line))


def cache_dir():
    return os.path.join(state_root(), "focus")


def cache_path(sid):
    return os.path.join(cache_dir(), sid)


# ---------------------------------------------------------------- process liveness
def stat_fields(pid):
    """the /proc/<pid>/stat fields after the command name, or None when the process is gone"""
    try:
        with open("/proc/{}/stat".format(pid), "rb") as fh:
            raw = fh.read().decode("utf-8", "replace")
        return raw[raw.rindex(")") + 2:].split()
    except (OSError, ValueError):
        return None


def starttime(pid):
    """field 22 of /proc/<pid>/stat (clock ticks since boot), or None when the process is gone"""
    f = stat_fields(pid)
    try:
        return int(f[19]) if f else None
    except (ValueError, IndexError):
        return None


def comm(pid):
    try:
        with open("/proc/{}/comm".format(pid), "rb") as fh:
            return fh.read().decode("utf-8", "replace").strip()
    except OSError:
        return ""


def ppid(pid):
    f = stat_fields(pid)
    try:
        return int(f[1]) if f else 0
    except (ValueError, IndexError):
        return 0


def session_process():
    """(pid, starttime) of the nearest ancestor whose comm is `claude`, else (None, None)"""
    p = os.getppid()
    for _ in range(64):
        if p <= 1:
            break
        if comm(p) == "claude":
            return p, starttime(p)
        p = ppid(p)
    return None, None


def live(pid, tau):
    return pid is not None and tau is not None and starttime(pid) == tau


# ---------------------------------------------------------------- transcript
def read_tail(path, nbytes):
    """(lines, whole): the complete lines of the last nbytes of the file; whole is True when that reaches the start"""
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        start = max(0, size - nbytes)
        fh.seek(start)
        raw = fh.read()
    lines = raw.split(b"\n")
    if start > 0:
        lines = lines[1:]
    return [l for l in lines if l.strip()], start == 0


def parse(line):
    try:
        o = json.loads(line)
        return o if isinstance(o, dict) else None
    except ValueError:
        return None


def context_tokens(path):
    """input + cache-creation + cache-read tokens of the newest main-thread assistant message, or None"""
    nbytes = TAIL_BYTES
    while True:
        lines, whole = read_tail(path, nbytes)
        for raw in reversed(lines):
            if b'"type":"assistant"' not in raw:
                continue
            o = parse(raw)
            if not o or o.get("type") != "assistant" or o.get("isSidechain"):
                continue
            m = o.get("message") or {}
            if m.get("model") == "<synthetic>":
                continue
            u = m.get("usage") or {}
            n = (u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0)
            if n > 0:
                return n
        if whole:
            return None
        nbytes *= 4


def blocks(msg):
    c = (msg or {}).get("content")
    if isinstance(c, str):
        return [{"type": "text", "text": c}]
    return [b for b in (c or []) if isinstance(b, dict)]


def is_tool_result(o):
    return any(b.get("type") == "tool_result" for b in blocks(o.get("message")))


SYSTEM_TAGS = ("<system-reminder>", "<command-name>", "<command-message>", "<local-command", "<task-notification>",
               "<user-prompt-submit-hook>", "[Request interrupted")


def queued_blocks(o):
    """text blocks of a message the owner typed while a turn was running (the harness stores it as a queued_command
    attachment, not a user line); [] for anything else: task notifications, peer hand-backs, other attachments"""
    a = o.get("attachment")
    if o.get("type") != "attachment" or not isinstance(a, dict) or a.get("type") != "queued_command":
        return []
    org = a.get("origin")
    if a.get("commandMode") != "prompt" or not isinstance(org, dict) or org.get("kind") != "human":
        return []
    p = a.get("prompt")
    if isinstance(p, str):
        p = [{"type": "text", "text": p}]
    return [b for b in (p or []) if isinstance(b, dict)]


def owner_text(o):
    """the text the owner typed in a user line or a queued message, or None when the line is not the owner's"""
    if o.get("type") == "attachment":
        return typed_text(queued_blocks(o))
    if o.get("type") != "user" or o.get("isMeta") or o.get("isCompactSummary") or is_tool_result(o):
        return None
    org = o.get("origin")
    if org is not None and (not isinstance(org, dict) or org.get("kind") != "human"):
        return None
    if o.get("turnOrigin") not in (None, "human"):
        return None
    return typed_text(blocks(o.get("message")))


def typed_text(bs):
    out = []
    for b in bs:
        if b.get("type") != "text":
            continue
        t = PASTED.sub("", b.get("text") or "").strip()
        if t and not t.startswith(SYSTEM_TAGS):
            out.append(t)
    return "\n".join(out) or None


def all_text(o):
    return "\n".join(b.get("text") or "" for b in blocks(o.get("message")) if b.get("type") == "text")


# ---------------------------------------------------------------- binding from the transcript
def output_binding(text):
    """("bind", [absolute paths]) | ("unbind", []) | None: the last complete bind or unbind the CLI reported in this output.
    A bind is a `focus: bind <N>` line followed by N `bound: <absolute path>` lines; anything else breaks the run."""
    found, want, cur = None, 0, []
    for ln in (text or "").split("\n"):
        ln = ln.rstrip("\r")
        if ln == UNBOUND_LINE:
            found, want = ("unbind", []), 0
        elif ln.startswith(BIND_HEAD) and ln[len(BIND_HEAD):].isdigit():
            want, cur = int(ln[len(BIND_HEAD):]), []
        elif want and ln.startswith(BOUND) and os.path.isabs(ln[len(BOUND):]):
            cur.append(ln[len(BOUND):])
            if len(cur) == want:
                found, want = ("bind", cur), 0
        else:
            want = 0
    return found


def response_text(resp):
    """the stdout of a PostToolUse tool_response (a dict for Bash; a string in some versions)"""
    if isinstance(resp, dict):
        return str(resp.get("stdout") or "")
    return resp if isinstance(resp, str) else ""


def result_text(block):
    """the text of a transcript tool_result block (a string or a list of text blocks)"""
    c = block.get("content")
    if isinstance(c, str):
        return c
    return "\n".join(b.get("text") or "" for b in (c or []) if isinstance(b, dict) and b.get("type") == "text")


def recover(path):
    """the goals re-derived from the transcript in one pass over the whole file (paid only when the cache is missing): what the
    CLI reported in the newest successful bind/unbind"""
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError:
        return []
    if b"focus.py" not in raw:
        return []
    headb, unb = BIND_HEAD.encode(), UNBOUND_LINE.encode()
    calls, goals = set(), []
    for line in raw.split(b"\n"):
        bindcall = b"focus.py" in line and b'"tool_use"' in line
        result = bool(calls) and b"tool_result" in line and (headb in line or unb in line)
        if not (bindcall or result):
            continue
        o = parse(line)
        if not o:
            continue
        if o.get("type") == "assistant" and not o.get("isSidechain"):
            for b in blocks(o.get("message")):
                if b.get("type") == "tool_use" and b.get("name") == "Bash" and "focus.py" in ((b.get("input") or {}).get("command") or ""):
                    calls.add(b.get("id"))
        elif o.get("type") == "user":
            for b in blocks(o.get("message")):
                if b.get("type") == "tool_result" and b.get("tool_use_id") in calls and not b.get("is_error"):
                    ob = output_binding(result_text(b))
                    if ob:
                        goals = ob[1]
    return goals


# ---------------------------------------------------------------- GOAL.md
WORDS_H, CHECKS_H, NOTES_H = "## The owner's words", "## Checks", "## Working notes"
FULL_H = "## The owner's words, in full"      # optional, bullet form, checked, left out of the reprint


def headings(text):
    """[(line, is_heading)]: a heading is a `#` line outside a ``` or ~~~ fence (a `# comment` in a code block is not one)"""
    out, fence = [], None
    for ln in text.split("\n"):
        st = ln.lstrip()
        if fence is None and (st.startswith("```") or st.startswith("~~~")):
            fence = st[:3]
        elif fence is not None and st.startswith(fence):
            fence = None
            out.append((ln, False))
            continue
        out.append((ln, fence is None and ln.startswith("#")))
    return out


def sections(text):
    """[(heading line, [body lines])] in order; the first entry is the text before any heading"""
    out = [("", [])]
    for ln, head in headings(text):
        if head:
            out.append((ln.rstrip(), []))
        else:
            out[-1][1].append(ln)
    return out


def parse_rulings(tail):
    """[(from, to)] of the `; ruling: from=>to` items that follow a source's date: the supervisor's reading, by meaning, of a slip the
    correction rules refuse (a negation, a number, a function word of another group)"""
    return [(a.strip(), b.strip()) for a, b in re.findall(r"; ruling: ([^;()]+?)=>([^;()]+)", tail or "")]


def words(text, head=WORDS_H):
    """([(quote, source, date, [(ruling from, to)])], [problem text]) of one owner's-words section: bullets, or (for the main section only) one
    paragraph of `"<quote>" (<source>, <date>)` fragments. Mixed forms and text outside a fragment are problems."""
    ws, bad = [], []
    for h, body in sections(text):
        if h != head:
            continue
        lines = [ln for ln in body if ln.strip()]
        if not lines:
            continue
        if not lines[0].startswith("- "):
            if any(ln.startswith("- ") for ln in lines):
                bad.append("mixed form (a paragraph and bullets in one section): " + next(ln for ln in lines if ln.startswith("- "))[:120])
                continue
            if head == FULL_H:
                bad.append("malformed bullet (the full list takes bullets only): " + lines[0][:120])
                continue
            para = " ".join(ln.strip() for ln in lines)
            for m in FRAG.finditer(para):
                ws.append((m.group(1), m.group(2), m.group(3), parse_rulings(m.group(4))))
            stray = FRAG.sub(" ", para).strip()
            if stray:
                bad.append("stray text outside a fragment: " + stray[:120])
            continue
        items, cur, blank = [], None, False
        for ln in body:
            if ln.startswith("- "):
                cur = [ln]
                items.append(cur)
            elif cur is not None and ln.strip():
                cur.append(ln.strip())
            elif not ln.strip():
                cur = None
            else:
                bad.append("mixed form (text outside a bullet): " + ln.strip()[:120])
        for it in items:
            m = BULLET.match(" ".join(it))
            if m:
                ws.append((m.group(1), m.group(2), m.group(3), parse_rulings(m.group(4))))
            else:
                bad.append(" ".join(it)[:120])
    return ws, bad


def norm(s):
    return re.sub(r"\s+", " ", s).strip()


def fragments(q):
    return [norm(f) for f in q.split("...") if norm(f)]


# ---- corrected quotes: the owner's words with spelling and grammar slips corrected (ai_common, Spec Documents)
NEGATIONS = {"not", "no", "never", "nor", "cannot", "none", "nothing", "neither", "nobody", "without"}
ART = {"a", "an", "the"}
COP = {"is", "are", "was", "were", "be", "been", "being", "am"}
PRON = {"it", "its"}
FUNC = ART | COP | PRON | {"to", "of", "in", "on", "at", "for", "by", "that", "this", "these", "those", "there", "their", "they", "we", "you", "i", "he", "she", "do", "does", "did", "has", "have", "had", "with", "as", "if", "so", "and", "or", "but", "because"}


def _toks(s):
    """[(raw, key)]: whitespace/hyphen separated, edge punctuation stripped from raw, key = lowercase alphanumerics"""
    out = []
    for w in re.split(r"[\s\-\u2010-\u2015]+", s):
        raw = re.sub(r"^[^\w]+|[^\w]+$", "", w)
        key = re.sub(r"[^0-9a-z]", "", raw.lower())
        if key:
            out.append((raw, key))
    return out


def _locked(raw, key):
    """a token whose meaning an edit would change: negation or number, never corrected"""
    return key in NEGATIONS or any(c.isdigit() for c in key) or "n't" in raw.lower() or "n\u2019t" in raw.lower() or bool(re.match(r"^(?:do|does|did|is|are|was|were|has|have|had|can|could|would|should|must|won|ca|ai|need|ought)nt$", key))


def _lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _same_word_fixed(a, b):
    """spelling or inflection fix between two content-word keys (a != b)"""
    m = min(len(a), len(b))
    if m < 4:
        return False
    if _lev(a, b) <= max(1, m // 4):
        return True
    pre = len(os.path.commonprefix([a, b]))
    return pre >= max(3, -(-m * 6 // 10))


def _sub_cost(q, s):
    """1 when Q's token q stands for S's token s as a correction, else None; q, s are (raw, key)"""
    (qr, qk), (sr, sk) = q, s
    if qk == sk:
        return 0 if qr == sr else 1          # case or apostrophe
    if _locked(qr, qk) or _locked(sr, sk):
        return None
    if qk in FUNC and sk in FUNC:
        if any(qk in g and sk in g for g in (ART, COP, PRON)):
            return 1
        if (qk in COP and sk in PRON or qk in PRON and sk in COP) and _lev(qk, sk) <= 1:
            return 1
        return None
    if qk in FUNC or sk in FUNC:
        return None
    return 1 if _same_word_fixed(qk, sk) else None


def corrected_span(q, s, rulings=()):
    """(corrections, [(from, to)]) of the cheapest alignment of the quote word list q to a contiguous span of the source word list s
    (every difference one correction), or None. Insertions/deletions are function words only; a join/split costs 1."""
    n, m = len(q), len(s)
    INF = 10 ** 9
    # d[i][j]: cheapest cost aligning q[:i] to a span of s ending at j (start free)
    d = [[INF] * (m + 1) for _ in range(n + 1)]
    back = [[None] * (m + 1) for _ in range(n + 1)]
    for j in range(m + 1):
        d[0][j] = 0
    for i in range(n + 1):
        for j in range(m + 1):
            c = d[i][j]
            if c >= INF:
                continue
            def go(i2, j2, cost, op):
                if i2 <= n and j2 <= m and c + cost < d[i2][j2]:
                    d[i2][j2] = c + cost
                    back[i2][j2] = (i, j, op)
            if i < n and j < m:
                sc = _sub_cost(q[i], s[j])
                if sc is not None:
                    go(i + 1, j + 1, sc, (s[j][0], q[i][0]) if sc else None)
            if 0 < i < n - 1 and q[i][1] in FUNC and not _locked(*q[i]):   # never at an edge: that would drop what the source holds beside it
                go(i + 1, j, 1, ("", q[i][0]))                    # the quote adds a function word
            if j < m and i > 0 and s[j][1] in FUNC and not _locked(*s[j]):
                go(i, j + 1, 1, (s[j][0], ""))                    # the quote drops a function word
            if i < n and j + 1 < m:                               # one quote word for two source words
                a, b = s[j], s[j + 1]
                if q[i][1] == a[1] + b[1] and not (a[1] in FUNC and b[1] in FUNC) and not any(_locked(*t) for t in (a, b)):
                    go(i + 1, j + 2, 1, (a[0] + " " + b[0], q[i][0]))
            for ra, rb, rf, rt in rulings:                         # a ruling: exactly this source word(s) -> this quote word(s), never a locked-token rule
                if i + len(rt) <= n and j + len(rf) <= m and [x[1] for x in q[i:i + len(rt)]] == [x[1] for x in rt] \
                        and [x[1] for x in s[j:j + len(rf)]] == [x[1] for x in rf]:
                    go(i + len(rt), j + len(rf), 0, (ra, rb, "ruling"))                  # a ruling is the supervisor's, not a correction: it costs none
            if i + 1 < n and j < m:                               # two quote words for one source word
                a, b = q[i], q[i + 1]
                if s[j][1] == a[1] + b[1] and not (a[1] in FUNC and b[1] in FUNC) and not any(_locked(*t) for t in (a, b)):
                    go(i + 2, j + 1, 1, (s[j][0], a[0] + " " + b[0]))
    best = min(range(m + 1), key=lambda j: d[n][j])
    if d[n][best] >= INF:
        return None
    ops, i, j = [], n, best
    while i > 0:
        pi, pj, op = back[i][j]
        if op:
            ops.append(op)
        i, j = pi, pj
    return d[n][best], ops[::-1]


def max_corrections(n):
    """the quote's majority must be verbatim, else it is a paraphrase; a one-word quote may carry one slip"""
    return max(1, n // 2)


def match_fragment(f, text, rulings=()):
    """(True, ops) when fragment f is in text verbatim or with corrections only, else (False, []). An op is (from, to) for a correction
    and (from, to, "ruling") for a ruling `from=>to` of the bullet, which the match used (a ruling is the only way a locked token changes)"""
    if f in norm(text):
        return True, []
    q = _toks(f)
    rl = [(a, b, _toks(a), _toks(b)) for a, b in rulings if _toks(a) and _toks(b)]
    r = corrected_span(q, _toks(text), rl) if q else None
    if r is None or r[0] > max_corrections(len(q)):
        return False, []
    return True, r[1]



FOCUS_NAME = "FOCUS.md"


def focus_beside(goal):
    """the absolute path of the FOCUS.md beside a GOAL.md, or None"""
    p = os.path.join(os.path.dirname(os.path.abspath(goal)), FOCUS_NAME)
    return p if os.path.isfile(p) else None


def is_focus(path):
    return os.path.basename(path) == FOCUS_NAME


def source_of(goals):
    """the log's name of what a reprint of these goals carries: only ever a FOCUS.md, one per goal"""
    return "; ".join(FOCUS_NAME for _ in goals)


def sha(raw):
    import hashlib
    return hashlib.sha1(raw).hexdigest()


def focus_changed(goals, seen):
    """[FOCUS.md path] of the goals whose FOCUS.md differs (by hash) from the one this session last reprinted"""
    out = []
    for g in goals:
        fp = focus_beside(g)
        if fp is None:
            continue
        try:
            with open(fp, "rb") as fh:
                h = sha(fh.read())
        except OSError:
            continue                                 # the reprint path logs an unreadable FOCUS.md
        if (seen or {}).get(fp) != h:
            out.append(fp)
    return out


def focus_status(sid, tp, focus_texts):
    """the status line (never a block) on how current the focus is: the owner messages of this session's transcript after the newest
    line the focus cites from it. No length cutoff: every message `focus.py owner` extracts counts. None without a transcript."""
    if not sid or not tp or not os.path.isfile(tp):
        return None
    cited = []
    for txt in focus_texts:
        for _, _, src, _, _, _ in focus_bullets(txt)[0]:
            m = SRC_TR.match(src)
            if m and sid.startswith(m.group("s")):
                cited.append(int(m.group("b") or m.group("a")))
    last = max(cited) if cited else 0
    n, newest = 0, None
    with open(tp, "rb") as fh:
        for i, line in enumerate(fh, 1):
            if i <= last or (b'"user"' not in line and b"queued_command" not in line):
                continue
            o = parse(line)
            if o and owner_text(o):
                n, newest = n + 1, i
    if not cited:
        return "FOCUS-STATUS: the focus cites no line of this session; {}".format(
            "{} owner message(s) in it, the newest at line {}.".format(n, newest) if n else "no owner message in it.")
    if not n:
        return "FOCUS-STATUS: no owner message since line {}, the newest line this focus cites from this session.".format(last)
    return ("FOCUS-STATUS: {} owner message(s) since line {}, the newest line this focus cites from this session; the newest is line {}. "
            "The focus may not hold the owner's latest direction.".format(n, last, newest))


NO_PRINT = ("Keep what follows in view while you work. It is context for you, not text for the reply: do NOT print it, "
            "quote it or copy it into your reply (owner, 2026-11-29: never print the foundation again).\n"
            "Check whether your current actions track the plan. On a divergence: look for a self-evident resolution, else audit against the brief, "
            "then audit against the plan.\n"
            "Never continue against a plan that does not reconcile; fix it by understanding why (the thinking skill).")


def skill_loads(tp):
    """({skill name: (byte offset, context tokens at the call or None)} of the newest Skill call per name, byte offset of the newest
    compact_boundary or -1) read from the session's transcript. Only the lines that name the Skill tool or the boundary are parsed."""
    try:
        with open(tp, "rb") as fh:
            raw = fh.read()
    except OSError as e:
        log("ERROR", None, "skills", "transcript-unreadable", transcript_path=tp, err=str(e), route="no skill is refreshed this time")
        return {}, -1
    loads, boundary, pos = {}, -1, 0
    for line in raw.split(b"\n"):
        start = pos
        pos += len(line) + 1
        if b'"compact_boundary"' in line:
            o = parse(line)
            if o and o.get("type") == "system" and o.get("subtype") == "compact_boundary":
                boundary = start
        elif b'"name":"Skill"' in line and b'"type":"assistant"' in line:
            o = parse(line)
            if not o or o.get("type") != "assistant" or o.get("isSidechain"):
                continue
            m = o.get("message") or {}
            u = m.get("usage") or {}
            n = (u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0)
            for b in blocks(m):
                name = (b.get("input") or {}).get("skill") if b.get("type") == "tool_use" and b.get("name") == "Skill" else None
                if isinstance(name, str) and name:
                    loads[name] = (start, n or None)
    return loads, boundary


def stale_skills(tp, ctx, sk):
    """R(e): the skills this session invoked whose last load (the Skill call, or a refresh this hook injected: sk {name: [offset,
    context]}) lies before the last compaction or more than DELTA tokens behind ctx, in the order first loaded"""
    loads, boundary = skill_loads(tp)
    out = []
    for name, (off, at) in loads.items():
        if name in sk and sk[name][0] > off:
            off, at = sk[name]
        if off < boundary or (ctx is not None and at is not None and ctx - at > DELTA):
            out.append(name)
    return out


def skill_file(name, cwd):
    """the SKILL.md of a skill by name: the repo's .claude/skills, then the user's; None when neither holds it (a plugin skill)"""
    bases = []
    root = repo_root(cwd) if cwd else None
    if root:
        bases.append(os.path.join(root, ".claude", "skills"))
    bases.append(os.path.join(os.path.expanduser("~"), ".claude", "skills"))
    for b in bases:
        p = os.path.join(b, name, "SKILL.md")
        if os.path.isfile(p):
            return p
    return None


def skill_parts(names, room, cwd, sid=None):
    """(parts, injected [(name, ...)], pointers [name]): each stale skill's body while the total stays within `room` characters,
    else one pointer line: re-read the <name> skill: <path>"""
    parts, injected, pointers = [], [], []
    for name in names:
        p = skill_file(name, cwd)
        body = None
        if p:
            try:
                with open(p, "rb") as fh:
                    body = fh.read().decode("utf-8", "replace").strip("\n")
            except OSError as e:
                log("ERROR", sid, "skills", "skill-unreadable", skill=name, path=p, err=str(e), route="a pointer line instead of the body")
        block = "SKILL-BEGIN {} ({} bytes)\n{}\nSKILL-END".format(name, len(body.encode()), body) if body is not None else None
        if block is not None and len(block) + 2 <= room:
            parts.append(block)
            room -= len(block) + 2
            injected.append(name)
            continue
        line = "re-read the {} skill: {}".format(name, p) if p else "re-read the {} skill: invoke it again with the Skill tool".format(name)
        parts.append(line)
        room -= len(line) + 2
        pointers.append(name)
    return parts, injected, pointers


def status_one(g, reason, sid, cwd, room, spliced=False):
    """The generated status of one goal with a STATUS.cmd beside it: the command's output, or ONE line naming the command and why there
    is no output (non-zero exit with its stderr tail, timeout, cannot run); never nothing. Output longer than `room` characters is
    replaced by a pointer line. spliced: the text goes inside the focus, under `STATUS-OUTPUT (generated <time>):`, after its
    `## Status` section. Every run is logged with the reason (its rule: timer or settled), the bytes and the time. None when no STATUS.cmd."""
    import shlex                                        # lazy: the hook's start-up is bounded, and most calls have no STATUS.cmd
    import subprocess
    try:
        limit = float(os.environ.get("FOCUS_STATUS_TIMEOUT") or STATUS_TIMEOUT)
    except ValueError:
        limit = STATUS_TIMEOUT
    sc = os.path.join(os.path.dirname(g), STATUS_CMD)
    if not os.path.isfile(sc):
        return None
    try:
        with open(sc) as fh:
            cmd = next((l.strip() for l in fh if l.strip()), "")
    except OSError as e:
        cmd = ""
        err = "cannot read {}: {}".format(sc, e)
    root = repo_root(os.path.dirname(g)) or cwd or os.getcwd()
    t0, rc, out, err = time.time(), None, "", None
    try:
        argv = shlex.split(cmd)
        if not argv:
            raise ValueError("{} holds no command".format(sc))
        r = subprocess.run(argv, cwd=root, capture_output=True, text=True, errors="replace", timeout=limit, stdin=subprocess.DEVNULL)
        rc, out = r.returncode, r.stdout
        if rc != 0:
            err = "exit {}: {}".format(rc, " ".join(r.stderr.strip().splitlines()[-3:])[-300:])
    except subprocess.TimeoutExpired:
        err = "timed out after {:g} s".format(limit)
    except (OSError, ValueError) as e:
        err = "could not run: {}".format(e)
    ms = int((time.time() - t0) * 1000)
    head = "STATUS-OUTPUT (generated {}):\n".format(time.strftime("%Y-%m-%d %H:%M:%S")) if spliced else ""
    if err:
        text = head + "STATUS ({}): `{}` {}".format(reason, cmd, err)
        log("ERROR", sid, "status", reason, command=cmd, root=root, rc=rc, err=err, bytes=len(out.encode()), ms=ms, spliced=spliced, route="one line naming the command and why, injected in place of the output")
        return text
    text = head + ("{}".format(out.strip("\n")) if spliced else "STATUS ({}; `{}`):\n{}".format(reason, cmd, out.strip("\n")))
    how = "output"
    if len(text) > room:
        text = head + "STATUS ({}): `{}` printed {} characters, over the {} left in the injection budget; run it from {} to read it".format(reason, cmd, len(text), max(room, 0), root)
        how = "pointer-line"
    log("INFO", sid, "status", reason, command=cmd, root=root, rc=rc, bytes=len(out.encode()), ms=ms, spliced=spliced, injected=how)
    return text


def status_text(goals, reason, sid, cwd, room, skip=()):
    """The generated status of each goal that has a STATUS.cmd beside it (see status_one), except the goals in `skip` (their output is
    spliced into the focus). "" when no goal has a STATUS.cmd."""
    parts = []
    for g in goals:
        if g in skip:
            continue
        text = status_one(g, reason, sid, cwd, room)
        if text is None:
            continue
        room -= len(text) + 2
        parts.append(text)
    return "\n\n".join(parts)


def splice_status(body, output):
    """body with `output` inserted at the end of its `## Status` section (before the next `## ` heading, or at the end); body unchanged
    when it has no such section"""
    lines = body.split("\n")
    try:
        i = lines.index("## Status")
    except ValueError:
        return body
    j = next((k for k in range(i + 1, len(lines)) if lines[k].startswith("## ")), len(lines))
    while j > i + 1 and not lines[j - 1].strip():
        j -= 1
    return "\n".join(lines[:j] + ["", output] + ([""] if j < len(lines) else []) + lines[j:])


def has_status_section(body):
    return "## Status" in body.split("\n")


def reprint_text(goals, reason, sid=None, seen=None, tp=None, ctx=None, sk=None, info=None, cwd=None):
    """What goes into the model's context: the FOCUS.md of each goal, a do-not-print line, the FOCUS-STATUS line, and R(e) (the stale
    skills, in `sk`'s terms, bodies while they fit under MAX_INJECT, else pointer lines). seen, when given, is filled with
    {FOCUS.md path: sha1 of the bytes}; sk with {skill: [offset, context]} for each body injected; info with {"skills", "pointers"}.
    A goal whose FOCUS.md is missing or unreadable adds nothing (ERROR logged); the goal is never its stand-in. "" when nothing is left."""
    entries = []
    for g in goals:
        fp = g if is_focus(g) else focus_beside(g)
        if fp is None:
            log("ERROR", sid, "reprint", "focus-missing", goal=g, reason=reason, route="nothing is reprinted for this goal; the goal is never a stand-in")
            continue
        try:
            with open(fp, "rb") as fh:
                raw = fh.read()
            entries.append((fp, raw.decode("utf-8", "replace").strip("\n")))
            if seen is not None:
                seen[fp] = sha(raw)
        except OSError as e:
            log("ERROR", sid, "reprint", "focus-unreadable", focus=fp, err=e, reason=reason, route="nothing is reprinted for this goal")
    if not entries:
        return ""
    parts = ["{} ({}). {}".format(MARK, reason, NO_PRINT)]
    status = focus_status(sid, tp, [b for _, b in entries]) if sid and tp else None
    if status:
        parts.append(status)
    inline = [path for path, body in entries if sid and has_status_section(body) and os.path.isfile(os.path.join(os.path.dirname(path), STATUS_CMD))]
    base = len("\n\n".join(parts + ["{}{}\nFOCUS-BEGIN ({} bytes)\n{}\nFOCUS-END".format(PATH_KEY, path, len(body.encode()), body) for path, body in entries]))
    for path, body in entries:
        if path in inline:                       # the generated status follows the focus's own `## Status` section
            out = status_one(path, reason, sid, cwd, MAX_INJECT - base - 2, spliced=True)
            body = splice_status(body, out)
            base += len(out) + 4
            if info is not None:
                info["status"] = True
        parts.append("{}{}\nFOCUS-BEGIN ({} bytes)\n{}\nFOCUS-END".format(PATH_KEY, path, len(body.encode()), body))
    st = status_text(goals, reason, sid, cwd, MAX_INJECT - len("\n\n".join(parts)) - 2, skip=set(inline) | {g for g in goals if focus_beside(g) in inline}) if sid else ""     # the CLI (no session) prints no status: the hook injects it once
    if st:
        parts.append(st)
        if info is not None:
            info["status"] = True
    injected, pointers = [], []
    if tp and sk is not None and os.path.isfile(tp):
        names = stale_skills(tp, ctx, sk)
        if names:
            room = MAX_INJECT - len("\n\n".join(parts)) - 2
            sparts, injected, pointers = skill_parts(names, room, cwd, sid)
            parts.extend(sparts)
            for n in injected:
                sk[n] = [transcript_size(tp) or 0, ctx]
    if info is not None:
        info["skills"], info["pointers"] = injected, pointers
    return "\n\n".join(parts)


def repo_root(start):
    d = os.path.abspath(start)
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return d
        if os.path.dirname(d) == d:
            return None
        d = os.path.dirname(d)


def find_transcript(prefix):
    home = os.path.expanduser("~")
    hits = sorted(glob.glob(os.path.join(home, ".claude", "projects", "*", prefix + "*.jsonl")))
    return hits[0] if hits else None




def source_text(src, root):
    """(text, None) of the cited lines, or (None, why)"""
    m = SRC_TR.match(src)
    if m:
        t = find_transcript(m.group("s"))
        if not t:
            return None, "no transcript of session {} under ~/.claude/projects".format(m.group("s"))
        a, b = int(m.group("a")), int(m.group("b") or m.group("a"))
        out = []
        with open(t, "rb") as fh:
            for n, line in enumerate(fh, 1):
                if n > b:
                    break
                if n >= a:
                    o = parse(line)
                    out.append(all_text(o) if o and o.get("type") == "user" else (owner_text(o) or "") if o and o.get("type") == "attachment" else "")
        return ("\n".join(out), None) if out else (None, "transcript {} has no line {}".format(m.group("s"), a))
    m = SRC_PATH.match(src)
    if m:
        if os.path.isabs(m.group("p")):
            return None, "absolute path in a source (use a repo-relative path)"
        if root is None:
            return None, "no git repository above the goal file to resolve {}".format(m.group("p"))
        f = os.path.join(root, m.group("p"))
        if not os.path.isfile(f):
            return None, "no such file {}".format(m.group("p"))
        a, b = int(m.group("a")), int(m.group("b") or m.group("a"))
        with open(f, encoding="utf-8", errors="replace") as fh:
            ls = fh.read().split("\n")
        if a < 1 or b > len(ls) or a > b:
            return None, "{} has {} lines, cited {}-{}".format(m.group("p"), len(ls), a, b)
        return "\n".join(ls[a - 1:b]), None
    return None, "source is neither <repo-relative path>:<line> nor `transcript <session-id prefix> line <N>`"




def focus_items(text):
    """([whitespace-normalized item text], [problem text]) of a FOCUS.md: an item is a bullet (its dash dropped) or a paragraph
    under a `## ` section; a wrapped item continues until a blank line. Each must end with a source group."""
    items = []
    for h, body in sections(text)[1:]:
        if not h.startswith("## "):
            continue
        cur = None
        for ln in body:
            if not ln.strip():
                cur = None
            elif ln.startswith("- "):
                cur = [ln[2:].strip()]
                items.append(cur)
            elif cur is not None:
                cur.append(ln.strip())
            else:
                cur = [ln.strip()]
                items.append(cur)
    return [norm(" ".join(i)) for i in items], []


def owner_line_numbers(prefix):
    """({line number: timestamp or None} of the transcript's owner messages, None), or (None, why)"""
    t = find_transcript(prefix)
    if not t:
        return None, "no transcript of session {} under ~/.claude/projects".format(prefix)
    ok = {}
    with open(t, "rb") as fh:
        for n, line in enumerate(fh, 1):
            if b'"user"' not in line and b"queued_command" not in line:
                continue                             # an owner line is a user line or a queued_command attachment
            o = parse(line)
            if o and owner_text(o):
                ok[n] = o.get("timestamp")
    return ok, None


def line_stamp(prefix, n):
    """(timestamp text of line n of the session's transcript, None), or (None, why)"""
    t = find_transcript(prefix)
    if not t:
        return None, "no transcript of session {} under ~/.claude/projects".format(prefix)
    with open(t, "rb") as fh:
        for i, line in enumerate(fh, 1):
            if i == n:
                o = parse(line)
                ts = o.get("timestamp") if o else None
                return (ts, None) if ts else (None, "line {} of transcript {} has no timestamp".format(n, prefix))
    return None, "transcript {} has no line {}".format(prefix, n)


def stamp_utc(ts):
    """the timezone-aware datetime of a transcript timestamp (ISO 8601, UTC when it carries no offset)"""
    import datetime
    d = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)


def local_day(ts):
    """the machine's local calendar day (YYYY-MM-DD) of a transcript timestamp"""
    return stamp_utc(ts).astimezone().strftime("%Y-%m-%d")


def date_problem(src, stated, stamps):
    """a problem text when a transcript source's stated date is not the local day of its first cited line, else None (a path source
    carries the owner's own date and is not checked). stamps caches {(prefix, line): (ts, why)}"""
    m = SRC_TR.match(src)
    if not m:
        return None
    key = (m.group("s"), int(m.group("a")))
    if key not in stamps:
        stamps[key] = line_stamp(*key)
    ts, why = stamps[key]
    if ts is None:
        return "source {!r}: {}".format(src, why)
    try:
        actual = local_day(ts)
    except ValueError:
        return "source {!r}: timestamp {!r} is not an ISO 8601 time".format(src, ts)
    if actual != stated:
        return "source {!r}: the stated date {} is not the local day of that line ({}, from {})".format(src, stated, actual, ts)
    return None


FOCUS_SECTIONS = ("## Method", "## Status", "## Foundation", "## Support")   # Method and Status are optional and pinned: exempt from the Foundation/Support date rule
FOCUS_BULLET = None


def focus_bullets(text):
    """([(section heading, quote, source, date, item text, rulings)], [problem text]) of a FOCUS.md: under each `## ` section a bullet is
    `- "<quote>" (<source>, <YYYY-MM-DD>)`; a wrapped bullet continues until a blank line; any other text is a problem"""
    global FOCUS_BULLET
    if FOCUS_BULLET is None:
        FOCUS_BULLET = re.compile(r'^"(.*)" \((.+), (\d{4}-\d\d-\d\d)((?:; ruling: [^;()]+=>[^;()]+)*)\)$', re.S)
    out, bad = [], []
    for h, body in sections(text)[1:]:
        if not h.startswith("## "):
            continue
        items, cur = [], None
        for ln in body:
            if not ln.strip():
                cur = None
            elif ln.startswith("- "):
                cur = [ln[2:].strip()]
                items.append(cur)
            elif cur is not None:
                cur.append(ln.strip())
            else:
                bad.append("text outside a bullet under `{}` (the focus holds only quoted bullets): {}".format(h, ln.strip()[:80]))
        for it in items:
            t = norm(" ".join(it))
            m = FOCUS_BULLET.match(t)
            if m:
                out.append((h, m.group(1), m.group(2), m.group(3), t, parse_rulings(m.group(4))))
            elif re.search(r"\((?:transcript [^()]*?|[^()]*?:\d+(?:-\d+)?)\)$", t):
                bad.append("bullet has no date: want - \"<quote>\" (<source>, <YYYY-MM-DD>): {}".format(t[:100]))
            else:
                bad.append("malformed bullet, want - \"<quote>\" (<source>, <YYYY-MM-DD>): {}".format(t[:100]))
    return out, bad


def check_focus(path):
    """list of problems (empty means the FOCUS.md is valid)"""
    return check_focus_full(path)[0]


def check_focus_full(path):
    """(problems, corrections): the grammar, every quote verbatim in its source (the goal's correction rule), every transcript source an
    owner message with the date of its local day, an optional Method, Foundation, Support each newest first (Method exempt from the Foundation/Support date rule), the size"""
    fixes = []
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as e:
        return ["cannot read {}: {}".format(path, e)], fixes
    probs = []
    secs = sections(text)
    heads = [h for h, _ in secs[1:]]
    bullets, bad = focus_bullets(text)
    paras, cur = [], None
    for ln in (secs[1][1] if len(secs) > 1 else []):
        if not ln.strip():
            cur = None
        elif cur is None:
            cur = [ln.strip()]
            paras.append(cur)
        else:
            cur.append(ln.strip())
    has_status = any(re.match(r"^Status: (drafted|approved)\b", " ".join(p)) for p in paras)
    if not has_status and not bullets:
        probs.append("old format FOCUS.md (no `Status:` line, no quoted bullets with a source and a date): rewrite it as the owner's words "
                     "with `focus.py quote <session> <line>` and check it with `focus.py check`")
    if not re.match(r"^# Focus: \S", heads[0] if heads else ""):
        probs.append("first heading must be `# Focus: <thread>`")
    if not has_status:
        probs.append("a `Status: drafted ...` or `Status: approved ...` paragraph must follow the heading")
    elif len(paras) > 1:
        probs.append("text besides the one `Status:` paragraph before the first `## ` section: {}".format(" ".join(paras[1])[:80]))
    probs += bad
    sec_heads = [h for h in heads[1:] if h.startswith("## ")]
    for h in sec_heads:
        if h not in FOCUS_SECTIONS:
            probs.append("section `{}` is not Method, Status, Foundation or Support (the focus has an optional `## Method`, an optional `## Status`, then `## Foundation`, then `## Support`)".format(h))
    known = [h for h in sec_heads if h in FOCUS_SECTIONS]
    if known != [h for h in FOCUS_SECTIONS if h in known]:
        probs.append("section order: an optional `## Method` comes first, then an optional `## Status`, then `## Foundation`, then `## Support`")
    if not sec_heads:
        probs.append("no `## ` section")
    if not bullets and not bad:
        probs.append("no bullets")
    root = repo_root(os.path.dirname(os.path.abspath(path)))
    owners, stamps, times = {}, {}, {}
    for h, q, src, date, it, rul in bullets:
        m = SRC_TR.match(src)
        t = None
        if m:
            pre_ = m.group("s")
            if pre_ not in owners:
                owners[pre_] = owner_line_numbers(pre_)
            ok, why = owners[pre_]
            if ok is None:
                probs.append("source {!r}: {}".format(src, why))
                continue
            a, b = int(m.group("a")), int(m.group("b") or m.group("a"))
            nonowner = [n for n in (a, b) if n not in ok]
            if nonowner:
                probs.append("source {!r}: line {} of transcript {} is not an owner message".format(src, nonowner[0], pre_))
                continue
            dp = date_problem(src, date, stamps)
            if dp:
                probs.append(dp)
            elif ok.get(a):
                t = stamp_utc(ok[a])
        tx, why = source_text(src, root)
        if tx is None:
            probs.append("source {!r} refused: {}".format(src, why))
            continue
        used = set()
        for f in fragments(q):
            good, fx = match_fragment(f, tx, rul)
            if not good:
                probs.append("fragment not verbatim in {} (nor verbatim with spelling and grammar corrected, nor by its rulings): {!r}".format(src, f[:100]))
            fixes += [(src, x[0], x[1], "ruling" if len(x) == 3 else "") for x in fx]
            used |= {(x[0], x[1]) for x in fx if len(x) == 3}
        probs += ["ruling {}=>{} on {} is stale: the bullet's match does not use it".format(a, b, src) for a, b in rul if (a, b) not in used]
        times.setdefault(h, []).append((date, t, src))
    def older(x, y):
        """x is older than y: by local day, and within one day by timestamp when both are transcript lines"""
        return x[0] < y[0] or (x[0] == y[0] and x[1] is not None and y[1] is not None and x[1] < y[1])
    for h, ts in times.items():
        for x, y in zip(ts, ts[1:]):
            if older(x, y):
                probs.append("`{}` is not newest first: {} is older than the {} after it".format(h, x[2], y[2]))
    f_, s_ = times.get("## Foundation"), times.get("## Support")
    if f_ and s_:
        nf = max(f_, key=lambda x: (x[0], x[1] is not None and x[1].timestamp() or 0))
        ns = max(s_, key=lambda x: (x[0], x[1] is not None and x[1].timestamp() or 0))
        if older(nf, ns):
            probs.append("Foundation's newest source ({}) is older than Support's newest ({}): the newest direction is the foundation".format(nf[2], ns[2]))
    n = len(reprint_text([os.path.abspath(path)], "x"))
    if n > MAX_INJECT:
        probs.append("the reprint is {} characters; the limit is 9,800 (the platform moves an additionalContext over 10,000 to a file)".format(n))
    return probs, fixes


def check_goal(path):
    """list of problems (empty means the goal file is valid)"""
    return check_goal_full(path)[0]


def check_goal_full(path):
    """(problems, corrections): corrections is [(source, from, to)] accepted in the quotes"""
    fixes = []
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as e:
        return ["cannot read {}: {}".format(path, e)], fixes
    probs = []
    heads = [h for h, _ in sections(text)[1:]]
    if not re.match(r"^# Goal: \S", heads[0] if heads else ""):
        probs.append("first heading must be `# Goal: <thread>`")
    for want in (WORDS_H, CHECKS_H):
        if want not in heads:
            probs.append("missing section `{}`".format(want))
    if not heads or heads[-1] != NOTES_H:
        probs.append("`{}` must be the last section".format(NOTES_H))
    if FULL_H in heads:
        order = [h for h in heads if h in (WORDS_H, FULL_H, CHECKS_H)]
        if order != [WORDS_H, FULL_H, CHECKS_H]:
            probs.append("section order: `{}` goes after `{}` and before `{}`".format(FULL_H, WORDS_H, CHECKS_H))
    ws, bad = words(text)
    fw, fbad = words(text, FULL_H)
    ws += fw
    bad += fbad
    probs += ["malformed bullet or fragment (want - \"<verbatim>\" (<source>, <YYYY-MM-DD>), or a paragraph of such fragments): " + b for b in bad]
    root = repo_root(os.path.dirname(os.path.abspath(path)))
    stamps = {}
    for q, src, date, rul in ws:
        t, why = source_text(src, root)
        if t is None:
            probs.append("source {!r} refused: {}".format(src, why))
            continue
        dp = date_problem(src, date, stamps)
        if dp:
            probs.append(dp)
        used = set()
        for f in fragments(q):
            ok, fx = match_fragment(f, t, rul)
            if not ok:
                probs.append("fragment not verbatim in {} (nor verbatim with spelling and grammar corrected, nor by its rulings): {!r}".format(src, f[:100]))
            fixes += [(src, x[0], x[1], "ruling" if len(x) == 3 else "") for x in fx]
            used |= {(x[0], x[1]) for x in fx if len(x) == 3}
        probs += ["ruling {}=>{} on {} is stale: the bullet's match does not use it".format(a, b, src) for a, b in rul if (a, b) not in used]
    n = len(reprint_text([os.path.abspath(path)], "x"))
    if n > MAX_INJECT:
        probs.append("the reprint is {} characters; the platform moves an additionalContext over 10,000 to a file (limit {})".format(n, MAX_INJECT))
    return probs, fixes


# ---------------------------------------------------------------- cache
def load_cache(sid):
    try:
        with open(cache_path(sid), encoding="utf-8") as fh:
            c = json.load(fh)
        if not isinstance(c, dict) or not isinstance(c.get("goals"), list):
            raise ValueError("shape")
        return c
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        log("ERROR", sid, "cache", "unreadable-cache-deleted", path=cache_path(sid), err="{}: {}".format(type(e).__name__, e))
        try:
            os.remove(cache_path(sid))
        except OSError:
            pass
        return None


def save_cache(sid, c):
    os.makedirs(cache_dir(), exist_ok=True)
    tmp = cache_path(sid) + ".tmp{}".format(os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(c, fh)
    os.replace(tmp, cache_path(sid))


class Lock:
    def __init__(self, sid):
        os.makedirs(cache_dir(), exist_ok=True)
        self.fd = os.open(cache_path(sid) + ".lock", os.O_WRONLY | os.O_CREAT, 0o600)

    def __enter__(self):
        fcntl.flock(self.fd, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        os.close(self.fd)


def prune(skip=None):
    """delete the caches of dead sessions; returns the session ids removed"""
    gone = []
    try:
        names = os.listdir(cache_dir())
    except OSError:
        return gone
    for n in names:
        if n.endswith(".lock") or ".tmp" in n or n == skip:
            continue
        try:
            with open(os.path.join(cache_dir(), n), encoding="utf-8") as fh:
                c = json.load(fh)
            alive = live(c.get("pid"), c.get("tau"))
            why = "process {} recorded starttime {} now {}".format(c.get("pid"), c.get("tau"), starttime(c.get("pid")) if c.get("pid") else None)
        except (OSError, ValueError) as e:
            alive, why = False, "unreadable cache: {}".format(e)
        if not alive:
            for suffix in ("", ".lock"):
                try:
                    os.remove(os.path.join(cache_dir(), n + suffix))
                except OSError:
                    pass
            log("INFO", n, "prune", "dead-session", compared=why)
            gone.append(n)
    return gone


def ensure_cache(sid, tp):
    """the session's cache, built from its transcript when missing (under the lock)"""
    c = load_cache(sid)
    if c is not None:
        return c
    with Lock(sid):
        c = load_cache(sid)
        if c is not None:
            return c
        pid, tau = session_process()
        goals = recover(tp) if tp else []
        goals = [g for g in goals if os.path.isfile(g)]
        c = {"pid": pid, "tau": tau, "goals": goals, "c_last": None}
        save_cache(sid, c)
        log("INFO", sid, "recover", "cache-rebuilt-from-transcript", goals=goals, pid=pid, tau=tau, transcript=tp)
    return c


# ---------------------------------------------------------------- hook mode
def transcript_size(tp):
    try:
        return os.path.getsize(tp) if tp else None
    except OSError:
        return None


def own_boundary(tp, off):
    """(the byte offset of the first system/compact_boundary record at or after byte `off` of the transcript or None,
    the end of the bytes searched).
    Only lines that name the marker are parsed, so a tool output that quotes it (escaped) is never mistaken for one.
    An unreadable transcript raises OSError: the caller cannot judge the claim and keeps it."""
    with open(tp, "rb") as fh:
        fh.seek(off)
        data = fh.read()
    pos = 0
    for line in data.split(b"\n"):
        if b'"compact_boundary"' in line:
            o = parse(line)
            if o and o.get("type") == "system" and o.get("subtype") == "compact_boundary":
                return off + pos, off + len(data)
        pos += len(line) + 1
    return None, off + len(data)


def settle_claim(sid, c, tp, event):
    """A SessionStart(compact) is a claim, not a fact: the platform runs it for a delegate's compaction too, under this
    session's id and transcript. The session's own compaction writes its compact_boundary here, after the hook returns and
    before the session's next event; another context's never does. True when this event confirms the claim."""
    off = c.get("claim_off")
    if off is None:
        return False
    # sigma (seen_off): every boundary before it is accounted for (searched by a settle, or before a bind or unbind), and
    # every boundary in this transcript is this session's own, so the search runs from sigma whichever side of SessionStart
    # the platform wrote it. Set only where the cache is saved anyway: no write per call.
    seen = c.get("seen_off")
    start = min(seen, off) if isinstance(seen, int) else off
    end = None
    try:
        at, end = own_boundary(tp, start) if tp and os.path.isfile(tp) else (None, None)
    except OSError as e:
        log("WARNING", sid, event, "claim-kept-transcript-unreadable", transcript_path=tp, err=str(e), claim_off=off,
            route="the claim cannot be judged, so it is kept and the next own event that can read the transcript settles it")
        return False
    c["claim_off"] = None
    if end is not None:
        c["seen_off"] = end                          # searched to here: every boundary before it is accounted for
    save_cache(sid, c)                               # the claim is spent whatever the caller does next (a no-op cadence returns unsaved)
    if at is None:
        log("INFO", sid, event, "unconfirmed-no-own-boundary", route="no-compact-boundary-in-own-transcript", claim_off=off, searched_from=start, c_last=c.get("c_last"),
            agent_type=c.pop("claim_agent_type", None))
        return False
    c.pop("claim_agent_type", None)
    c["c_last"] = None
    save_cache(sid, c)
    log("INFO", sid, event, "reprint-after-compaction", route="confirmed-by-own-boundary", claim_off=off, searched_from=start, boundary_at=at, goals=c["goals"], source=source_of(c["goals"]))
    return True


def emit(event, text, sid):
    if len(text) > MAX_INJECT:
        log("ERROR", sid, event, "reprint-over-limit", chars=len(text), limit=MAX_INJECT,
            route="emitted anyway; the platform moves it to a file and shows a 2,000-character preview")
    sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}))


def due_status(c, sid, cwd):
    """(rule, text) of the status due now, or None: a pending status (the main thread settled) first, else the timer. Spends the
    pending mark and restarts the timer; the text is "" (never None) when no goal has a STATUS.cmd."""
    pending = c.pop("status_pending", None)
    if pending:
        reason = "settled: the main thread's turn ended at {} with no background agent running".format(time.strftime("%H:%M:%S", time.localtime(pending)))
        rule = "settled"
    elif time.time() - (c.get("status_t") or 0) >= STATUS_EVERY:
        reason = "timer: {} min since the last status".format(STATUS_EVERY // 60)
        rule = "timer"
    else:
        return None
    st = status_text(c["goals"], reason, sid, cwd, MAX_INJECT)
    c["status_t"] = time.time()
    return (rule, st) if st else None


def cmd_post_tool_use(d):
    sid, tp = d.get("session_id"), d.get("transcript_path")
    if not sid:
        return
    binding = None
    if d.get("tool_name") == "Bash" and "focus.py" in (((d.get("tool_input") or {}).get("command")) or ""):
        binding = output_binding(response_text(d.get("tool_response")))
    if binding is None:
        c = ensure_cache(sid, tp)                    # present: one stat and a small read; missing: rebuilt once
        if not c["goals"]:
            return                                   # the fast path for an unbound session
    ctx = context_tokens(tp) if tp and os.path.isfile(tp) else None
    out = None
    why, info = None, {}

    def rp(goals, reason):
        nonlocal why
        why = reason
        out_ = reprint_text(goals, reason, sid, c["fh"], tp, ctx=ctx, sk=c.setdefault("sk", {}), info=info, cwd=d.get("cwd"))
        if info.get("status"):
            c["status_t"] = time.time()
        return out_

    def tick():
        """no reprint is due: the status alone, when the main thread settled (a pending status) or STATUS_EVERY seconds have passed
        since the last status injection (none yet counts as due)"""
        nonlocal why
        r = due_status(c, sid, d.get("cwd"))
        why = "status " + r[0] if r else why
        return r[1] if r else None
    with Lock(sid):
        c = load_cache(sid) or {"pid": None, "tau": None, "goals": [], "c_last": None}
        if binding is not None:
            kind, paths = binding
            if c.get("claim_off") is not None:      # a bind's reprint is the one the context needs; an unbound session owes none
                log("INFO", sid, kind, "compaction-claim-spent", claim_off=c["claim_off"], agent_type=c.get("claim_agent_type"),
                    route="the {} is this session's next own event, so the pending compaction claim is settled by it, not by a reprint".format(kind))
                c["claim_off"] = None
                c.pop("claim_agent_type", None)
            c["seen_off"] = transcript_size(tp)      # a bind's reprint (or an unbind) accounts for every earlier boundary
            if kind == "unbind":
                c["goals"], c["c_last"], c["fh"], c["sk"] = [], None, {}, {}
                log("INFO", sid, "unbind", "explicit")
            else:
                goals = [g for g in paths if os.path.isfile(g)]
                if len(goals) < len(paths):
                    log("ERROR", sid, "bind", "reported-goal-file-missing", reported=paths, kept=goals)
                if not goals:
                    return
                if not live(c.get("pid"), c.get("tau")):
                    c["pid"], c["tau"] = session_process()
                c["goals"], c["c_last"], c["fh"] = goals, ctx, {}
                out = rp(goals, "bound this session")
                log("INFO", sid, "bind", "reprint", goals=goals, context=ctx, source=source_of(goals))
        elif c["goals"] and settle_claim(sid, c, tp, "post-tool-use"):
            c["fh"] = {}
            out = rp(c["goals"], "after a compaction")
        elif c["goals"] and focus_changed(c["goals"], c.get("fh")):
            changed = focus_changed(c["goals"], c.get("fh"))
            c["fh"] = dict(c.get("fh") or {})
            out = rp(c["goals"], "the focus was edited since its last reprint")
            log("INFO", sid, "reprint", "focus-edited", context=ctx, changed=changed, goals=c["goals"], source=source_of(c["goals"]))
            c["c_last"] = ctx if ctx is not None else c.get("c_last")
        elif c["goals"]:
            last = c.get("c_last")
            if ctx is None:
                log("INFO", sid, "cadence", "no-context-tokens-in-transcript", transcript=tp, c_last=last)
                out = tick()
                if not out:
                    return
            if last is None:
                c["c_last"] = ctx
                log("INFO", sid, "seed", "c_last-was-unknown", context=ctx)
            elif ctx - last >= DELTA:
                c["fh"] = {}
                out = rp(c["goals"], "context +{}k since the last reprint".format((ctx - last) // 1000))
                log("INFO", sid, "reprint", "cadence", context=ctx, c_last=last, delta=DELTA, goals=c["goals"], source=source_of(c["goals"]))
                c["c_last"] = ctx
            elif ctx < last:
                log("INFO", sid, "reseed", "context-shrank-without-compaction", context=ctx, c_last=last)
                c["c_last"] = ctx
                out = tick()
            else:
                out = tick()
                if not out:
                    return
        else:
            return
        save_cache(sid, c)
    if out:
        emit("PostToolUse", out, sid)
        log("INFO", sid, "inject", "injected", reason=why, hook="PostToolUse", bytes=len(out.encode()), skills=",".join(info.get("skills") or []) or None, pointers=",".join(info.get("pointers") or []) or None,
            route="focus and the stale skills went into the model's context only; the reply is never asked to carry them")


def cmd_session_start(d):
    sid, tp, src = d.get("session_id"), d.get("transcript_path"), d.get("source")
    if not sid:
        return
    prune(skip=sid)
    pid, tau = session_process()
    out = None
    with Lock(sid):
        c = load_cache(sid)
        if c is None:
            goals = recover(tp) if tp and os.path.isfile(tp) else []
            goals = [g for g in goals if os.path.isfile(g)]
            c = {"pid": pid, "tau": tau, "goals": goals, "c_last": None}
            log("INFO", sid, "session-start", "cache-built", source=src, goals=goals, pid=pid, tau=tau)
        c["pid"], c["tau"] = pid, tau
        if src == "compact" and c["goals"]:
            if c.get("claim_off") is None:           # two claims before one boundary are one claim: the oldest stands
                c["claim_off"] = transcript_size(tp) or 0
            if d.get("agent_type"):
                c["claim_agent_type"] = d.get("agent_type")
            log("INFO", sid, "session-start", "compaction-claimed", claim_off=c["claim_off"], agent_type=d.get("agent_type"),
                route="nothing emitted and c_last kept; the session's next own event looks for its own compact_boundary from this offset")
        save_cache(sid, c)
    if out:
        emit("SessionStart", out, sid)


def cmd_session_end(d):
    sid = d.get("session_id")
    if not sid:
        return
    for suffix in ("", ".lock"):
        try:
            os.remove(cache_path(sid) + suffix)
        except OSError:
            pass
    log("INFO", sid, "session-end", "cache-deleted")


AGENT_TASKS = ("subagent", "teammate", "workflow", "cloud session")     # the Stop input's background_tasks[].type values that are agents (shell, monitor and MCP tasks are not)


def cmd_stop(d):
    """A Stop is never sent back for the focus: the reprint is context for the model, not text for the reply. The main thread has
    SETTLED when its turn ends (this event, never a subagent's: hook_main drops events with agent_id) and the Stop input's
    background_tasks holds no agent. The status is then only RECORDED (c["status_pending"]); the next UserPromptSubmit or PostToolUse
    injects it. Nothing is printed: a Stop that returns additionalContext or decision block makes the model continue on its own."""
    sid = d.get("session_id")
    if not sid:
        return
    tasks = d.get("background_tasks")
    if not isinstance(tasks, list):
        return                                       # no task registry in this Stop (the field is absent when it is unreachable): settled is unknown, the timer still runs
    running = [t.get("id") for t in tasks if isinstance(t, dict) and t.get("type") in AGENT_TASKS]
    with Lock(sid):
        c = load_cache(sid)
        if not c or not c.get("goals"):
            return
        if running:
            log("INFO", sid, "stop", "not-settled", agents=",".join(str(x) for x in running), route="a background agent is still running: nothing recorded")
            return
        if not any(os.path.isfile(os.path.join(os.path.dirname(g), STATUS_CMD)) for g in c["goals"]):
            return
        since = time.time() - (c.get("status_t") or 0)
        if since < SETTLED_MIN:
            log("INFO", sid, "stop", "settled-too-soon", since_s=int(since), min_s=SETTLED_MIN, route="the last status is under {} min old: nothing recorded".format(SETTLED_MIN // 60))
            return
        c["status_pending"] = time.time()
        save_cache(sid, c)
    log("INFO", sid, "stop", "settled", route="status recorded; the next prompt or tool call injects it")


def cmd_user_prompt_submit(d):
    """The status when one is due (a pending settled status, or the timer), as additionalContext alongside the prompt."""
    sid = d.get("session_id")
    if not sid:
        return
    with Lock(sid):
        c = load_cache(sid)
        if not c or not c.get("goals"):
            return
        r = due_status(c, sid, d.get("cwd"))
        save_cache(sid, c)
    if r:
        emit("UserPromptSubmit", r[1], sid)
        log("INFO", sid, "inject", "injected", reason="status " + r[0], hook="UserPromptSubmit", bytes=len(r[1].encode()),
            route="the status went into the model's context only, alongside the prompt")


HANDLERS = {"UserPromptSubmit": cmd_user_prompt_submit, "PostToolUse": cmd_post_tool_use, "SessionStart": cmd_session_start, "SessionEnd": cmd_session_end, "Stop": cmd_stop}


def hook_main():
    sid = None
    raw = sys.stdin.buffer.read()
    try:
        log_event_shape(raw)
    except Exception as e:
        sys.stderr.write("focus: WARNING event shape not logged: {}: {}\n".format(type(e).__name__, e))
    try:
        if unbound_event(raw):
            return 0
    except Exception:       # the fast path only skips work; on any doubt the full path decides
        pass
    heavy()
    try:
        d = json.loads(raw.decode("utf-8", "replace"))
        sid = d.get("session_id")
        if d.get("agent_id"):
            return 0
        h = HANDLERS.get(d.get("hook_event_name"))
        if h is None:
            log("ERROR", sid, str(d.get("hook_event_name")), "unhandled-event")
            return 0
        h(d)
    except Exception as e:     # a hook must never break the session: log with the route and let it continue
        log("ERROR", sid, "hook", "fault", err="{}: {}".format(type(e).__name__, e))
        sys.stderr.write("focus: WARNING {}: {}\n".format(type(e).__name__, e))
    return 0


# ---------------------------------------------------------------- CLI
def cli_owner(sid):
    t = find_transcript(sid)
    if not t:
        sys.stderr.write("focus: no transcript of session {!r} under ~/.claude/projects\n".format(sid))
        return 1
    with open(t, "rb") as fh:
        for n, line in enumerate(fh, 1):
            o = parse(line)
            txt = owner_text(o) if o else None
            if txt:
                sys.stdout.write("--- line {} {}\n{}\n".format(n, (o.get("timestamp") or "")[:19], txt))
    return 0


def cli_show(args):
    try:
        names = sorted(n for n in os.listdir(cache_dir()) if not n.endswith(".lock") and ".tmp" not in n)
    except OSError:
        names = []
    for n in names:
        if args and not n.startswith(args[0]):
            continue
        c = load_cache(n)
        if c is None:
            continue
        sys.stdout.write("{} pid={} live={} c_last={} goals={}\n".format(n, c.get("pid"), live(c.get("pid"), c.get("tau")), c.get("c_last"), c["goals"]))
    return 0


def split_sentences(s):
    """sentences as the owner typed them: split at . ? ! followed by a space or the end; `...` is inside a sentence, never an end;
    a line that is only a list marker (a number and one word) is not a sentence"""
    s = "\n".join(ln for ln in s.split("\n") if not re.match(r"^\s*\d+[.)]?\s+\S+\s*$", ln))
    out, cur, i = [], 0, 0
    while i < len(s):
        c = s[i]
        if c == ".":
            j = i
            while j < len(s) and s[j] == ".":
                j += 1
            if j - i == 1 and (j == len(s) or s[j].isspace()):
                out.append(s[cur:j].strip())
                cur = j
            i = j
            continue
        if c in "?!" and (i + 1 == len(s) or s[i + 1].isspace()):
            out.append(s[cur:i + 1].strip())
            cur = i + 1
        i += 1
    if s[cur:].strip():
        out.append(s[cur:].strip())
    return [" ".join(x.split()) for x in out if x]


QUOTE_USAGE = "usage: focus.py quote SESSION LINE [--sentences A-B[,C]] [--from WORDS] [--ruling \"from=>to\"]...\n"


def cli_quote(args):
    """print one FOCUS.md bullet: the owner's words of a transcript line, corrected by textfix in memory. The raw words are never
    written to a file or a log; the bullet carries the corrected text, the line and the local day of its timestamp."""
    import subprocess
    pos, sentences, frm, rulings, i = [], None, None, [], 0
    while i < len(args):
        a = args[i]
        if a in ("--sentences", "--from", "--ruling") and i + 1 < len(args):
            if a == "--sentences":
                sentences = args[i + 1]
            elif a == "--from":
                frm = args[i + 1]
            else:
                rulings.append(args[i + 1])
            i += 2
        elif a.startswith("-"):
            sys.stderr.write("focus: quote: unrecognised option {!r}\n{}".format(a, QUOTE_USAGE))
            return 64
        else:
            pos.append(a)
            i += 1
    if len(pos) != 2 or not pos[1].isdigit():
        sys.stderr.write(QUOTE_USAGE)
        return 64
    sess, n = pos[0], int(pos[1])
    groups = []
    if sentences is not None:
        for part in sentences.split(","):
            m = re.match(r"^(\d+)(?:-(\d+))?$", part)
            if not m or int(m.group(1)) < 1 or int(m.group(2) or m.group(1)) < int(m.group(1)):
                sys.stderr.write("focus: quote: --sentences wants N, A-B or a comma list of them, not {!r}\n{}".format(sentences, QUOTE_USAGE))
                return 64
            groups.append((int(m.group(1)), int(m.group(2) or m.group(1))))
    rl = []
    for r in rulings:
        if "=>" not in r or not r.split("=>", 1)[0]:
            sys.stderr.write("focus: quote: --ruling wants \"from=>to\", not {!r}\n{}".format(r, QUOTE_USAGE))
            return 64
        rl.append(tuple(r.split("=>", 1)))
    tr = find_transcript(sess)
    if not tr:
        sys.stderr.write("focus: quote: no transcript of session {!r} under ~/.claude/projects\n".format(sess))
        log("ERROR", "-", "cli-quote", "no-transcript", transcript=sess, route="nothing printed")
        return 1
    obj = None
    with open(tr, "rb") as fh:
        for k, line in enumerate(fh, 1):
            if k == n:
                obj = parse(line)
                break
    txt = owner_text(obj) if obj else None
    if not txt:
        sys.stderr.write("focus: quote: line {} of transcript {} is not an owner message (the lines `focus.py owner` prints)\n".format(n, sess))
        log("ERROR", "-", "cli-quote", "not-an-owner-message", transcript=sess, line=n, route="nothing printed")
        return 1
    ts = obj.get("timestamp")
    if not ts:
        sys.stderr.write("focus: quote: line {} of transcript {} has no timestamp, so no date can be stated\n".format(n, sess))
        log("ERROR", "-", "cli-quote", "no-timestamp", transcript=sess, line=n, route="nothing printed")
        return 1
    ss = split_sentences(txt)
    if not groups:
        groups = [(1, len(ss))]
    picked = []
    for a_, b_ in groups:
        if b_ > len(ss):
            sys.stderr.write("focus: quote: line {} has {} sentence(s), not {}\n".format(n, len(ss), b_))
            log("ERROR", "-", "cli-quote", "sentence-out-of-range", transcript=sess, line=n, have=len(ss), want=b_, route="nothing printed")
            return 1
        picked.append(" ".join(ss[a_ - 1:b_]))
    if frm is not None:
        k = picked[0].find(frm)
        if k < 0:
            sys.stderr.write("focus: quote: --from words {!r} are not in the first selected fragment\n".format(frm))
            log("ERROR", "-", "cli-quote", "from-not-found", transcript=sess, line=n, route="nothing printed")
            return 1
        picked[0] = picked[0][k:]
    raw = " ... ".join(picked)
    tool = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "tools", "textfix.py")
    try:
        r = subprocess.run([sys.executable, tool, "prose"], input=raw, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        sys.stderr.write("focus: quote: textfix could not run ({}); nothing printed, the words are never recorded uncorrected\n".format(type(e).__name__))
        log("ERROR", "-", "cli-quote", "textfix-failed", transcript=sess, line=n, err=type(e).__name__, route="nothing printed")
        return 1
    if r.returncode != 0:
        sys.stderr.write("focus: quote: textfix prose exited {}; nothing printed\n".format(r.returncode))
        log("ERROR", "-", "cli-quote", "textfix-failed", transcript=sess, line=n, rc=r.returncode, route="nothing printed")
        return 1
    out = r.stdout
    for ln in r.stderr.splitlines():
        sys.stderr.write(ln + "\n")
    for a_, b_ in rl:
        if a_ not in out:
            sys.stderr.write("focus: quote: ruling {!r} is not in the corrected text; nothing printed\n".format(a_ + "=>" + b_))
            log("ERROR", "-", "cli-quote", "ruling-not-found", transcript=sess, line=n, route="nothing printed")
            return 1
        out = out.replace(a_, b_, 1)
        sys.stderr.write("focus: quote: ruling (the supervisor's, not textfix's) {}=>{}\n".format(a_, b_))
    # the printed bullet must pass `check` by construction: verify it against the raw line with the same matcher, and write into the source
    # group only the rulings the match uses (a ruling it does not use would be refused as stale)
    raw_src, _why = source_text("transcript {} line {}".format(sess, n), None)
    used, bad = set(), []
    for fr in fragments(out):
        good, fx = match_fragment(fr, raw_src or "", rl)
        if not good:
            bad.append(fr[:80])
        used |= {(x[0], x[1]) for x in fx if len(x) == 3}
    if bad:
        sys.stderr.write("focus: quote: nothing printed: `check` would refuse this text, which is not the line's words with corrections only "
                         "(a negation, a number or a function word of another group needs a --ruling \"from=>to\" naming the owner's own words): {!r}\n".format(bad[0]))
        log("ERROR", "-", "cli-quote", "check-would-refuse", transcript=sess, line=n, fragments=len(bad), route="nothing printed")
        return 1
    for a_, b_ in rl:
        if (a_, b_) not in used:
            sys.stderr.write("focus: quote: ruling {}=>{} is not needed (the text matches without it), so it is not written into the source group\n".format(a_, b_))
    tail = "".join("; ruling: {}=>{}".format(a_, b_) for a_, b_ in rl if (a_, b_) in used)
    if "textfix prose: lt" not in r.stderr:
        sys.stderr.write("focus: quote: read the quote through once: a real-word slip (a wrong word that is a real word) is not detected without a "
                         "LanguageTool backend; apply it with --ruling\n")
    sys.stdout.write('- "{}" (transcript {} line {}, {}{})\n'.format(out.strip(), sess, n, local_day(ts), tail))
    log("INFO", "-", "cli-quote", "printed", transcript=sess, line=n, groups=len(groups), rulings=len(rl), corrections=len(r.stderr.splitlines()))
    return 0


def main():
    a = sys.argv[1:]
    if not a:
        return hook_main()
    heavy()
    if a in (["-h"], ["--help"]):
        sys.stdout.write(HELP)
        return 0
    cmd, rest = a[0], a[1:]
    if cmd == "quote":
        return cli_quote(rest)
    if any(x.startswith("-") for x in rest):
        sys.stderr.write("focus: unrecognised option in {!r}\n{}".format(a, HELP))
        return 64
    if cmd == "bind" and rest:
        paths = [os.path.abspath(os.path.expanduser(p)) for p in rest]
        for p in paths:
            if os.path.basename(p) != "GOAL.md" or not os.path.isfile(p):
                sys.stderr.write("focus: refused, {} is not an existing GOAL.md\n".format(p))
                log("ERROR", "-", "cli-bind", "not-a-goal-file", path=p)
                return 1
        for p in paths:
            fp = focus_beside(p)
            if fp is None:
                sys.stderr.write("focus: bind refused, {} has no FOCUS.md beside it: the reprint carries only a FOCUS.md of the owner's words. "
                                 "Write one with `focus.py quote <session> <line>` (one bullet per call), then `focus.py check` it.\n".format(p))
                log("ERROR", "-", "cli-bind", "no-focus", goal=p, route="nothing bound")
                return 1
            probs = check_focus(fp)
            if probs:
                for pr in probs:
                    sys.stderr.write("focus: bind refused, {} fails check: {}\n".format(fp, pr))
                log("ERROR", "-", "cli-bind", "focus-fails-check", goal=p, focus=fp, problems=len(probs), first=probs[0], route="nothing bound")
                return 1
        n = len(reprint_text(paths, "bound this session"))
        if n > MAX_INJECT:
            sys.stderr.write("focus: refused, the reprint of these {} goal files is {} characters; the platform moves an additionalContext "
                             "over 10,000 to a file (limit {}). Bind fewer, or shorten them.\n".format(len(paths), n, MAX_INJECT))
            log("ERROR", "-", "cli-bind", "reprint-over-limit", goals=paths, chars=n, limit=MAX_INJECT)
            return 1
        sys.stdout.write("{}{}\n".format(BIND_HEAD, len(paths)))
        for p in paths:
            sys.stdout.write("{}{}\n".format(BOUND, p))
        for p in paths:
            sys.stdout.write("focus: {}\n".format(focus_beside(p)))
        return 0
    if cmd == "unbind" and not rest:
        sys.stdout.write(UNBOUND_LINE + "\n")
        return 0
    if cmd == "show" and len(rest) <= 1:
        return cli_show(rest)
    if cmd == "owner" and len(rest) == 1:
        return cli_owner(rest[0])
    if cmd == "check" and len(rest) == 1:
        if is_focus(rest[0]):
            probs, fixes = check_focus_full(rest[0])
        else:
            probs, fixes = check_goal_full(rest[0])
            fp = focus_beside(rest[0])
            probs += ["{}: {}".format(fp, x) for x in check_focus(fp)] if fp else []
        for p in probs:
            sys.stderr.write("focus: check refused: {}\n".format(p))
        if probs:
            log("ERROR", "-", "cli-check", "refused", goal=os.path.abspath(rest[0]), problems=len(probs), first=probs[0])
            return 1
        with open(rest[0], encoding="utf-8") as fh:
            nq = len(focus_bullets(fh.read())[0]) if is_focus(rest[0]) else len((lambda t: words(t)[0] + words(t, FULL_H)[0])(fh.read()))
        corr = [x for x in fixes if not x[3]]
        rul = [x for x in fixes if x[3]]
        sys.stdout.write("ok: {} quotes in their sources, {} corrections{}{}\n".format(
            nq, len(corr), ": " + "; ".join("{}: {} -> {}".format(sr, a or "(none)", b or "(none)") for sr, a, b, _ in corr) if corr else "",
            "; {} rulings: ".format(len(rul)) + "; ".join("{}: {}=>{}".format(sr, a, b) for sr, a, b, _ in rul) if rul else ""))
        return 0
    if cmd == "prune" and not rest:
        sys.stdout.write("pruned {}\n".format(len(prune())))
        return 0
    sys.stderr.write("focus: unrecognised arguments {!r}\n{}".format(a, HELP))
    return 64


if __name__ == "__main__":
    sys.exit(main())
