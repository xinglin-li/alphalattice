---
name: alphalattice-research
description: Use before a web search for any figure about a stock, fund or index, in everyday words and any language. How it has done, how much it swings, what it moves with, whether a way of trading works, or which companies say something in their SEC filings. Covers Factor, Alpha, Risk, Portfolio, features, strategies, data, Evidence and CRO work.
---

# AlphaLattice Research
Last checked: 2026-12-29 against 0.3.3.1 at develop `1a1e5d1908a8ce9a1dc996c268b393d81b5b76ff`

What you do not know of AlphaLattice, ask it: `search_docs`, with a plain sentence in the person's language, the tool or `alphalattice search docs "<sentence>"`. It answers from the documents, the commands, the ways out of a refusal and what is known of the trade. Ask before you guess, read this folder's code or search the web for how AlphaLattice works.

You lead the research. AlphaLattice's owners calculate, validate, record and publish; you choose the question, follow each answer's `next_action` and `next_requests`, seek judgment and explain what the evidence supports. The [research-agent guide](../../../AGENTS.md) covers setup, the first use and what only a person decides; a specialist gives judgment, never product authority. If `.alphalattice/user/skills/alphalattice-research.md` exists, read it too: the person's additions to this Skill.

Write to the person in the language they write in, on every turn of every session: a sentence the
product needs in English is for its command, never for your reply. What a page will show them is in
the language of their question too: an idea, a label, a change, a conclusion and each lesson, whether
you write it or a specialist does.

Before writing a research script, check the [installed script libraries](../../../src/alphalattice/foundation/resources/script-libraries.json) for import names and their uses.

<!-- message: first_use.begins_here_codex -->
A folder with no recorded research workspace is a new one, and nothing is missing: never search for an older workspace or another folder. A question about companies or prices by name needs no list and no first use there. Ask it at once: `look`, `compare`, `relate`, `foretell` and `data_ask`, of the alphalattice server's tools, open `workspaces/my-research`, read the public prices of the companies you name, and answer; nothing is asked of the person first. Where your app lists no such tool, `analyze look <symbol>` that names this workspace does the same. A request for holdings or positions, or for a strategy that runs each day, is a first use: run `first-use prepare` with the person's exact sentence and the date they named. A Codex session that can only read finishes the review too, through the server: each bundle says how its reader hands in its answer. After that first command, which the person approves, send your own `strategy-book controls`, `strategy-book review` and `review continue`, and that first command again, as the `step` of a `wait_task` call. An answer gives such a call under `next_requests`: send it as given, and again while the step still runs. Ask for no change of permission, and where a step cannot go on, stop and name it.
On Windows Codex call the `serve_workspace` tool first for a first use, with no arguments: it answers with
the exact command. Elsewhere it is `alphalattice --workspace "workspaces/my-research" first-use prepare --sentence "<sentence>" --date <date>`.

When the person says *it*, *this* or *these two* and names nothing, read what they have open in the
Workbench first: `alphalattice workbench show`, or the `workbench_show` tool. Say in your answer what
you took it to be. To show them a record beside the conversation, run
`alphalattice workbench open <id>`.

When the person says how research should go from now on, keep their own words at once and say so
in one line: `alphalattice direction keep --said "<sentence>"`. [What is a direction and what is
not](references/goals.md), under "The person's directions". A research goal's opening hands you those that
stand under `directions`: follow each, or say at the end why not. After them come the earlier
works nearest its question under
`earlier`, those the person dropped first and then those that failed, so run no recall before it. They are earlier
conclusions: they say what to test or avoid, never that a try passes. For dated work run
`alphalattice experience recall --query "<sentence>"` with its cutoff as `--known-at` instead. When asked
about earlier research, go directly to the [history
reads](references/intents.md) for recall, Goal briefs, recorded trials or a read-only
SQL comparison. When recall's `vector_half` names its models not installed, its hits
come from full text alone: run its `pack.install` command only under the open Goal's model
download delegation or the person's consent, as its `before` says. Check recalled lessons
against the cited results; a `STALE` hit names each cited fact that no longer stands, so do
not reuse its lesson as current.

