---
name: focus
description: Read when the owner says "load focus" or "/focus", or a kickoff says "Load the focus skill on <path>" (a GOAL.md) — to write, check and bind a thread's FOCUS.md (the owner's own words, newest direction first) so it is reprinted in your reply every 80k tokens of context and after each compaction, per session, and read back by a Stop hook; also before editing any GOAL.md or FOCUS.md.
---

# Focus: the owner's focus, reprinted per session

Two files, two subjects, in a thread's folder (owner 2026-11-27, rulings recorded below):

- **The goal (`GOAL.md`) is the full plan.** The owner's words with their sources, the checks, the working notes. The auditor reads it;
  it is never reprinted.
- **The focus (`FOCUS.md`) is the concentration.** The owner's own words, selected and ordered, newest direction first (`## Foundation`,
  then `## Support`). `hooks/focus.py` (installed as `~/.claude/focus.py`) reprints it, and only it, to the model and makes the model put it in
  its reply, where the owner reads it. A hook's `systemMessage` does not show in the VS Code panel (measured 2026-11-12), so the reply
  is the one surface.

A supervisor under load drifts off the owner's direction; the focus is what keeps it from dropping the ball. A goal with no FOCUS.md cannot be
bound: `bind` refuses, binding nothing, and says how to write one.

## The owner's rulings (quoted through `focus.py quote`, never by hand)

- "You're right in concept, but you should be printing the focus NOT the goal every 80k... and the focus should always be updated to reflect my latest strategic guidance with a tight reaggregation (non-redundant) of prior guidance. Goal is complete. Focus keeps you from dropping the ball" (transcript a4bd2af5 line 15882, 2026-11-27)
- "The hook is wrong then. The hook is focus, and focus is the concentration not the full plan (goal). The focus (and goal) should be derived as closely as possible to my words in every case with careful semantic consolidation rather than rewriting. Generally my most recent guidance concentrates on areas of priority and drift so typically newer is the foundation and older is support. If AUR needs updating then you can create a delegate to propose a refinement" (transcript a4bd2af5 line 16833, 2026-11-27)
- "go with A" (transcript a4bd2af5 line 17120, 2026-11-27)

## FOCUS.md grammar

```
# Focus: <thread>

Status: drafted by the supervisor ... (or: approved <date>)

## Foundation

- "<the owner's words, corrected>" (<source>, <YYYY-MM-DD>)

## Support

- "<the owner's words, corrected>" (<source>, <YYYY-MM-DD>)
```

- Exactly `## Foundation`, then `## Support`, each newest first. The newest direction is the foundation, older direction is support. `check` enforces
  the section names and order, the date order inside each section (a transcript line by its timestamp; a path source by its date) and that
  Foundation's newest source is not older than Support's newest. It cannot tell whether a bullet is strategic or whether the selection is the owner's
  intent; the owner approves it (the `Status:` word is the supervisor's claim).
- Besides the heading, one `Status:` paragraph and the `## ` headings, the file holds only bullets. Consolidation is selecting, ordering and joining the
  owner's fragments (`...` skips text), never rewriting.
- A bullet is one quote and one source. The source is `transcript <session-id prefix> line N` (or `lines a-b`) or `<repo-relative path>:<line>`; the
  date is the day of that line in the machine's local time zone, which `check` verifies for a transcript line against its timestamp (a path source
  carries the owner's own date). Every transcript line must be an owner message (the lines `focus.py owner <session>` prints).
- A quote is the owner's words with spelling and grammar corrected, verified exactly as GOAL.md's words are (below).
- **Write bullets with `focus.py quote <session> <line> [--sentences A-B[,C]] [--from WORDS] [--ruling "from=>to"]...`.** It reads the line
  from the transcript, selects the sentences (split at `.`, `?`, `!` as typed; `...` stays inside a sentence; a line that is only a list marker is not
  one), corrects spelling and grammar with textfix in memory (`tools/textfix.py prose`, stdin to stdout) and prints the bullet with the local date. The
  raw words are never written to a file or a log. A slip textfix cannot make (a real-word slip) is a `--ruling`, echoed so the report can list it
  as the supervisor's ruling, not textfix's. Without a LanguageTool backend a real-word slip is not detected, so read the quote through.
- **Rulings, per bullet.** A slip the correction rules refuse (a negation such as "don't" typed for "do", a number, a function word of another
  group) is accepted only where the bullet's source group names that exact pair after the date:
  `(transcript a4bd2af5 line 15613, 2026-11-27; ruling: don't=>do; ruling: There=>The)`. The same syntax is valid in GOAL.md. A ruling is the
  supervisor's reading of the slip by meaning, never textfix's; `check` lists rulings apart from corrections in its `ok:` line and refuses a ruling that
  the bullet's match does not use (stale). A ruling covers only its own pair. `focus.py quote --ruling "from=>to"` (from = the owner's own words) writes
  the rulings it needed into the source group it prints and refuses a text its own `check` would refuse, so its output passes `check` by construction.
