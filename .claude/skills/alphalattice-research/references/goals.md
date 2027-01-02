# Goals
Last checked: 2027-01-01 against 0.3.4.1

A goal is the Host's record of a multi-step objective: it records the bound session's requests and Tasks and checks a submission against the declaration and evidence. One exact read needs no goal. The first use's `FIRST_USE` goal and its delegation are in the [guide](../../../../AGENTS.md).

## Open a goal

`alphalattice schema show goal --save-declaration "<workspace>/output/<session>/goal.yaml"` writes the shortest valid declaration; edit it and open it with `alphalattice goal open --file "<workspace>/output/<session>/goal.yaml"`. Give an objective, kind, scope, criteria and deliverables and, for research, purpose, comparison design and required stages. Opening binds the session. Add the person's own sentence as they typed it, `--sentence "<their words>"`: it goes into no report. A goal that takes up an earlier work's next step names it as `record show` lists it in `steps`, `--from-step 3f9a21bc-a`. The answer's `end_asks` names what the end will ask beyond the declaration. For example:

```yaml
title: One formula factor, tried and reviewed
objective: Add one formula factor with its hypothesis and bring it to a completed trial and a review packet whose contract passed.
kind: RESEARCH
criteria:
  - criterion_id: reviewed
    text: The factor's trial completed and its review packet's contract passed.
deliverables:
  - deliverable_id: packet
    kind: RESULT
    description: The factor's review packet.
research:
  purpose: NEW_RESEARCH
  comparison_design: The trial's Alpha study against its Factor-derived baseline on the same input.
  required_stages: [DATA_FEATURES]
```

## Go on with a research another session began

When the person says to go on with yesterday's research, or with one begun in another app, send `alphalattice goal take`. It binds nothing: it lists the works that can be gone on with, the last worked first. Match the person's words to `asked`; where two fit, ask which. Then send that work's `take`, `alphalattice goal take <id>`, the ID's last eight characters being enough. Before going on, tell the person in a few lines what `stands` says is done, what failed and what is left.

Taking grants nothing and stops nothing. A Task under way goes on: follow it with the answer's `next_command`. Run each `road:` request it offers, which hands the helpers' work out again; send each `question:` request for the whole question, put it to the person again and relay the answer by its `question_id`; and ask anew for what `allowed` says has ended. A first use goes on by its own command. In an app that names no session, name the goal in each command with `--goal <goal-id>`.

## The person's directions

A direction is what the person says of how research should go beyond the work at hand. Keep the one sentence in their own words, as they typed it, with `alphalattice direction keep --said "<sentence>"`; ask nothing, and say in one line that you kept it. When they take one back, `alphalattice direction take-back --direction <id> --said "<sentence>"`, and say so. `alphalattice direction list` names them all. Never keep one from your own idea, and never reword theirs.

| Keep it | Leave it |
|---|---|
| "Stay away from the very volatile ones." | "Leave out the volatile ones in this test." It is for the work at hand: do it there. |
| "Look at small companies more." | "Yes, go ahead." A yes answers one question; a direction grants nothing. |
| "少碰还没盈利的公司" | "Keep the reports shorter." It is how to report: the maintenance skill keeps it. |

A research's opening hands over those that stand under `directions`, the newest first, at most five; `more` counts the rest. Where you open no goal, your first plan or run is answered with this handoff instead (`goal.directions_first`): read it and send the same request again. Where two disagree, follow the newer and say so. A direction chooses what to study; it changes no verdict, threshold or limit, and a try passes or fails as it would without it.

## Record and submit

The Host records every request and Task; do not log steps yourself. `alphalattice goal attach` adds an exact read to a stage, never a run or a latest-input default; `alphalattice goal note` records a DECISION, CONCLUSION, PM_RESPONSE or HYPOTHESIS, and SUPPORTS or DOES_NOT_SUPPORT needs evidence. A HYPOTHESIS note supplies its text and attribution with disposition OPEN; the Host issues and returns a `hypothesis_id` independently of the statement's name. Give that ID to `alphalattice study run --hypothesis <id>` to record what the trial tests, and read trials with `alphalattice experience list`. A research goal's opening has already searched its question (`earlier`); for another sentence, `alphalattice experience recall --query "<sentence>"` finds the experiences most like the sentence you are about to try, failures included, each with its trial's class; give `--known-at` the backtest cutoff as an ISO-8601 time with its offset, such as `--known-at 2026-12-18T00:00:00+00:00`. Recall reads nothing known later. To count or compare across experiments yourself, `alphalattice data ask --sql "SELECT method, count(*) FROM experience GROUP BY method"` reads the views `alphalattice data show` lists (experience, approach_spread, search_size and the rest, and the market's prices), read-only, at most 1,000 rows; any other table or statement, a file or network read, or an answer naming a path is refused with what to change. Until the retrieval packs are installed, recall matches words alone and its `vector_half` names the missing models with the install command for this installation (`pack.install`); a pack that is there but unreadable is refused as `experience.recall_model_unreadable` with the same command. Run it only when the download is authorized, as its `before` says. A Goal brief and the recorded trial list read the same history. Each trial row names the Task that ran it in `task_id`; a direct run without a Task returns null. Its bounded `notes` also include goal conclusions and lessons when no trial exists; a hypothesis or method filter matches only notes that record that field. A trial or Task that has ended can be reviewed: `alphalattice experience record --reviews trial:<id> --verdict success|failure|inconclusive --file "<workspace>/output/<session>/note.json"`, the note giving its `hypothesis`, `method` and `conclusion` as sentences and its `lessons` as a list, each a sentence or, to make it checkable, `{"lesson": "<sentence>", "facts": ["<id>"]}` citing the facts it was learned from by the `event_id` of an event or the `artifact_id` of an artifact in this workspace (the experience shows the lesson beside them; a lesson citing none is marked uncited, and an id that is no fact of the workspace is refused); the Host records the run's tokens, cost and seconds with it and renders the note into an experience after the reply. A trial that has ended with no note reads as awaiting review. Revising a goal's objective or criteria marks earlier evidence `POST_HOC`; existing results are declared `EXISTING_RESULTS`, never preregistered.

