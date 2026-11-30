# Proposal: grounding and reconciliation in the thinking skill (2026-11-30)

Status: a proposal only. SKILL.md is not edited and nothing is committed; the owner reviews this.

The owner's ask: "I want to make certain that it covers the grounding elements that would have realigned (the math and the questions
and the reconciliation process). Be certain not just for this particular case."

Method: every miss in the corpus was read and filed by the premise that broke. Each class was then judged on three questions, from
the text of thinking/SKILL.md alone (PROCESS §11 is quoted only where the skill points to it).

Corpus, all of it (paths are relative to the MTI lab `labs/mti-dict`):
- 239 `MISS` / `RECORD miss` lines in `scratch/pass3/**/progress.log`. 12 are mirror copies of loop82's log, so 227 are distinct; about 10 of those match only as "MISSING KIND" or "MISS written" and record no miss.
- 84 GOAL-audit `question-*.md` / `verdict-*.md` files that record a miss (187 lines).
- The skill's 6 "Paid for" entries and PROCESS §11's one.

Below, `closing/` means `scratch/pass3/closing/`, `v-` means `.claude/briefs/single-pass-2026-11-01/GOAL-audit/verdict-2026`, and
`q564` means that directory's `question-564.md`.

## The classes (8)

| # | Class: the premise that broke | Example misses (file:line) |
|---|---|---|
| A | **A hidden variable or identity.** The model fixed a dimension, key space or domain without saying so. | scratch/pass3/fit/composite:22 (a crop has two axes); closing/place87:9 (a self-edge is recursion); closing/enter84:29, :31 and place87:21, :23 (two passes' keys taken for one key space); closing/progress.log:80 (table and dictionary containers are separate id spaces); closing/perf2:247 (one id shared by two groups); closing/meet:171 (siblings, not arms); closing/corpus80:379 (joined on any tag of the field); closing/loop82:12 (lack's domain); closing/pick:11. Skill: the placement rule (`R_θ`, `F`). |
| B | **A changed precondition whose dependents went unlisted.** A change altered or removed something other code, gates or predictions read. | closing/commit_rule_build:59, :66, :85 (the rule removed "a tree holds its derived files"; three landings refused by its readers); closing/value61:42, :61, :95 (the same Composite ImageSize guard reopened in three landings); closing/m65/t4:276 (sources read at import from the previous build); closing/naming98:50; closing/type60:59; closing/walk:12; closing/m65/k1:31; closing/value64:9; closing/formula57:24. Skill: the "copy is stale" trigger (five landing briefs). |
| C | **A prediction carried one term of several.** The outcome is a conjunction (a row closes when every stage meets) or a sum (a time is all its costs); the prediction used only the term the change touched. | closing/value61:70 ("the prediction counted rows, not the conversion term"); scratch/pass3/fit/composite:23; closing/framing_map:5; closing/enter84:34 (the parent must be read too); closing/corpus80:369; closing/walk53:73; closing/m72/t3:11; closing/compose51:31; closing/runimpl:10, :59 (key hash left out; view cost above the GC gain); closing/shape:44; closing/block:24; closing/perf2:191. Skill: the lever smell (the lever on the wrong term). |
| D | **A stale or wrong source.** A count or input came from an old record, another tree or a live file. | closing/commit_rule_build:6 (rt204, the registry's last row, while snapshot censuses wrote their own copies); closing/m65/k3:147 (tracker symlink); closing/perf2:194 (live tree wrote the goal home); closing/loop82:8 (fixture cut from the live file); closing/loop82:24; closing/corpus80:1488; closing/auth94:14; v-1123T150437Z:14 (a report from the working tree, not HEAD); v-1123T102950Z:24 (a stale rt45 prediction). |
| E | **An unmeasured estimate.** A magnitude, share or file content predicted from memory or a guess. | q564 (all three: "each predicted what a file holds, or what code does with it, before reading that file or code"); v-1129T205400Z:34 (brief E, three of five from memory); closing/object81:20-25, :44; closing/corpus80:1376; closing/need:261; v-1123T122301Z:6 (~10 per stage, got 129); closing/onedict_reaudit:22. Skill: the 40 % naming projection; the precision/prior entry. |
| F | **A test or instrument that cannot discriminate, or a prediction with no fixed measure.** | closing/auth94:7 (naming in every N(r)); closing/auth94:6 ("the prediction did not fix its measure"); closing/progress.log:81 (bar met by the base rate); closing/runs:16 (a sum test is not a tiling proof); closing/m65/t4:186 (discovery ran 201 of 342 test files); closing/goal/verify69:85; v-1127T111932Z:37 (phi equals the row count by construction, so it cannot miss); v-1121T195048Z:16. Skill: the edge-reach split. |
| G | **The implementation diverged from the model.** | closing/object81:18, :27, :33, :45; closing/corpus80:1430, :1447; closing/loop82:14, :22, :27; closing/runs:20, :21 (two harness-copy defects in a row); closing/perf2:255; closing/coin83:3; closing/prereq89:4. |
| H | **Repeated misses of one class, not climbed to the plan.** Each miss was explained alone; the next form, run or brief rested on the same premise. | closing/place87:20-25 with v-1127T091436Z:21 (three joins, each predicted and missed: "the lever smell ... no fifth join"); closing/release92:16-21; closing/coin83:3, :14, :19; v-1121T130941Z:4 (predictions missed in all five landings); v-1127T083925Z:21 (missed in every scope); v-1119T034407Z:13 and v-1119T222905Z:7 ("the second time a fix reveals the same CLASS"); v-1119T010314Z:18 ("any mechanism brief written on the present N-hat repeats the miss"); q564. PROCESS §11: eight symptom patches on a port. |

## The three questions, per class

Verdicts are covered (C), partial (P) or gap (G). The quoted line is the skill's nearest text.

### 1. The math: would the skill write the broken assumption down as a symbol or constraint before the prediction?

| Class | Verdict | The line, and what it misses |
|---|---|---|
| A | C | "Every assumption is a symbol or a constraint. A variable the design fixes silently ... is exactly where the math goes wrong while every test stays green." |
| B | **G** | The change itself is a symbol, but nothing makes its readers terms: "context is the variables the world supplies and their ranges" models inputs, not what reads the thing a change alters. "A tree holds its derived files" could be written and its three readers would still be unseen. |
| C | P | "The goal is a statement in the model's symbols; progress is which terms are realized and exercised." Nothing says a prediction is computed from every term the outcome needs, the unchanged terms measured. |
| D | P | "answered from a source read in this session ... never recalled" binds chain nodes. A symbol's value carries no record of which tree, snapshot or time it was read from. |
| E | P | "A projection is read from the measurement, never from what recent work touched." Its wording is about recency; a guess about what a file holds passes it (q564). Step 5 asks for "the chain node it rests on", but not for each value's source. |
| F | P | "Does the test discriminate? Before it runs, write what EACH candidate cause predicts." Covers discrimination. Step 5 never asks the prediction to name its measure (auth94:6). |
| G | C | "The implementation against the math: a fixture constructed from the model, where the code's output must equal the model's." |
| H | P | "A refuted node rewinds the chain to it; the conclusion is never patched." Rewinds one chain; nothing counts how often one premise class has broken. |

### 2. The questions: would the recursive why and the checks reach the broken premise from the miss?

| Class | Verdict | The line |
|---|---|---|
| A | C | Step 7: "First say which side broke, the math or the implementation, and the evidence that clears the other." Every class-A miss reached its premise this way. |
| B | P | The why reaches the premise of the miss in hand (commit_rule_build:85 did, at the third). Nothing asks "what else reads what I changed?", so each reader surfaces as its own miss (value61 three times). |
| C | C | "The lever smell ... The lever was on the wrong term." and "Name a mechanism at the level that predicts." |
| D | P | Step 4: "Is it true (re-read, re-look, re-measure)". Re-reading the same stale record agrees with itself; nothing asks which tree or time the source is. |
| E | C | "A prediction's reason is a claim to audit." Each class-E why resolved by reading (q564: "each why resolved by reading"). |
| F | C | "Does the test discriminate?" and "Read the definition before the behavior." |
| G | C | Step 7, the side test. |
| H | P | "When it fires: ... the next lever / gate / approach". It fires per miss; nothing asks whether this premise class broke before on the thread. |

### 3. The reconciliation: after the premise is found, does the text require each step, before the next action?

The skill's repair text is one sentence for every class (step 7), so the verdict is the same in all eight; the class named shows where
the lack cost most.

| Requirement | Verdict | The line, and where it cost most |
|---|---|---|
| Re-derive the prediction from the corrected model | C | Step 7: "fix the premise, go back to 1"; step 5: "Propose with expectations"; step 4: "the conclusion is never patched". |
| Carry the broken premise to every other prediction and plan step that rests on it | **G** | No line. Step 3's "a branch that opens another problem is kept as a link" keeps a branch; it does not search for dependents. Cost: B (commit_rule_build three refusals; value61's guard reopened three times), H (v-1119T010314Z:18). |
| Fix by class, not by instance | P | Step 7: "The model is repaired at the broken premise, never discarded for it." PROCESS §11 has "how do I solve this so it solves every similar case?", but the skill does not. Cost: G (runs:20, :21), H. |
| Reconcile with the active brief and the overall plan (focus's ladder) | **G** | No line. Regrounding goes to "the literature ... the architect"; the brief and plan are never named. Cost: H (v-1121T130941Z:4, v-1127T083925Z:21, q564). |
| Each of these before the next action | P | The loop's order gates re-derivation ("go back to 1"). Nothing gates the other three; "Never fill the wait with another untested approach" governs only the regrounding wait. |

**Counts.** 8 classes. Question 1: 1 gap (B), 5 partial. Question 2: 0 gaps, 3 partial. Question 3: 2 gaps (carry to dependents;
reconcile with brief and plan) in every class, 2 partial (fix by class; gated before the next action) in every class.

## The changes (smallest text that closes each gap)

Four edits, net about +9 lines. One check is removed because edit 2 absorbs it.

### Edit 1: a change names its readers (closes Q1-B and Q2-B; Q1-C)

Where: "## The design in symbols", after the bullet "**Every assumption is a symbol or a constraint.**". Add:

```markdown
- **A change names its readers, and a prediction uses every term.** For each symbol a change alters or removes (a precondition
  included), list what reads it (code, gates, tests, products, other predictions), found by search, before the run. Each is a term
  of the prediction, as is every term the outcome needs, the unchanged ones measured: a row closes only when all its stages meet, and
  a time is the sum of its costs. Paid for 2026-11-30: a commit rule removed "a tree holds its derived files"; three landings were
  refused by readers no one had listed.
```

### Edit 2: every value has a source (closes Q1-D, Q1-E, Q2-D)

Where: the same bullet "**Every assumption is a symbol or a constraint.**". Append this sentence:

```markdown
  Each symbol's value is cited: a file and line read this session, or a measurement naming its tree and time. Otherwise it is
  written as unknown, and the prediction carries it as a range.
```

Remove, from "## The checks", the bullet "**A projection is read from the measurement, never from what recent work touched.**".
Move its paid-for to the end of the appended sentence: "Paid for 2026-11-29: a naming share projected from recent briefs was 40 %;
the census gave 3.3 %."

### Edit 3: a prediction names its measure (closes Q1-F)

Where: "## The loop", step 5. Replace "the prediction, the chain node it rests on, and what each outcome will mean." with:

```markdown
the prediction, its measure (the quantity and the code that computes it), the chain node it rests on, and what each outcome will
mean.
```

### Edit 4: the reconciliation, gated (closes Q3's two gaps and two partials; Q1-H, Q2-H)

Where: "## The loop", step 7. Replace the whole step with:

```markdown
7. **On a miss**: write "expected X because Y; got Z; the premise Y broke because …". Say which side broke, the math or the
   implementation, and the evidence that clears the other. Then, before any other action:
   - **Repair** the model at Y (never discard it) and re-derive the prediction from it. Never adjust the number.
   - **Carry** Y: search the progress record, the brief and the plan for every prediction and step that rests on Y, and re-derive
     or strike each one.
   - **Fix the class**: name the class of Y and repair it where every member is decided (the rule, the table or the code), not the
     case in hand. If the class broke before on this thread, that is the lever smell: stop fitting forms.
   - **Reconcile**: hand the repaired model to the focus skill's divergence ladder (the brief, then the plan). If it does not
     reconcile, stop there.
   Then go back to 1.
```

The old step's "The model is repaired at the broken premise, never discarded for it" becomes the first bullet, so it is not kept
twice.

## What the edits do not change

- PROCESS §11 needs no edit. It states the principle and points to the skill; the "every similar case" ladder already there is what
  edit 4's "Fix the class" puts into operation.
- The divergence ladder stays with focus (PROPOSAL-divergence-ladder-2026-11-30.md beside the focus skill). Edit 4 only calls it.
  If that proposal is not adopted, the bullet should read "check the repaired model against the active brief, then GOAL.md".
- Classes A and G are covered as written; nothing is added for them.

## Check of the edits against the classes

| Class | Q1 after | Q2 after | Q3 after |
|---|---|---|---|
| A | C (unchanged) | C | Edit 4 |
| B | C (edit 1) | C (edit 1's search runs before the run, not after the miss) | Edit 4 (Carry) |
| C | C (edit 1, "every term") | C | Edit 4 |
| D | C (edit 2, tree and time) | C (edit 2's citation names the tree to re-read) | Edit 4 |
| E | C (edit 2, unknown as a range) | C | Edit 4 |
| F | C (edit 3) | C | Edit 4 |
| G | C | C | Edit 4 (Fix the class: runs:20, :21) |
| H | C (edit 4, "class broke before") | C (edit 4) | Edit 4 (Fix the class, Reconcile) |