- The reprint must stay under 9,800 characters: the platform moves a longer `additionalContext` to a file. `check` enforces it.
- **Keeping it current.** Each reprint carries a status line, never a block: `FOCUS-STATUS: N owner message(s) since line L ...`, the owner messages
  of this session's transcript after the newest line the focus cites from it (every message `focus.py owner` extracts counts; there is no length
  cutoff). Not every message is strategic, so read it as a prompt to ask whether the focus still holds the owner's latest direction.
- An old-format FOCUS.md (a restated paraphrase with no `Status:` line and no quoted bullets) fails `check`, is named as that format, and blocks the bind.

## The GOAL.md grammar (the full plan; defined here, once)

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
- A source group's date is verified: for a transcript source it must be the local day of the cited line's timestamp (a path source is not date-checked).
- A source is `<repo-relative path>:<line>` (or `:<a>-<b>`) or `transcript <session-id prefix> line <N>` (or `lines <a>-<b>`); never an absolute path.
- A quote is the owner's words with spelling and grammar corrected (a typo is never recorded; an ambiguity is asked about). `check` accepts a fragment found
  verbatim (whitespace may differ), or with corrections only: a spelling fix, an inflection, a function word added, dropped or changed (a, an, the; is, it),
  a capital or apostrophe, a split or join, at most half the fragment's words (at least one). It lists each accepted correction in its `ok:` line.
  It refuses a changed negation or number, a content word replaced by a different word, and words not in the source, naming the fragment.
  `...` inside a quote skips text between two fragments.
- Take quotes from the raw message, never from a summary, a recap or a supervisor's paraphrase.
- The goal is never reprinted. `check GOAL.md` also checks the FOCUS.md beside it.

## Procedure

1. Run `~/.claude/focus.py owner <session-id>` for the session where the owner spoke. It prints what the owner typed (no tool results, hook text,
   compact summaries, peer hand-backs or pasted blocks) under `--- line <N>` headers, with each line's timestamp; those N are the transcript line
   numbers a source cites.
2. Select the owner's most recent strategic direction first, then the older direction that supports it. For each fragment run
   `~/.claude/focus.py quote <session> <line> [--sentences ...] [--from ...] [--ruling ...]` and put the bullet it prints under `## Foundation`
   (the newest) or `## Support` (older), each newest first. Never type an owner quote by hand. Write the `Status:` line (drafted by the supervisor,
   until the owner approves the selection, then `approved <date>`).
3. `~/.claude/focus.py check <path>` on the FOCUS.md (and on the GOAL.md, which checks the FOCUS.md beside it). It refuses a paraphrase, a wrong
   line, a wrong date, a missing source, a misordered or misnamed section and prose outside the grammar, naming the fragment and source. Fix the
   file, never the check.
4. The goal (`GOAL.md`) is the full plan: the owner's words with their sources and dates, the checks and the working notes, in the grammar below.
   Select its words by the same rule (the owner's own, taken from the raw message). It is not reprinted.
5. `~/.claude/focus.py bind <path to GOAL.md>`. It refuses a path that is not an existing GOAL.md, a goal with no FOCUS.md beside it, and a FOCUS.md
   that fails `check` (an old-format one is named as such); otherwise it prints `focus: bind <N>`, one `bound: <absolute path>` line per goal and
   one `focus: <FOCUS.md path>` line each. The hook reads those lines from the call's output and reprints at once, so the binding is what the
   CLI resolved (a `cd`, a relative path and a refusal included). `focus.py unbind` prints `focus: unbound` and ends it. Binding is
   explicit: reading a GOAL.md or FOCUS.md binds nothing.
   It also refuses, binding nothing, when the focuses named together reprint over 9,800 characters; `check` bounds one alone.

## What happens after the bind

- **Reprint.** On the bind, after each of this session's own compactions, and each time the context has grown 80,000 tokens since the last
  reprint, the hook sends the model the FOCUS.md with one instruction: put it verbatim in this turn's reply, before your decisions, ending
  with the FOCUS.md's absolute path as a link, and a `FOCUS-STATUS:` line saying how many owner messages came after the newest line the focus cites. Do exactly that. The goal is never sent.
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
  A cache whose `claude` process is gone (pid missing or its start time changed) is pruned at the next SessionStart; the GOAL.md and FOCUS.md never are.
- **Log.** `${XDG_STATE_HOME:-~/.local/state}/aur/focus.log`: one line per bind, reprint, block, prune and fault, with the values compared.

## Handoff line

When a session ends with a thread that has a GOAL.md and its FOCUS.md, its kickoff starts: `Load the focus skill on <absolute path of GOAL.md>.` (the skill binds the GOAL.md; the reprint is the FOCUS.md beside it).

## Gate

`goal-gate` blocks a spawn when the newest auditor verdict is older than the newest commit on the brief's `Lab:` branch or the newest commit
on HEAD touching the GOAL.md's own folder (a commit elsewhere does not stale it). The auditor's card is `templates/goal-auditor.md`.