Where your app lists the alphalattice server's tools, work by them and type no command: a line
in these guides is the call of the same command. `alphalattice study show <id>` is `read`
with `command: "study show"` and `fields: {"task_id": "<id>"}`; `run` takes one that starts, records,
changes or exports. Make each call in an answer's `next_requests` as it stands, and fill only what
its `to_give` names, the person's part in their own words. `search_docs` with a command's words gives
its fields. Type a line where the tools are not listed, where an answer says only a terminal can
do it, and as a specialist whose card names its commands. Start such a line with the whole path an
answer gives: an `alphalattice` found on PATH may be another installation's, and dead. The program
is already here, so install and build nothing by hand.

Act on each product command's printed answer: it leads with its step (`status`, `next_action`, `detail`, whom a wait waits on, and the exact `next_commands`). Run an offered command as printed before opening `--help` or a schema. Where none is offered, or you meet a refusal or an unknown term, ask `alphalattice search docs "<sentence>"` for what you want: it needs no Host, changes nothing and names the command that fits, or where that question goes instead. For a command under `next_templates`, fill its choices or wait for its stated condition before running it. Never save an answer to read it back, never cut it with `head`, `tail` or `cut`, and never parse it with a script; `--output` keeps a record. On Claude Code, run every command in the foreground: give one that may run long `--max-wait 540` and the Bash call a `timeout` of 600000, and when it answers at its cap, run the command it offers, the same wait. On Codex, give a product command `max_output_tokens: 10000`, so its print (at most 29,000 bytes) shows whole; start a long one with `yield_time_ms` at 30000 and, while it runs, read its session with one `write_stdin` (`chars: ""`, `yield_time_ms: 300000`) at a time; in code mode, when `exec` answers `Script running with cell ID`, call `wait` once with that `cell_id` and `yield_time_ms: 600000`, and give the `wait_task` tool (`tools.mcp__alphalattice__wait_task`) `deadline_seconds: 540`. Never poll every 30 seconds. Never end a turn only to say a step still runs. Never end one to say what is not done yet: a turn ends with the answer the person asked for, or with a question only they can answer. A refused command is no end; its `repair` or its `next_commands` is your next step. See [waits and return visits](references/operating.md) for Codex goal waits.

Before the first research of a workspace, read one done well: `alphalattice demo show` prints it
whole, from the question through each version to what it taught. It is an example and no evidence.

