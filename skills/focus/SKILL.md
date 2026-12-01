---
name: focus
description: Read when the owner says "load focus" or "/focus", or a kickoff says "Load the focus skill on <path>" (a GOAL.md) — to write, check and bind a thread's FOCUS.md (the owner's own words, newest direction first) so it is injected into your context (never your reply) at the bind, every 80k tokens of context and after each compaction, per session, with the skills that need refreshing; also before editing any GOAL.md or FOCUS.md.
---

# Focus: the owner's focus, injected per session

Two files, two subjects, in a thread's folder (owner 2026-11-27, rulings recorded below):

- **The goal (`GOAL.md`) is the full plan.** The owner's words with their sources, the checks, the working notes. The auditor reads it;
  it is never injected.
- **The focus (`FOCUS.md`) is the concentration.** The owner's own words, selected and ordered, newest direction first (`## Foundation`,
  then `## Support`). `hooks/focus.py` (installed as `~/.claude/focus.py`) injects it, and only it, into the model's context. The owner does not
  want it in the reply (2026-11-29: only the focus is pushed to the front, plus any skill that needs refreshing), so the model keeps it
  in view and does not print it.

A supervisor under load drifts off the owner's direction; the focus is what keeps it from dropping the ball. A goal with no FOCUS.md cannot be
bound: `bind` refuses, binding nothing, and says how to write one.

## The owner's rulings (quoted through `focus.py quote`, never by hand)

- "You're right in concept, but you should be printing the focus NOT the goal every 80k... and the focus should always be updated to reflect my latest strategic guidance with a tight reaggregation (non-redundant) of prior guidance. Goal is complete. Focus keeps you from dropping the ball" (transcript a4bd2af5 line 15882, 2026-11-27)
- "The hook is wrong then. The hook is focus, and focus is the concentration not the full plan (goal). The focus (and goal) should be derived as closely as possible to my words in every case with careful semantic consolidation rather than rewriting. Generally my most recent guidance concentrates on areas of priority and drift so typically newer is the foundation and older is support. If AUR needs updating then you can create a delegate to propose a refinement" (transcript a4bd2af5 line 16833, 2026-11-27)
- "go with A" (transcript a4bd2af5 line 17120, 2026-11-27)
- "If, after examining for a self evident resolution of the divergence the answer that reconciles with the focus and plan are NOT tracking then you automatically audit on against the local part of the plan, and if that doesn't work you audit against the big picture plan. You never continue against a plan that isn't reconciling, but you do fix the divergence by understanding why it isn't reconciling." (transcript f5ae3270-330e-40a6-a4e9-fbc692a4f8fe line 61600, 2026-11-30)
- "Consider the nature of the thinking and focus skills. Thinking mathematically predicts, models, recursively explores why and provides resolution with a testable prediction in turn. Focus says check your context/progress and asks if the current actions are tracking to plan (which in turn involves thinking and other skills)." (transcript f5ae3270-330e-40a6-a4e9-fbc692a4f8fe line 61655, 2026-11-30; ruling: term=>in turn)

## FOCUS.md grammar

```
# Focus: <thread>

Status: drafted by the supervisor ... (or: approved <date>)

## Method

- "<the owner's words, corrected>" (<source>, <YYYY-MM-DD>)

## Status

- "<the owner's words, corrected>" (<source>, <YYYY-MM-DD>)

## Foundation

- "<the owner's words, corrected>" (<source>, <YYYY-MM-DD>)

## Support

- "<the owner's words, corrected>" (<source>, <YYYY-MM-DD>)
```

- Method holds the owner's statements of how the work is done; it is never trimmed for newer direction, and a bullet leaves it only when the owner
  replaces the method.
- Status is the owner's short description of what the generated status reports; it is optional, pinned like Method (never trimmed for newer
  direction, exempt from the newest-first rule against Foundation and Support), and its bullets run newest first.
