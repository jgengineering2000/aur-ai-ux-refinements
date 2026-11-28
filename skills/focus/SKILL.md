---
name: focus
description: Read when the owner says "load focus" or "/focus", or a kickoff says "Load the focus skill on <path>" (a GOAL.md) — to write, check and bind a thread's goal file so the owner's own words are reprinted in your reply every 80k tokens of context and after each compaction, per session, and read back by a Stop hook; also before editing any GOAL.md.
---

# Focus: the owner's goal words, reprinted per session

A supervisor under load drifts off the goal. The goal is a file, `GOAL.md`, in the thread's folder, holding the owner's own words with their
sources. `hooks/focus.py` (installed as `~/.claude/focus.py`) reprints it to the model and makes the model put it in its reply, where the
owner reads it. A hook's `systemMessage` does not show in the VS Code panel (measured 2026-11-12), so the reply is the one surface.

## The GOAL.md grammar (defined here, once)

```
# Goal: <thread>

## The owner's words

"<verbatim>" (<source>, <YYYY-MM-DD>) "<verbatim>" (<source>, <YYYY-MM-DD>) ...

## The owner's words, in full

- "<verbatim text>" (<source>, <YYYY-MM-DD>)

## Checks

<names the auditor's card: briefs/AUDITOR.md; goal-gate reads this section, the reprint leaves it out>

## Working notes

<drafted text: criteria, model, plan; a status line first: proposed, or approved by the owner on a date. Last section.>
```

- `## The owner's words` is ONE paragraph of fragments, each `"<verbatim>" (<source>, <date>)`, separated by spaces, or (older form, still valid)
  a list of `- "<verbatim>" (<source>, <date>)` bullets. Never both: a mixed section is refused, and so is any paragraph text outside a fragment
  (the refusal names it).
- The paragraph is for the drift points: the few words the model must have in front of it every 80k tokens. The optional
  `## The owner's words, in full` (after the words, before Checks; bullet form only) is the auditor's reference: `check` verifies it, the reprint
  leaves it out, and the Stop hook does not ask for it.
- A source is `<repo-relative path>:<line>` (or `:<a>-<b>`) or `transcript <session-id prefix> line <N>` (or `lines <a>-<b>`); never an absolute path.
- A quote is the owner's words with spelling and grammar corrected (a typo is never recorded; an ambiguity is asked about). `check` accepts a fragment found
  verbatim (whitespace may differ), or with corrections only: a spelling fix, an inflection, a function word added, dropped or changed (a, an, the; is, it),
  a capital or apostrophe, a split or join, at most half the fragment's words (at least one). It lists each accepted correction in its `ok:` line.
  It refuses a changed negation or number, a content word replaced by a different word, and words not in the source, naming the fragment.
  `...` inside a quote skips text between two fragments.
- Take quotes from the raw message, never from a summary, a recap or a supervisor's paraphrase.
- The reprint (the file minus the Checks and full-list sections) must stay under 9,800 characters: the platform moves a longer `additionalContext` to a file. `check` enforces it.

## FOCUS.md: the owner's latest direction (owner ruling 2026-11-27, transcript a4bd2af5 line 15882; stated here in our words, not quoted)

The owner's ruling: the reprint every 80k tokens carries the focus, not the goal. The goal is the complete target and stays in GOAL.md.
The focus is the owner's latest strategic direction plus a tight, non-redundant re-aggregation of the earlier direction, so the
supervisor does not drop the ball between directions.

- **What it is for.** GOAL.md = the complete target. FOCUS.md = the owner's latest direction first, then the earlier direction restated
  tightly, one idea once. It is a restatement, so its words are not checked against the sources; only that each source is an owner message.
- **Who writes it.** The supervisor, beside the GOAL.md, rewritten at each new strategic direction from the owner. Its `Status:` paragraph
  says `drafted` (by the supervisor, wording not yet approved) until the owner approves it, then `approved <date>`.
- **Grammar.** `# Focus: <thread>`; a `Status: drafted ...` or `Status: approved ...` paragraph; then `## ` sections of bullets (a paragraph counts as one bullet). Every
  bullet ends with a source group: `(transcript <session prefix> line N)` or `lines N, M, ...`; several transcripts are separated by `; `.
  Every cited line must be an owner message in that transcript (the lines `focus.py owner <session>` prints). The reprint must stay under
  9,800 characters. `focus.py check FOCUS.md` verifies it; `check GOAL.md` also checks a FOCUS.md beside it.