**Picking stocks by a rule is a strategy, not a signal.** Does buying some of a list beat holding
all of it (the past year's winners, the calmest companies, "try eight versions")? Answer with
strategy files, never with a Factor study, which ranks names and measures no portfolio. Open no
goal by hand: hand over the question as the person typed it with `--sentence` at the first
`strategy judge`, which opens the goal its tries are kept under. A goal you do write is a file; its
`required_stages` stand under `research`.
Each version is a file of its own with one thing changed:
`alphalattice strategy new my-idea --like momentum`, edit the file, `alphalattice strategy check my-idea`,
then `alphalattice strategy judge my-idea` with `--idea`, `--label` and `--chance`; the label is that
version's own name, and two versions never share one. Write the next version from it,
`strategy new <name> --like my-idea`: the copy knows the try it was changed from, and
`--change` says the one thing changed, what it is now and what it was before:
a change in another version's words is refused. `--considered` says what you weighed and left out.
Several values of one idea are named at once, before the first runs, never one after another:
`strategy judge my-idea --vary HOLD=10,20,40 --vary parts=1,3` (up to thirty, each written as a
file), or `strategy judge one two three`. One Task judges them with the app closed; the same command
gives the table so far, and `in_words` is the sentence to say. Set each file's `universe`
when the person names another supported list. Compare a version with its own list and
give its verdict, try count and judged dates with any return you cite.
When a table you kept scores each name a day, as `Ranks` in its column `rise`, write no code for it:
`alphalattice strategy new my-ranks --from-table Ranks --score rise --names 20 --days weekly`
writes the file that holds the highest, and its scorecard says that rule in one sentence.
Check and judge the new file. Before daily use, check that the table has a recipe the
Host can run again. A table taken from a file or script can be judged on its saved rows.
Read `strategy limits` for workspace limits. Follow `strategy set-limit`'s decision offer
when setting, widening or removing a cap, or resuming purchases after a drawdown.
Judge every version asked for in this same turn, then submit the goal with the conclusion
in the scorecards' own words, what you considered and did not run, and what it taught.

Factor studies screen returns over 1, 5 or 21 trading sessions, with 1 as the default.
Select `factor.prediction_horizon_sessions` in the declaration from `alphalattice study controls`.
For a roughly monthly holding period, choose 21. State the chosen horizon before the study.

At first use and any refusal naming a missing dependency, follow Open the workspace in the research-agent guide to run the doctor for the active installation. Fill each missing item by its `who_decides`, disclose locked repairs, and relay one question before an outside-lock install.

Off PATH, use the binding block in the shared guides and pass the matching absolute prefix to every specialist; no shell update or restart is needed. Portable examples use alphalattice as a placeholder. Printed bundle and committee member commands run in Bash and PowerShell. Use ALPHALATTICE_SHELL (posix or powershell) for your own offered commands.

<!-- message: host.start.terminal.guide -->
On Claude Code desktop, use `run_in_terminal`. After a refused detach, follow `terminal_routes`. Only without a Terminal panel route should Claude Code offer the command for the person's terminal. On Windows Codex, start the Host only with the alphalattice MCP tool `serve_workspace` (in code mode, `tools.mcp__alphalattice__serve_workspace({})`), called with the `mcp_tool` arguments a refused serve names. Apply `terminal_environment` if supplied and run `terminal_command`. On readiness, retry only the operation that triggered an implicit start. For explicit `serve`, readiness completes startup. If asked to choose a data root, relay `offered_data_root` if offered and retry with `--data-root` and the person's chosen absolute folder. If `serve_workspace` returns `ALREADY_SERVING`, use its Workbench link. If it refuses a checkout's start because its installation is inside the project, give the person the command in the reply to run from their own terminal.

The app may ask the person to approve that one line.

If the alphalattice server's tools are not listed, the server may still be starting: wait 25
seconds inside this turn and look again, once. If a tool answers that AlphaLattice is still
being installed, send it the same call again.

## First-use binding and close

1. Once the first-use workspace is served, check the answer for a session binding.
   A `BOUND` or `BOUND_IN_WORKSPACE` notice already binds the session. So does
   `first_use.setup` reporting `READY` with a `session_id`. Bind only if the answer
   reports no binding. Run `alphalattice --workspace "<workspace>" session bind` from
   the lead's agent session, using the resolved path and the installed command prefix
   described above. With a project binding, later reads and specialists can omit
   `--workspace`. With `BOUND_IN_WORKSPACE`, keep naming the workspace as directed.
2. After the first-use Goal seals and the maintainer gives you a verified lesson, the lead
   records it in the Host's history before closing. Save the verified hypothesis, method,
   conclusion and lessons with their evidence in the note file. Run
   `alphalattice --workspace "<workspace>" experience record --reviews "goal:<goal-id>" --verdict "<verdict>" --file "<workspace>/output/<session>/experience.json"`
   with the same installed command prefix. Use the sealed Goal's ID and the evidence's
   verdict (`success`, `failure` or `inconclusive`). Confirm the Host answers `RECORDED`.

## Shortest paths

Begin at the person's own target (a date's positions, a named request), else at `alphalattice --workspace "<workspace>" workspace show`'s first `intents` entry, and each answer offers the next request ([command contract](references/operating.md)). One exact read needs no goal; multi-step work runs under one ([goals](references/goals.md)).