- An optional `## Method`, an optional `## Status`, then `## Foundation`, then `## Support`, each newest first. The newest direction is the foundation, older direction is support. `check` enforces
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
- The injection must stay under 9,800 characters: the platform moves a longer `additionalContext` to a file. `check` enforces it for the focus; the skills share what is left (below).
- **Keeping it current.** Each injection carries a status line, never a block: `FOCUS-STATUS: N owner message(s) since line L ...`, the owner messages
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

<names the auditor's card: briefs/AUDITOR.md; goal-gate reads this section, the injection leaves it out>

## Working notes

<drafted text: criteria, model, plan; a status line first: proposed, or approved by the owner on a date. Last section.>
```

- `## The owner's words` is ONE paragraph of fragments, each `"<verbatim>" (<source>, <date>)`, separated by spaces, or (older form, still valid)
  a list of `- "<verbatim>" (<source>, <date>)` bullets. Never both: a mixed section is refused, and so is any paragraph text outside a fragment
  (the refusal names it).
- The paragraph is for the drift points: the few words the model must have in view every 80k tokens. The optional
  `## The owner's words, in full` (after the words, before Checks; bullet form only) is the auditor's reference: `check` verifies it, the injection
  leaves it out.
- A source group's date is verified: for a transcript source it must be the local day of the cited line's timestamp (a path source is not date-checked).
- A source is `<repo-relative path>:<line>` (or `:<a>-<b>`) or `transcript <session-id prefix> line <N>` (or `lines <a>-<b>`); never an absolute path.
- A quote is the owner's words with spelling and grammar corrected (a typo is never recorded; an ambiguity is asked about). `check` accepts a fragment found
  verbatim (whitespace may differ), or with corrections only: a spelling fix, an inflection, a function word added, dropped or changed (a, an, the; is, it),
  a capital or apostrophe, a split or join, at most half the fragment's words (at least one). It lists each accepted correction in its `ok:` line.
  It refuses a changed negation or number, a content word replaced by a different word, and words not in the source, naming the fragment.
  `...` inside a quote skips text between two fragments.