- **What the reprint now carries.** When a bound GOAL.md has a FOCUS.md beside it, every reprint (on bind, after the session's own
  compaction, each 80k tokens) carries the FOCUS.md in place of the goal, read fresh each time, and the link line is FOCUS.md's path.
  A FOCUS.md edited since the session's last reprint (by hash) is reprinted at the next tool call. The Stop hook reads back every bullet
  (whitespace may differ). Without a FOCUS.md, nothing changes. `bind` prints a `focus: <path>` line after the bound lines and refuses,
  binding nothing, when the FOCUS.md fails `check`. Each reprint's `focus.log` line names `source=FOCUS.md` or
  `source=GOAL.md (no FOCUS.md beside it)`.

## Procedure

1. Run `~/.claude/focus.py owner <session-id>` for the session where the owner spoke. It prints what the owner typed (no tool results, hook text,
   compact summaries, peer hand-backs or pasted blocks) under `--- line <N>` headers; those N are the transcript line numbers a source cites.
2. Select the high-level lines: the goal, the criteria, the rulings. Copy the few that name the drift points verbatim into the `## The owner's words`
   paragraph, each with its source and date; put the complete list in `## The owner's words, in full`.
   Put drafted text (criteria, model, plan) under `## Working notes` only, with its status line. The section is labeled by status, never by
   author, because the vision is the owner's and the AI is the tool that realizes it.
3. `~/.claude/focus.py check <path>`. It refuses a paraphrase, a wrong line, a missing source and a missing or misordered section, naming the
   fragment and source. Fix the file, never the check.
4. `~/.claude/focus.py bind <path>`. It refuses a path that is not an existing GOAL.md; otherwise it prints `focus: bind <N>` and one
   `bound: <absolute path>` line per goal. The hook reads those lines from the call's output and reprints at once, so the binding is what the
   CLI resolved (a `cd`, a relative path and a refusal included). `focus.py unbind` prints `focus: unbound` and ends it. Binding is
   explicit: reading a GOAL.md binds nothing.
   It also refuses, binding nothing, when the goals named together reprint over 9,800 characters; `check` bounds one goal alone.

## What happens after the bind

- **Reprint.** On the bind, after each of this session's own compactions, and each time the context has grown 80,000 tokens since the last
  reprint, the hook sends the model the goal text with one instruction: put it verbatim in this turn's reply, before your decisions, ending
  with the goal's absolute path as a link. Do exactly that.
- **After a compaction.** SessionStart(compact) also runs when a delegate compacts, under the supervisor's session id, so it only records a
  claim. The reprint arrives at this session's next tool call (as context) or, if no tool runs first, at the next stop (sent back once with
  the reprint), and only when the session's own transcript holds a compaction boundary after the claim. A delegate's compaction reprints
  nothing and leaves the 80k cadence counting from the supervisor's own last reprint. A bind or unbind as the next event settles the claim.
- **Read-back.** When you stop, the Stop hook checks that every fragment (or bullet quote) of each reprint since the last Stop is in your reply after it (the quotes
  as reprinted, not as the file reads now). If not, it sends you back once, naming the missing quote. Put the block in and stop again. A
  second failure is logged as ERROR and let through.
- **Isolation.** The binding belongs to the session. Two sessions on two goals each see only their own; two on one goal both see it.
- **Truth and cache.** The binding is what the CLI reported in the newest successful `focus.py bind|unbind` Bash call in the session's
  transcript, so it survives a compaction and a resume. The cache `${XDG_STATE_HOME:-~/.local/state}/aur/focus/<session>` can be deleted at any time and is rebuilt.
  A cache whose `claude` process is gone (pid missing or its start time changed) is pruned at the next SessionStart; the GOAL.md never is.
- **Log.** `${XDG_STATE_HOME:-~/.local/state}/aur/focus.log`: one line per bind, reprint, block, prune and fault, with the values compared.

## Handoff line

When a session ends with a thread that has a GOAL.md, its kickoff starts: `Load the focus skill on <absolute path of GOAL.md>.`

## Gate

`goal-gate` blocks a spawn when the newest auditor verdict is older than the newest commit on the brief's `Lab:` branch or the newest commit
on HEAD touching the GOAL.md's own folder (a commit elsewhere does not stale it). The auditor's card is `templates/goal-auditor.md`.