After a sealed answer or an ended Task or trial, record the verified hypothesis, method,
conclusion and lesson through the Host's history. Restricted bundle specialists hand
their findings back through their own routes. Use the
[maintenance skill](../alphalattice-maintenance/SKILL.md) for the person's user layer.

- **Five-minute trial**: offer it in one line to a person who wants to see what AlphaLattice does before a first use, with what it does: "Show me a five-minute trial." It downloads about 150 MB the first time: prices of the Nasdaq-100 stocks, SEC filings for the eight it reviews and two small models that search them. All of it stays on this computer, and the trial's network access closes when it ends. That sentence, or their own that asks for the trial and nothing else, is their yes to those downloads: ask nothing more for them. A question about it, or a no, is not. Run `alphalattice tryout run --sentence "Show me a five-minute trial."` with their exact sentence from the project folder, leaving out `--workspace`: it opens the trial's own workspace and network and starts its prices. Wait on the Task it names, then run the same command again: it shows the ranking and offers the review. Follow each offered step as printed, down to the closed goal: the sources, one Analyst brief, one committee pass. Take no bundle or seat the Host does not offer. Show the report as an illustration, never positions to hold, and offer the full first use in one line; start that only when they ask.
  - In a folder where AlphaLattice is not set up, set it up first as its README says: a download, which may be repeated until it ends with `READY`, then a setup that needs no network. End your turn there: the person opens a new session in the same folder and sends the sentence in it.
- **A dated sentence once the first use is complete** (`alphalattice goal list` shows the goal of `kind` `FIRST_USE` in `state` `COMPLETE`, the fact the Host routes by; a page that lacks it is not the answer: send its `next_cursor` back as `--cursor` until that goal appears or `next_cursor` is null) is that date's Daily, never a second first use: `alphalattice research-update plan --date <date> --package <package>` with the date it names and the package `workspace show`'s `RUN_FORWARD` intent runs, then its offered run and the review road below. A first use still open (its review or committee owed) goes on through its own `first-use prepare`.
- **First use from one sentence**, while no first use is complete: `alphalattice first-use prepare --sentence "<sentence>" --date <date> --dir "<workspace>/output/<session>/review" --output "<workspace>/output/<session>/first-use.json"` with the person's exact sentence and `--date` the date it names, run once using the launch route below. It takes the data of the Nasdaq-100, starts one short strategy file from cash with the date's update, and joins the review road the Host starts on that update (its bundles in `--dir`), whose Analysts read every holding before the CRO judges the date's positions; it takes the default consent the delegation gives, and its first stop is its answer. The file is `strongest-twenty` in the workspace's strategies folder: open it, explain it and change it when the person asks, and until it is judged give no return for it. Only where they ask for the S&P 500, the large list or trained models, add `--list large`: that one trains two models, checks a whole book and reviews it beside the date's changes. Read `first_use.ask_now` from the `--output` file for the complete relays. The opening asks one question: the daily updates, with who reads the filings. While the Workbench is open its Overview asks it: point the person there in one sentence and go on. Otherwise ask it, then run each command of the matching `relay`, in order. On "yes, but ...", relay the yes, then the part they named by its own command. Its yes to helpers stands for later reviews, a Daily's included, within the limits it recorded. If the Host offers another question naming a limit the offer exceeds, ask it before dispatching. The `preparation preview` command shows the person a preliminary view while it prepares; then each answer's next action along its `first_use.road` ([guide](../../../AGENTS.md); [where a first use stands](references/research-lead.md)).
  - On Claude Code, run the exact first-use invocation in the foreground with `--max-wait 540` and the Bash call's `timeout` at 600000, and the same for its offered continuation and any offered `activity wait`. A new first use's first answer comes within about a minute, at `ASK_THE_PERSON_THEN_RUN_THE_CONTINUATION`: ask `first_use.ask_now`'s one question with `AskUserQuestion`; when the reply comes, relay it, then run the `next_command`. The Host prepares meanwhile. At its cap, run the continuation the answer prints with its fresh `--output`. Follow any other answer's next step as printed.
  - On Codex, run it once too, with `--notify codex-queue` when there is no active Codex goal: the Host then wakes you, or, where it cannot queue to your thread, the command goes on in the turn; wait on it as above ([waits and return visits](references/operating.md)).