A goal completes from its offered Goal read or report. The first-use goal waits for its published review and the close of its own offered committee. The daily committee setting governs later dates and is not asked at first use; `alphalattice committee ask-daily` offers its question when the person asks for one. A report's answer that ends the road offers the completion itself (`next_requests.complete`, its references selected): fill its judgments and send it once, as `goal submit <goal-id> --revision <goal-hash> --file` of its `goal_submission`, with no goal read between. Otherwise, to complete, save the offered request with `alphalattice --view summary goal show --save-declaration "<workspace>/output/<session>/submission.yaml"`. Its revision and reference reads are selected: fill the remaining judgments, then send `alphalattice --view summary goal submit <goal-id> --revision <goal-hash> --file "<workspace>/output/<session>/submission.yaml" --output "<workspace>/output/<session>/completion.json"` once. Read the returned `report` and open its `workbench.launch_url`; the reply names the sealed Goal hash, so no separate Goal read, export or link discovery is needed. Answer each criterion MET or NOT_MET with evidence, or NOT_ASSESSED with a note, and name every Task still waiting on a person under `problems`; a stop that a later Task continued and finished accounts for itself, as does a BLOCKED Task a later finished Task for the same request (the same sealed input) in the same goal superseded; any other BLOCKED Task offers its close (`CANCEL`, on the person's confirmation), after which it is accounted. Cite references by the ids the goal holds, never a Task id; `schema show goal`'s `grammar` gives the id pattern, a problem's fields and each stage's admitted reads. `INCOMPLETE` names what is missing and offers `next_requests.complete`, a corrected request with the current hash and inline references. Fill any remaining judgments and send that request once. The legacy attach and resubmit forms stay valid. If `report_error` is returned after sealing, the Goal is still `COMPLETE`: use its offered export to repair the report, never resubmit or rerun Tasks. Where the answer offers `experience`, whether the work taught something worth keeping is yours to judge; a maintainer you start for it is waited for as any specialist: one long wait, no status read between.

A research goal's submission says what was considered and not run, up to five under `considered`, each an `idea` and its `why`, or `[]` for none; without it the answer is `INCOMPLETE`, since nobody can say it later. It says under `taught` what the research taught the next one: one to three `lessons`, each a sentence with the whole IDs of the `tries` it rests on and what it is `about` (one on how a command is used: kind `command`, which no page shows the person), or `nothing_new` with why. The Host records them with the goal's end, so start no maintainer to record them again. The answer's `taught` names earlier lessons about the same: where one says the same as yours, or yours shows that it holds or fails, record that word with `alphalattice experience weigh`.

Where its opening handed over directions, it says under `directions` of each whether this research followed it: the `direction` by its ID, `followed`, and `why` where it did not. One the person took back meanwhile needs no answer.

Close a research to the person with one sentence: what it came to, and its ID.

A research of judged strategy files ends the same way: its offered request cites what it tried (`EXPERIENCE_RESEARCH` with the goal's own ID), and what you conclude is what those tries say. One in which nothing passed ends too, its criteria `NOT_MET`; no goal cites another goal's research.

The outcome follows the criteria: every criterion `MET` is `ACHIEVED`, every one `NOT_MET` is `NOT_ACHIEVED`, `MET` beside `NOT_MET` is `PARTLY_ACHIEVED`; with one `NOT_ASSESSED` you choose `PARTLY_ACHIEVED` or `NOT_ACHIEVED`. A refused document names each field by its path and, for a read's request, the fields it takes (`allowed_fields`). Four words answer four questions: the goal's state, `COMPLETE` once its submission is accepted, verifies the record and its evidence; `submission.outcome` (`ACHIEVED`, `PARTLY_ACHIEVED`, `NOT_ACHIEVED`) says how far the objective was achieved; each criterion's answer (`MET`, `NOT_MET`, `NOT_ASSESSED`) says what its evidence shows; the case's outcome stays `QUESTION_OPEN` until a conclusion is attributed. A `PARTLY_ACHIEVED` goal may be `COMPLETE`. Deliberately stopped work uses `alphalattice goal abandon <goal-id> --reason "<reason>"`.

## Read and continue

`alphalattice goal show <id>` verifies the head's references and lists gaps, sessions, Tasks, the Conversation and open assignments. `alphalattice goal narrative` is unverified and cannot be cited. `alphalattice goal export --revision <hash> --format json --output "<workspace>/output/<session>/goal.json"` exports an exact revision. Alpha question families are qualified by `ALPHA_FAMILY_QUALIFICATION` over every study on that question since the goal opened; wait for running studies and cite the result.