- Take quotes from the raw message, never from a summary, a recap or a supervisor's paraphrase.
- The goal is never injected. `check GOAL.md` also checks the FOCUS.md beside it.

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
   Select its words by the same rule (the owner's own, taken from the raw message). It is not injected.
5. `~/.claude/focus.py bind <path to GOAL.md>`. It refuses a path that is not an existing GOAL.md, a goal with no FOCUS.md beside it, and a FOCUS.md
   that fails `check` (an old-format one is named as such); otherwise it prints `focus: bind <N>`, one `bound: <absolute path>` line per goal and
   one `focus: <FOCUS.md path>` line each. The hook reads those lines from the call's output and injects at once, so the binding is what the
   CLI resolved (a `cd`, a relative path and a refusal included). `focus.py unbind` prints `focus: unbound` and ends it. Binding is
   explicit: reading a GOAL.md or FOCUS.md binds nothing.
   It also refuses, binding nothing, when the focuses named together inject over 9,800 characters; `check` bounds one alone.

## What happens after the bind

- **Injection.** On the bind, after each of this session's own compactions, and each time the context has grown 80,000 tokens since the last
  injection, the hook puts into the model's context: the FOCUS.md; a `FOCUS-STATUS:` line saying how many owner messages came after the newest
  line the focus cites; up to three short lines: keep it in view and do not print it, and the divergence ladder (below); and the skills that need refreshing. Do not print the focus,
  quote it or copy it into a reply. Nothing sends a reply back for it: the Stop hook does nothing. The goal is never sent.
- **A generated status on a timer.** A goal folder may hold `STATUS.cmd`, one command line run (no shell) from the repository root. The hook
  runs it and injects its output with each injection above, and alone at the next tool call or prompt once 30 minutes have passed since the last status
  injection. A non-zero exit, a timeout (20 s) or an unrunnable command injects one line naming the command and why, never nothing; output that
  does not fit the 9,800-character budget becomes a pointer line. Every run is a `status` line in focus.log (reason, bytes, ms).
- **Where the status output goes.** When the FOCUS.md has a `## Status` section, the STATUS.cmd output is spliced in right after that section, under a line
  `STATUS-OUTPUT (generated <time>):`, wherever the focus is injected; without the section the behavior is the one above. The 9,800-character budget covers both.
- **The timer.** 30 minutes after the last status, at the next tool call or the next prompt (UserPromptSubmit), whichever comes first, so an idle main thread
  gets its status at the next prompt. The run's rule in focus.log is `timer`.
- **The settled trigger.** The main thread has settled when its Stop event (never a subagent's) arrives with no agent in the Stop input's `background_tasks`.
  The Stop only RECORDS a pending status (`status_pending` in the cache) and prints nothing; the next UserPromptSubmit or tool call injects it, rule `settled`.
  Why not inject at the Stop: the hooks reference, "Stop decision control", says `hookSpecificOutput.additionalContext` on Stop is "Non-error feedback for Claude.
  The conversation continues so Claude can act on it", the same as `decision: "block"`, which would make the model continue on its own. The Stop input documents
  `background_tasks` as letting hooks "distinguish 'session is done' from 'session is paused waiting for background work'"; a Stop without that field records nothing. A settled Stop within 10 minutes of the last status (any rule) records nothing, so a burst of short turns yields one status.
- **Skills that need refreshing.** A skill the session invoked (a Skill tool call in its transcript) is stale when its last load lies before
  the session's last compaction or more than 80,000 tokens back (a refresh by this hook counts as a load). Each stale skill's body
  (`SKILL.md`, found in the repo's `.claude/skills` then the user's) is injected while the whole stays under 9,800 characters; a skill
  that does not fit, or has no file there, gets one line instead: `re-read the <name> skill: <path>`.
- **After a compaction.** SessionStart(compact) also runs when a delegate compacts, under the supervisor's session id, so it only records a
  claim. The injection arrives at this session's next tool call, and only when the session's own transcript holds a compaction boundary after
  the claim (a Stop settles nothing, so a claim with no tool since waits for the next tool call). A delegate's compaction injects
  nothing and leaves the 80k cadence counting from the supervisor's own last injection. A bind or unbind as the next event settles the claim.
- **Isolation.** The binding belongs to the session. Two sessions on two goals each see only their own; two on one goal both see it.
- **Truth and cache.** The binding is what the CLI reported in the newest successful `focus.py bind|unbind` Bash call in the session's
  transcript, so it survives a compaction and a resume. The cache `${XDG_STATE_HOME:-~/.local/state}/aur/focus/<session>` can be deleted at any time and is rebuilt.
  A cache whose `claude` process is gone (pid missing or its start time changed) is pruned at the next SessionStart; the GOAL.md and FOCUS.md never are.
- **Log.** `${XDG_STATE_HOME:-~/.local/state}/aur/focus.log`: one line per bind, injection, prune and fault, with the values compared; an `inject` line names the reason, the bytes, the skills refreshed and the pointer lines.

## Tracking to plan: the divergence ladder

The focus skill checks context and progress and asks whether the current actions track the plan. The thinking skill is what it calls to
understand a divergence: it models the work in symbols, predicts, asks why recursively, and resolves with a new testable prediction.

On a divergence, a missed prediction included, climb in this order:

1. Look for a self-evident resolution that reconciles with the focus and the plan.
2. If there is none, audit against the local part of the plan (the active brief).
3. If that does not reconcile, audit against the overall plan (the GOAL.md).

Never continue against a plan that does not reconcile. Fix the divergence by understanding why (the thinking skill), then go on.

A pause to ask the owner, such as the three-miss rule, comes only after this ladder has run. It carries the chain and each audit's result,
never a choice whose only legitimate answer is already known.

## Handoff line

When a session ends with a thread that has a GOAL.md and its FOCUS.md, its kickoff starts: `Load the focus skill on <absolute path of GOAL.md>.` (the skill binds the GOAL.md; the injection is the FOCUS.md beside it).

## Gate

`goal-gate` blocks a spawn when the newest auditor verdict is older than the newest commit on the brief's `Lab:` branch or the newest commit
on HEAD touching the GOAL.md's own folder (a commit elsewhere does not stale it). The auditor's card is `templates/goal-auditor.md`.