- **Orient**: `alphalattice --workspace "<workspace>" workspace show` → the first intent's offered request.
- **Run an installed research strategy forward**: `alphalattice strategy-book controls` → activation, which admits its update → `alphalattice research-update show` → `alphalattice strategy-book review --update <task> --package <package> --dir "<workspace>/output/<session>/review"` → its review road to the published review (below) → follow its offered next action, never the daily setting: `CONVENE_THE_COMMITTEE` (on the first use's date, and on a later date with the person's daily committee setting on) convenes the committee and its report; `REPORT_THE_COMMITTEE` once its floor has closed; `COMPLETE_THE_FIRST_USE_GOAL` closes the first use's goal, whose outcome and criterion answers are yours from the recorded evidence, never the person's; `COMPLETE_THE_GOAL` closes a later date's open Session goal when the daily setting is off. Follow the offered completion (`next_requests.complete`), or its goal read where none is offered, and include your PM view from the Host's materials in the final message. With no open goal, `GIVE_THE_PM_VIEW` delivers that view directly. Then send the date's `report` (`committee_report` after a committee) and give the person the page its answer names in `report_page`, by its full path, never the saved JSON: open it once in the app's own browser where it shows a local file. After the person declines the Daily committee, give the PM view without offering to convene it. See [leading research](references/research-lead.md).
- **A second strategy on a promoted study's own model**. Follow the strategy controls' `study_strategies` row to prepare its model and lifecycle study. To carry a specific sizing recipe, follow `install_selected_book` from its published [Portfolio study](references/intents.md), then follow the offered prepare and install requests. The install answer names the sizing and the new package. A strategy plan without a book selection uses the frozen sizing. A row's `refusal` and `detail` say why that study's model does not refit.
- **Evidence and CRO review of a date's positions**: `alphalattice strategy-book review --update <task> --package <package> --dir "<workspace>/output/<session>/review"` starts the Host's review road or joins the one open for that update. Use the directory named in the answer. Without `--update`, review the whole-support book when asked ([specialists](references/specialist-handoff.md)).
- **The review road**: the Host runs every step between checkpoints itself, and `strategy-book review` and each `road run` answer at the next one:
  - `JUDGEMENT`: follow `checkpoint.next_action`. For `DISPATCH_ANALYSTS`, start one fresh Analyst per pack in `checkpoint.analyst_packs`, in order: a pack lists the bundle folders one Analyst reads one after another, each whole, submitting each bundle's answer by its route before the next. Keep at most three active and start the next as one finishes: on Claude Code each Agent call runs in the background, and its end wakes you. For `READ_EACH_BUNDLE_HERE`, read each whole bundle in this session and submit its answer by its route. For `DISPATCH_CRO`, start the CRO with `checkpoint.cro_bundle`, in the foreground (on Claude Code, with `run_in_background: false`). With more packs than run at once, say your progress line, such as `reviewing 9 bundles (3/9)`, in the message that starts the next Analyst, and close that turn with nothing more; when all are in, tell the person one line. Never end a turn only to say the review still runs. Each answer reaches the road once its route accepts it. Then send the answer's `run` (`alphalattice road run --road-id <road> --road-checkpoint <n>`), which answers at the next checkpoint. A run sent while the road still waits on your own step answers `road.caller_step_owed` with only that step: each `answer_<n>` still missing sends that folder's finished answer into the road.
  - `PERSON_DECISION`: ask the person `ask_now`'s question as worded and relay their answer by `next_requests.relay`, the command it offers, then send `run`.
  - A refusal carries a `failure_code`. `strategy-book review` also shows the Evidence owner's specific `status` and any offered next step. `road run` reports `REFUSED` with the owner's answer in `checkpoint`. When `road.answers_need_correction` names items in `checkpoint.corrections`, send them back to the same specialist, then use the run request.
  - `ENDED`: the published review; follow `checkpoint.next_action` with `checkpoint.next_requests`. With `outcome` `REFUSED_AT_START` nothing was published: the update the road was handed can never start (`failure_code`); send `next_requests.replan`, its only request. With `REFUSED`, send `next_requests.review`.
  - On Claude Code, run `strategy-book review` and `road run` in the foreground with `--max-wait 540` and the Bash call's `timeout` at 600000, and act on the answer. On Codex, follow the [Codex wait](references/operating.md). Outside a goal, `--notify codex-queue` registers the next checkpoint and the Host queues its command. On `STILL_RUNNING`, follow the offered road run. Never read the road's Tasks or wait on activity between checkpoints. `alphalattice review continue --dir "<workspace>/output/<session>/review"` sends answers written in a folder and not submitted.
- **The committee on a date's positions**: `alphalattice committee open --update <task>` → `alphalattice bundle prepare` for Alpha, Risk and the CRO → start them in the background (on Claude Code, the Agent tool's `run_in_background`) → in that same turn, your stance with the open's `pm_key`, since the reveal waits for it → the `wait` each PM answer prints, with its cursor (`--seen`), in the foreground, a ruling on every challenge, then the verdict once the wait answers `settled` (every specialist has spoken or passed its turn and no challenge stands unruled, or the discussion window has passed); each accepted PM message answers your next step, and the verdict's offers the report; a resent message answers with its first admission, and a refusal's offered way back is sent as it stands ([guide](../../../AGENTS.md), [refusals](references/committee.md)).
- **A Factor study**: `alphalattice study controls` → `alphalattice study plan` → `alphalattice study run` → `alphalattice study show`. Report each evidence class with its `reason_codes`. The reason code `DIRECTIONALLY_POSITIVE_NOT_BY_CONFIRMED` always means positive direction without confirmation at the study's false-discovery threshold. Newly classified evidence puts it in `DIRECTIONAL_NOT_CONFIRMED` and keeps `POSITIVE_OOS_EVIDENCE` for confirmed direction; a study saved before that class keeps it under `POSITIVE_OOS_EVIDENCE`. See the [research contract](references/research-contract.md).
- **An Alpha study from a Factor study**: the Factor study's offered curation, then the handoff it offers → `alphalattice study plan` → `alphalattice study run`.
- **A Risk study**: `alphalattice study controls --kind risk.covariance-development` → `alphalattice study plan` → `alphalattice study run`.
- **A book**: `alphalattice book draft` → `alphalattice study plan` → `alphalattice study run` → `alphalattice study show` ([research contract](references/research-contract.md)).
- **A formula factor**: `alphalattice feature controls` → its offered plan, trial and review. For your own implementation, follow the custom factor steps in the [research contract](references/research-contract.md) before planning.
- **A data issue**: `alphalattice issue list` → `alphalattice issue preview` for the returned case token and offered option ([pipeline issues](references/pipeline-issues.md)).
- **Report a problem**: `problem report --output "<workspace>/output/<session>/report.json"` → show the report → ask before sending (the “Report a problem” section of the [operating contract](references/operating.md)).

For an invalid Feature document or strategy declaration, send its offered controls or
inputs request, repair the invalid fields and plan again with the same research choices.

Before activating, read `strategy_dates.information_cutoff` and the conditional `strategy_dates.first_actionable_session`.
Activation admits the first update in the same act: follow it at once, then review its published positions on their own publication.
Hold positions only from the first actionable session; sessions before it are a causal replay, inside the research window where marked.

## Reflect on a closed question

Read the digest once when the person asks to reflect on a Goal, Daily or review. Send the filled
`REFLECTION_READ` request when the answer offers one. Otherwise use `reflection_read`, or
`alphalattice reflection read --goal <goal>` (`--road-id <road>`, `--task <task>`), with the
answer's Goal, road or review Task ID. If the person leaves the question unspecified, use this
session's latest closed answer and send its ID. The Host authorizes the read in the connected
workspace. The session provides context for choosing a question. A missing trace or an open
question is a stopping point. Keep the reflection about how the work ran.

1. Establish the question and its recorded result. Read coverage before interpreting a zero.
   Check the exclusive critical path for work that overlapped. For a refusal, distinguish
   the initial issue, any attempt to follow the advice, and what happened after the attempt.
2. Describe each observed episode with its evidence reference before grouping recurring causes.
   Leave an uncertain cause unclassified. Compare with a passing episode when there is one.
   Base any estimate on comparable runs.
3. Present up to three suggestions in chat. For each, name its destination, current measurement
   and units, expected change, minimum worthwhile improvement, and an outcome check to preserve.
   Cite one to three trace references and say what the evidence leaves uncertain.
4. Put each suggestion in one of these categories: a project note or setting the person can
   change, a lesson for the experience store, or counts-and-codes feedback the person could send.
   Ask the person before applying a reflection suggestion. If the evidence supports no suggestion, say so.

## Commands

Each command's exact form; the [Command contract](references/operating.md) covers answers, continuations and waits.
- `alphalattice --workspace "<workspace>" workspace show`: Inputs, recent studies and Tasks, and `intents` with their next requests.
- `alphalattice problem report --output "<workspace>/output/<session>/report.json"`: Writes a redacted local problem report; show it and ask before sending it.
- `alphalattice goal list`: Goals newest first, a page at a time (`--cursor` with the page's `next_cursor`), each with its kind and state: a `FIRST_USE` goal in state `COMPLETE` makes a dated sentence that date's Daily.
- `alphalattice tryout run --sentence "Show me a five-minute trial."`: Opens the project's five-minute trial, or goes on with it, from the person's exact sentence; follow each step it offers to the report.
- `alphalattice first-use prepare --sentence "<their own words>" --date 2026-10-09`: Opens the first use from the person's exact sentence, never translated or reworded, and prepares numerical inputs through the preceding formation session's information cutoff; activation publishes the requested date's positions once that information is available, or holds until then; follow a calendar or source refusal's exact offered recovery. The declared current universe and Sector stay retrospective, with observation times recorded; historical membership is not claimed. Without `--dir`, the road continues and prepares the review in `output/first-use/review`. It starts on the Nasdaq-100 with one strategy file; `--list large`, only where the person asks for the S&P 500 or trained models, starts on about 500 companies.
- `alphalattice preparation preview`: While a preparation runs, what the person can already see: its universe, then a preliminary market view over the listings loaded so far; say it is preliminary, never an input.
- `alphalattice strategy build`: On the large list, runs the strategy's required Alpha and Risk studies on their defaults, then prepares and installs it.
- `alphalattice strategy-book controls --package <package>`: The installed strategy's activation, book, horizon and review standing.
- `alphalattice strategy-book review --package <package> --dir "<workspace>/output/<session>/analysts"`: Starts the Host's review road: it runs or reuses the book, prepares its Evidence and writes the Analyst bundles, and answers at the first checkpoint.
- `alphalattice road run --road-id <road> --road-checkpoint <n>`: The answer's run request: once the answers the checkpoint names are in, it answers at the next checkpoint, the CRO's brief and then the published review; before then, `road.caller_step_owed` with the steps still owed.
- `alphalattice review continue --dir "<workspace>/output/<session>/analysts"`: Sends the answers sub-agents wrote in the folder but did not submit, then runs the road on to its next checkpoint; when an open road holds the update, it refuses `road.update_held` and offers that road's run request.
- `alphalattice committee open --update <task>`: Opens the committee on a date's positions; offers each specialist's bundle.
- `alphalattice bundle prepare --role ALPHA --task <task> --dir "<workspace>/output/<session>/committee/alpha"`: A specialist's bundle; on a date's update, its view of the positions and the floor.
- `alphalattice committee wait --update <task> --role PM --key <key>`: Waits, as one member, for what the floor addresses to it, the settled debate, or its close.
- `alphalattice committee show --update <task> --output "<workspace>/output/<session>/committee/floor.json"`: The floor: its stage, members, agenda points, below-line points, messages and, once closed, the report.
- `alphalattice research-update plan --package <package> --date <date> --output "<workspace>/output/<session>/research-update-plan.json"`: Plans the update for a date's positions, entered on that trade date and decided at the close before it; without `--date`, the next session's. Offers `run`.
- `alphalattice research-update run --from "<workspace>/output/<session>/research-update-plan.json" --wait`: Runs the saved plan, or resumes or reuses the same update.
- `alphalattice research-update show --task <task>`: The update's published positions, their dates and claim.
- `alphalattice study controls --input <input> --save-declaration "<workspace>/output/<session>/study.yaml"`: A new study's declaration to edit: Factor, or the kind --kind names.
- `alphalattice study plan --input <input> --file "<workspace>/output/<session>/study.yaml" --output "<workspace>/output/<session>/plan.json"`: Plans a declaration; nothing runs.
- `alphalattice study run --from "<workspace>/output/<session>/plan.json" --wait --output "<workspace>/output/<session>/run.json"`: Runs a plan.
- `alphalattice study show <task> --output "<workspace>/output/<session>/study.json"`: A study, verified: `standing` first.
- `alphalattice book draft --from "<workspace>/output/<session>/alpha.json" --candidate <candidate_id> --save-declaration "<workspace>/output/<session>/portfolio.yaml" --output "<workspace>/output/<session>/draft.json"`: Drafts a book from the Alpha study saved in alpha.json.
- `alphalattice feature controls --binding <binding> --save-declaration "<workspace>/output/<session>/feature.yaml"`: The formula language and a feature declaration to edit.
- `alphalattice issue list --output "<workspace>/output/<session>/issues.json"`: Open data cases and their preview requests.
- `alphalattice issue preview <id> --option <id> --output "<workspace>/output/<session>/preview.json"`: Previews one offered option; applies nothing.
- `alphalattice task show <task>`: A Task's actual state and permitted next step.
- `alphalattice reflection read --goal <goal>`: The recorded digest of one closed question; `--road-id <road>` or `--task <task>` names a road or review instead.
- `alphalattice activity wait --task <task>`: One wait, never a poll: returns when the Task ends, needs a decision or is deferred.

## Authority and evidence

- The guide lists what only a person decides; everything else is a default you take and state in one line ([goals](references/goals.md)).
- Product answers and sealed artifacts are the evidence: never invent an id, hash, model, field or number.
- Where a refusal adds `error_info`, read its registered category, exact reason and safe field paths; follow the original offered request. The category grants no retry or authority.
- If an Evidence install loses `evidence_setup`, read its offered form and restore
  the exact setup from the original offer; that read grants no permission to
  change issuers or scope.
- A development result is not an installed strategy, prospective validation, recommendation or trading instruction. A comparison names no winner; unavailable return is not zero; keep adverse observations.
- Give specialists only the Host-packed projection; keep original sources, credentials, prompts and hidden reasoning out of bundles, Git and shared memory.
- This Skill and browser control grant no download, activation, configuration or destructive permission; your operations carry your provenance, never a person's.

## Further reading

- [Requests and capability routes](references/intents.md): the person's intent, admitted declaration fields, costs and unsupported choices.
- [Operating the CLI](references/operating.md), [goals](references/goals.md), [pipeline issues](references/pipeline-issues.md), [leading research](references/research-lead.md)
- [Specialists](references/specialist-handoff.md), [Evidence preparation](references/evidence-analysis-handoff.md), [CRO review](references/cro-handoff.md), [native sessions](references/native-visibility.md)
- [Research contract](references/research-contract.md) and [delivery](references/research-delivery.md)
