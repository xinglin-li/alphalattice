<!-- Generated from the command registry. -->
# Command reference

Use each command with the `alphalattice` prefix. The
[CLI guide](cli.md) covers common options and saved answers. Run the command
with `--help` for argument types and limits.

## Start and follow the work

### activity list

Reads one page of the activity feed, with the state of any watched Tasks.

- Optional `--after`, `--limit`, `--watch`.

### activity notify

Asks the Host to queue one line to a Codex thread, naming the exact read, when the Task ends, needs a decision, is deferred or first offers the awaited request; returns at once, the wake held in the Task's journal across turns and restarts.

- Required `--task`, `--read`, `--thread`.
- Optional `--until-offered`, `--wake-codex-path`.

### activity recent

Lists the newest requests grouped by agent session and goal, each with its read.

- Optional `--limit`.

### activity refusals

Counts refusals over the last days (30 by default), most frequent first.

- Optional `--days`.

### data ask

Answers one read-only SELECT over the views `data show` lists, at most 1,000 rows; a statement it refuses is told what to change.

- Required `<statement>`.

### data show

Lists what a question to the data may read: the prices, companies, index lists and filings here, each view with a line for every column, its span, how many rows it holds and questions already put to it; and the history's views.

This command has no command-specific arguments.

### data take

Writes a whole table of prices, companies, lists or filings to one CSV file, or Parquet with `--as parquet`: one SELECT's, or that of `--names` or `--list` with the fields and days given.

- Optional `<statement>`, `--first-day`, `--last-day`, `--fields`, `--as`, `--list`, `--names`.

### decision answer

Records the person's answer to a question an agent asked or to a pending plugin activation; an agent that relays it gives the person's own words in `--person-said`.

- Required `--answer`, `--decision`.
- Optional `--person-said`.

### decision list

Lists everything waiting on a person, each with the request that takes it.

- Optional `--decision`, `--wait-seconds`.

### goal abandon

Closes an open goal as abandoned, recording why.

- Required `--reason`.
- Optional `<goal>`.

### goal attach

Attaches an exact read to the goal as evidence under a stage.

- Required `--reason`, `--file`.
- Optional `--revision`, `<goal>`.

### goal continue

Returns the draft that continues a study linked to the goal; plans and runs nothing.

- Required `--revision`, `--task`.
- Optional `--binding`, `--input`.

### goal export

Exports a goal's verified record, with the book deliveries it names, as JSON, YAML or HTML.

- Optional `--revision`, `<goal>`.

### goal list

Lists goals newest first, a page at a time, or those of one agent session.

- Optional `--session-id`, `--cursor`, `--limit`, `--page-size`, `--page-token`, `--task`.

### goal narrative

Shows a goal's saved revision as recorded, without re-verifying its evidence.

- Optional `--revision`, `<goal>`, `--seen`, `--wait-seconds`.

### goal note

Records a decision, conclusion or open hypothesis in the goal's record.

- Required `--reason`, `--file`.
- Optional `--revision`, `<goal>`.

### goal open

Opens a goal from its declaration and binds this agent session to it; the Host mints a new goal's id, and a goal_id opens only an existing goal.

- Required `--file`.
- Optional `--reason`, `--from-step`, `<goal>`, `--opening-asks`, `--sentence`.

### goal profile

Reads recorded stage times and coverage for a goal.

- Optional `--revision`, `<goal>`.

### goal reference

Verifies one named reference of an exact saved goal revision at its owner.

- Required `--revision`, `--reference`.

### goal revise

Revises an open goal's declaration with a reason; a changed objective marks earlier evidence post hoc.

- Required `--reason`, `--file`.
- Optional `--revision`, `<goal>`.

### goal schema

Prints the goal declaration, reference, note and submission schemas, with a starter declaration.

This command has no command-specific arguments.

### goal show

Shows a goal's latest or a chosen revision, re-verifying every reference at its owner.

- Optional `--revision`, `<goal>`.

### goal submit

Submits the completion document; the Host seals the goal complete or lists what is missing.

- Required `--file`.
- Optional `--revision`, `<goal>`.

### goal take

Binds this agent session to an open goal, so its requests are recorded under it.

- Required `<goal>`.

### recovery list

Reads every unfinished Task: liveness, stages, kept work, incidents and permitted recovery.

This command has no command-specific arguments.

### recovery run

Resumes a Task that needs recovery, or retries a blocked study whose artifact was repaired.

- Required `<task>`.
- Optional `--expected`.

### recovery show

Shows what stopped a Task, what stays verified and what recovery its owner permits.

- Required `<task>`.

### reflection read

Reads the recorded digest of one closed question.

- Supply one set of arguments (`--goal`) or (`--road-id`) or (`--task`).

### road cancel

Ends a road CANCELLED and asks its running step's Task to stop at its safe point; finished steps stay for a later road.

- Required `<road-id>`.

### road propose

Shows a registered road for these inputs: its steps, their kinds and operations, and its id when it is already approved; given a bundle folder, the road whose briefs named it and the answers that road still awaits.

- Required `<road>`.
- Optional `--dir`, `--road-inputs`.

### road run

Approves or joins a road and walks it on the Host; answers at its next checkpoint (JUDGEMENT, PERSON_DECISION, REFUSED, ENDED), past the one --road-checkpoint names when no decision is sent, or STILL_RUNNING at --max-wait.

- Optional `--road`, `--road-checkpoint`, `--road-decision`, `--road-id`, `--road-inputs`, `--wait-seconds`, `--thread`.

### session usage

Reads the bound conversations' numerical native telemetry from the catalog; nothing else runs, and reading off reads nothing.

This command has no command-specific arguments.

### task cancel

Requests cancellation of a Task, optionally against the Task version you read.

- Required `<task>`.
- Optional `--expected`.

### task list

Lists the workspace's Tasks with their states, or one agent session's, a page at a time.

- Optional `--session-id`, `--cursor`, `--limit`.

### task show

Shows one Task's state, stages, timing and incident; may wait for it to move on.

- Required `<task>`.
- Optional `--until-offered`, `--section`, `--wait-seconds`.

### workspace show

Shows the workspace's inputs, recent studies and Tasks, data state, and next steps.

This command has no command-specific arguments.

## Studies: Factor, then Alpha; Risk beside them

### candidate compare

Compares two saved Alpha candidates from stored evidence; names no winner, recomputes nothing.

- Required `--left-candidate`, `--left`, `--right-candidate`, `--right`.

### curation show

Shows a completed Factor study's curation choices and what a decision must name.

- Required `<task>`.

### curation submit

Records a Factor study's curation decision: which factors go on, and why; no Task.

- Required `--file`, `<task>`.

### declaration convert

Converts a declaration between JSON and YAML; admits no plan or Task.

- Required `--file`.

### feature activate

Activates a reviewed formula factor into the workspace's daily feature catalog.

- Required `<factor>`, `--plan`.
- Optional `--person-said`.

### feature controls

Shows the formula language, admitted recipes and an editable feature declaration for an input.

- Required `--binding`.
- Optional `--plan`.

### feature deactivate

Removes an activated formula factor from the workspace's daily feature catalog.

- Required `<factor>`.
- Optional `--person-said`.

### feature list

Lists the formula factors the workspace's plans declare, with activation and latest trial.

- Optional `--page`.

### feature plan

Plans a feature change from its declaration and saves the plan; nothing is built.

- Required `--file`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### feature review

Shows a formula factor's review packet: contract, trials, build coverage and activation.

- Required `<factor>`, `--plan`.

### feature run

Builds a planned feature's raw or preprocessed values as a Task.

- Required `--plan`.
- Optional `--output-dir`, `--recovery-task-hash`, `--recovery-task-id`.

### feature show

Shows a feature build Task: its verified columns, counts and what they can feed.

- Required `--task`.

Shows a saved feature plan: its changes, work and next requests.

- Required `--plan`.

### foundation draft

Drafts the Alpha declaration that builds on a sealed Foundation.

- Required `<admission>`.

### foundation export

Exports a sealed Foundation admission as JSON.

- Required `<admission>`.

### foundation list

Lists Foundation admissions with each current, historical or refused read.

This command has no command-specific arguments.

### foundation preview

Previews the Foundation a curated Factor study would seal; nothing is sealed.

- Required `--receipt`, `--binding`, `--input`, `--task`.

### foundation seal

Seals the Foundation admission just previewed, named by its admission hash.

- Required `<admission>`.

### foundation show

Shows one sealed Foundation by its admission hash, read from its recorded graph.

- Required `<admission>`.

### foundation summary

Reads one sealed admission's label metadata without verifying its source graph.

- Required `--admission`.

### handoff preview

Previews the Alpha declaration built on a curated Factor decision; nothing is planned or run.

- Required `--receipt`, `--task`.
- Optional `--file`, `--binding`, `--input`.

### model activate

Activates a reviewed Alpha model for this workspace's research.

- Required `<model>`.
- Optional `--person-said`.

### model deactivate

Removes an activated Alpha model from this workspace's catalog.

- Required `<model>`.
- Optional `--person-said`.

### model list

Lists installed and extension Alpha models, each with its review packet.

This command has no command-specific arguments.

### plugin list

Lists each installed capability: its plugin, effect, state and input schema.

This command has no command-specific arguments.

### plugin run

Runs one installed capability with parameters its input schema admits; answers its receipt.

- Required `<capability>`.
- Optional `--params`.

### study compare

Compares two completed Portfolio books on the same input and support; names no winner.

- Required `--left`, `--right`.
- Optional `--session`.

### study continue

Continues a saved study by drafting, planning and running its next version in one request.

- Required `<task>`.
- Optional `--sentence`.

### study controls

Shows the controls and an editable declaration for a new study on a research input.

- Optional `--component`, `--kind`, `--preparation`, `--binding`, `--lifecycle`, `--input`.

### study draft

Copies a completed study's declaration for editing, onto its own input or a chosen one.

- Required `<task>`.
- Optional `--binding`, `--input`.

### study export

Exports a verified study as JSON, YAML and HTML with an export hash.

- Required `<task>`.
- Optional `--session`.

### study list

Lists every study Task with its kind, input and declared choices.

This command has no command-specific arguments.

### study plan

Plans a study from its declaration and keeps the plan for an hour; nothing runs.

- Optional `--receipt`, `--factor-study`, `--binding`, `--origin`, `--sentence`, `--recovery-task-hash`, `--recovery-task-id`, `--input`.
- Required `--file`.

### study promote

Runs an explored study's declaration on its whole universe as a Task, or reuses it.

- Required `<task>`.

### study run

Runs a kept plan as a Task, optionally testing a stated hypothesis.

- Required `--plan`.
- Optional `--hypothesis`, `--sentence`, `--recovery-task-hash`, `--recovery-task-id`.

### study show

Shows a kept plan by its hash: available, expired, invalid or missing, and what follows.

- Required `--plan`.

Shows a saved study verified against its sealed evidence, its standing first.

- Required `<task>`.
- Optional `--session`.

### study summary

Shows a completed Alpha study's recorded model, training facts and metrics, without re-verifying evidence.

- Required `<task>`.

### study verify

Checks a saved study still matches the installed code and evidence; recomputes nothing, admits no Task.

- Required `<task>`.

### study verify-all

Verifies every saved study's sealed evidence in full, as a Task that yields to waiting work.

- Optional `--recovery-task-hash`, `--recovery-task-id`.

### training plan

Plans model inputs for a component on a research input; fitting and validation follow in the Alpha study.

- Required `--component`, `--input`.
- Optional `--binding`, `--lifecycle`, `--recovery-task-hash`, `--recovery-task-id`.

### training run

Prepares planned model inputs as a Task, or reuses them; no model is fit or validated.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### training show

Shows the model-input preparation Task, sources and support; fitting and validation are later Alpha study work.

- Required `--task`.

### trial list

Lists feature trials with their state and current step.

This command has no command-specific arguments.

### trial run

Starts or reopens a trial: builds a planned feature, screens it, reruns a finished study.

- Required `--plan`, `--task`.

### trial show

Shows a feature trial's steps and, once complete, its comparison; changes nothing.

- Required `<trial>`.

## Small questions, answered in seconds

### analyze compare

Which did better, and is the difference real?

- Required `<names>`.
- Optional `--since`.

### analyze foretell

How far may it move next, and how sure is that?

- Required `<names>`.
- Optional `--ahead`.

### analyze look

How has it done, and how does it move?

- Required `<names>`.
- Optional `--amount`, `--since`.

### analyze relate

What does it move with, and has that changed?

- Required `<names>`.
- Optional `--since`.

## Portfolio

### book draft

Drafts a Portfolio book declaration from one candidate of a completed Alpha study.

- Required `--candidate`, `--task`.

### book export

Exports one delivery report binding a selected book with its comparison, Risk link and review.

- Optional `--commentary`, `--question`, `--left`, `--review`, `--right`, `--risk-report`.
- Supply one set of arguments (`--task` and `--receipt` and `--session`) or (`--update` and `--update-publication` and `--basis`).

### portfolio risk

Shows how a dated book could lose, and how much: what carries its risk, what past falls would have cost, and whether the model was right.

- Required `<task>`.
- Optional `--beside`.

### portfolio show

Reads one exact book's saved report or latest Forward composite.

- Required `<task>`.
- Optional `--performance`, `--portfolio-scope`, `--session`.

### release freeze

Freezes a saved development result, by its hash, as a candidate for finalization.

- Required `--result`.

### release show

Shows a frozen candidate's release state and next permitted action; grants nothing.

- Required `<candidate>`.

### result compare

Compares two saved installed-strategy results: which controls differ and how metrics compare; no winner.

- Required `--left`, `--right`.

### result export

Returns the export manifest of a saved result; recomputes nothing.

- Required `<result>`.

### result list

Lists result metadata, for one Task when selected; opens no reports.

- Optional `--task`.

### result show

Opens a saved result's report: window, book, controls and readouts; reruns nothing.

- Required `<result>`.
- Optional `--session`.

### risk-link add

Attaches a completed Risk study's report to a Portfolio book as evidence; weights unchanged.

- Required `--risk-study`, `--task`.
- Optional `--scope`.

### risk-link export

Exports one linked Risk report of a Portfolio book as HTML with its hash.

- Required `--risk-report`, `--task`.

### risk-link list

Lists the Risk reports linked to a Portfolio book, each with its export request.

- Required `--task`.

### strategy activate

Runs eligible installed research strategies forward in Daily with the sizing of their selected Portfolio book when one is installed.

- Required `<task>`.
- Optional `--dir`, `--person-said`.

### strategy controls

Shows the strategy-preparation declaration schema and the completed Alpha and Risk studies it can use.

This command has no command-specific arguments.

### strategy days

Writes what a strategy's file is given on each day of a span to a folder of Parquet files, for your own research; it ends a year before the last session.

- Required `--first-day`, `--last-day`.

### strategy deactivate

Stops the strategy that runs, or the one named; its history stays readable; a person's.

- Optional `--person-said`, `<package>`.

### strategy deploy

Asks the person one question about putting a strategy to work: what starts, what stops, from which session and what the daily schedule does; their yes starts it.

- Required `<strategy-name>`.
- Optional `--dir`, `--person-said`, `--in-place-of`.

### strategy install

Installs a prepared strategy as non-default research in this workspace; the running service serves its packages at once.

- Required `--task`.

### strategy judge

Judges a checked strategy or model file, reads the latest scorecard on a bare repeat, accepts a declared span ending at least a month later, and resumes a stopped run.

- Required `<strategy-file>`.
- Optional `--changed-from`, `--sentence`, `--chance`, `--change`, `--considered`, `--idea`, `--label`.

### strategy plan

Plans a strategy preparation from promoted Alpha and Risk studies; nothing runs.

- Required `--file`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### strategy run

Prepares the planned strategy's Portfolio inputs from its Alpha and Risk studies, as a Task.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### strategy show

Shows a strategy preparation Task, what it prepared and what is still missing.

- Required `--task`.

### strategy watch

Compares settled results with each running strategy's historical range to show when a sustained shortfall began, with daily results for a named strategy.

- Optional `--package`.

### strategy-book controls

Lists the controls of an installed strategy's Portfolio book, with defaults and limits.

- Optional `--package`.

### strategy-book preview

Previews an installed strategy's book from its controls: window, reuse and work; nothing runs.

- Required `--file`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### strategy-book run

Runs an installed strategy's book from its controls, or reuses an identical saved result.

- Required `--file`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

## Evidence and CRO

### analyst-reads set

Relays the person's answer on who reads a review's Analyst bundles; it stands for later reviews within the limits of the question they answered.

- Required `--bundles`, `--mode`.
- Optional `--person-said`.

### analyst-reads show

Shows how the lead reads a review's Analyst bundles, the person's standing answer, and the bundle count it covers.

- Optional `--bundles`, `--analyst-reads-bytes`, `--dir`.

### bundle prepare

Writes or continues a specialist's complete bundle in its own directory; names its answer file.

- Required `--role`, `--dir`.
- Optional `--unit`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--task`, `--tryout-ranking`, `--update-publication`, `--update`.

### bundle submit

Submits an agent's answer to its bundle; the Host accepts it or names each problem.

- Required `--file`, `--dir`.
- Optional `--key`.

### committee ask-daily

Offers the person's Daily committee question without changing the workspace setting.

This command has no command-specific arguments.

### committee daily

Sets the person's relayed committee choice for later Daily dates without a floor, where off offers the PM's view and a committee on request, while existing floors continue to their reports and first use convenes its own committee.

- Required `--enabled`.
- Optional `--person-said`.

### committee open

Opens the investment committee on a date's published positions, or reads the one open; offers each member's bundle, which `bundle prepare` writes into a new, empty or matching directory.

- Required `--update`.

### committee show

Shows the committee's floor: its stage, members, tension points and the messages a member has not seen.

- Required `--update`.
- Optional `--key`, `--role`, `--seen`, `--wait-seconds`.

### committee submit

Sends one member's message to the committee's floor, checked by its rules.

- Required `--key`, `--file`, `--role`, `--update`.

### evidence continue

Admits one more bounded source-reading session over a prepared packet, as a Task.

- Required `--continues`, `--spans`, `--session-limit`, `--task`, `--window-limit`.
- Optional `--unit`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`.

### evidence documents

Lists the workspace's retained SEC documents, newest first, a page at a time; fetches nothing.

- Optional `--page`.

### evidence export

Exports a published CRO review with its dossier and verified evidence spans.

- Optional `--citation-entity`, `--citation-page`, `--citation-unit`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--prior-review`, `--result`, `--review`, `--update-publication`, `--update`.

### evidence install

Installs an Evidence source package in the running Host as a Task: its environment, model, acquisition, index and publication; served at once.

- Required `--setup`.
- Optional `--person-said`.

### evidence ledger

Reads a book's issuer-topic reading ledger from its sealed packets, twenty groups a page.

- Optional `--receipt`, `--study`, `--handoff`, `--page`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`.

### evidence packet

Delivers one prepared evidence packet for an Analyst, whole, in parts or as a chosen detail.

- Required `--task`.
- Optional `--context`, `--budget`, `--part`, `--detail`, `--unit`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`, `--view-entity-id`, `--view-from`, `--days`, `--view-to`, `--view-topic`.

### evidence preview

Previews a book's evidence preparation: scope, sources and prerequisites; no Task or acquisition.

- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--recovery-task-hash`, `--recovery-task-id`, `--result`, `--update-publication`, `--update`.

### evidence quote

Opens filings a search found, or places a company on its list by a sentence its filing holds letter for letter.

- Required `--file`, `--search`.

### evidence refresh

Requests an evidence refresh; the product runs no model, so use `bundle prepare`.

- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`.

### evidence run

Prepares Evidence for a book or the five-minute trial's ranked holdings as a Task: acquires, reads and seals sources; no findings.

- Optional `--as-of`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--preparation`, `--recovery-task-hash`, `--recovery-task-id`, `--result`, `--tryout-ranking`, `--update-publication`, `--update`.

### evidence search

Asks the SEC's own full-text search which filings of a list of companies hold a phrase, and reads when each was accepted; opens the text of none.

- Required `--file`.

### evidence select

Records which published analysis a book's review reads; refuses one that is not eligible.

- Required `--analysis`.
- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`.

### evidence show

Shows a book's Evidence and CRO state, from preparation to published review.

- Optional `--citation-entity`, `--citation-page`, `--citation-unit`, `--detail`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--review`, `--update-publication`, `--update`, `--view-entity-id`, `--days`, `--view-topic`.

### evidence submit

Submits an Analyst's answer to a prepared packet; accepted findings publish as a Task.

- Required `--file`, `--context`, `--task`.
- Optional `--unit`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--tryout-ranking`, `--update-publication`, `--update`.

### evidence-consent set

Sets the consent to official SEC acquisition: documents per issuer, in all, and bytes.

- Required `--per-issuer`.
- Optional `--bytes`, `--documents`, `--person-said`.

### evidence-consent show

Shows the consent to official SEC acquisition and the budget it admits.

This command has no command-specific arguments.

### review dossier

Delivers a book's CRO dossier and answer contract, in parts when it is large.

- Optional `--budget`, `--part`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--dossier`, `--read-at`, `--update-publication`, `--update`.

### review finding

Delivers one CRO finding with its verified cited evidence.

- Required `<finding>`.
- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--dossier`, `--review`, `--read-at`, `--update-publication`, `--update`.

### review request

Requests a CRO review of a book; the product runs no model, so use `bundle prepare`.

- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`.

### review submit

Submits a CRO's answer to its dossier; accepted risks publish as a Task.

- Required `--file`, `--dossier`, `--policy`, `--schema-hash`.
- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--read-at`, `--update-publication`, `--update`.

## Data and updates

### automation set

Set --enabled with --packages to schedule updates, or --capital-usd with --package to declare one book's capital for the committee.

- Optional `--person-said`.
- Supply one set of arguments (`--enabled` and `--packages`) or (`--package` and `--capital-usd`).

### automation show

Shows whether the daily research update is on, its packages and next due time.

This command has no command-specific arguments.

### calibration plan

Plans calibration of a package's Portfolio input from a published score snapshot; fits nothing.

- Required `--snapshot`, `--package`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### calibration run

Prepares a package's Portfolio input from a calibration plan as a Task, or reuses it.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### calibration show

Shows a calibration Task, or a strategy's latest, and the Portfolio input it published.

- Optional `--package`, `--task`.

### data-update confirm

Approves a proposed data change by plan hash, admitting its Task; `run` then applies it.

- Required `--plan`.
- Optional `--later`, `--person-said`.

### data-update plan

Plans a data update: due source checks, Data and Feature upkeep, any membership change; fetches nothing.

- Optional `--recovery-task-hash`, `--recovery-task-id`.

### data-update run

Runs a planned data update as a Task, within the workspace's network access.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### data-update show

Shows the workspace's data state and the latest data update Task, or the one named.

- Optional `--task`.

### direction keep

Keeps the person's own words on how research should go from now on, which every later research is handed as it opens; it grants nothing and starts nothing.

- Required `--said`.

### direction list

Lists what the person said of how research should go, in their own words: the directions that stand, the newest first, and those they took back.

This command has no command-specific arguments.

### direction take-back

Takes back a direction of the person's, by their own words: no later research is handed it, and it stays in the record.

- Required `--direction`, `--said`.

### experience about

Corrects what a recorded lesson is about, so that later work on the same finds it: the list given takes the place of the one it has.

- Required `--about`, `--lesson`.

### experience brief

Reads what to know before new work on a goal within a token budget at the chosen time, with current decisions and lessons ahead of saved reviews and the goal's own reviews ahead of reviews from goals of the same kind in the workspace.

- Required `--goal`.
- Optional `--budget`, `--known-at`.

### experience class

Reads every trial of a trial's class, across goals, workspaces and agents, as known at a time: each member and its measures, each metric's spread and the search's size.

- Required `--of-trial`.
- Optional `--known-at`, `--width`.

### experience list

Reads saved reviews alongside recorded trials, measures, conclusions and lessons.

- Optional `--hypothesis`, `--method`, `--from-workspace`, `--goal`, `--limit`.

### experience recall

Recalls the experiences best by relevance to a query, recency and importance in a workspace, as known at a time, each with its text, its trials' classes and any cited fact that no longer stands; until the retrieval models are installed, from its full-text half alone, naming the missing vector half and its install.

- Required `--query`.
- Optional `--known-at`, `--limit`, `--from-workspace`.

### experience record

Records a review's note on an ended trial or Task, or on a goal, with its verdict; the Host renders the note into an experience, and each of its lessons stands by itself.

- Required `--file`, `--reviews`, `--verdict`.

### experience research

Reads a goal's research whole, as known at a time: its question, what it taught, and each strategy file or study tried for it, in order, with what it came to and the mark it had to pass; without a goal, the tries made for none.

- Optional `--known-at`, `--goal`.

### experience sql

Answers one read-only SELECT, as `data ask` does, over the history's views and the market's.

- Required `--statement`.

### experience weigh

Records what a later work or lesson found of an earlier lesson: that it says the same or stands apart after all, or that what it says holds or fails there, and why.

- Required `--by`, `--found`, `--lesson`, `--why`.

### history list

Lists past studies, installed results, updates and CRO reviews, a page at a time.

- Optional `--as-of`, `--cursor`, `--entry`, `--kind`, `--limit`, `--binding`, `--input`, `--package`.

### input confirm

Confirms a planned research input capture, which seals a new input version as a Task.

- Required `--plan`.
- Optional `--person-said`, `--recovery-task-hash`, `--recovery-task-id`.

### input list

Lists each research input and its versions, naming any that cannot be read.

This command has no command-specific arguments.

### input plan

Plans sealing a new version of a research input from the local sources; no network.

- Required `<input>`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### input show

Shows an input capture Task and the input version it published.

- Required `--task`.

### issue confirm

Records a data issue's option; for a company the book holds, on a person's yes or grant.

- Required `<case>`, `--evidence-hash`, `--option-hash`, `--option`.
- Optional `--grant`, `--person-said`.

### issue delegate

Grants automation the right to confirm one option for a preparation blocked on data review.

- Required `<case>`, `--evidence-hash`, `--option-hash`, `--option`, `--task`.
- Optional `--person-said`.

### issue list

Lists data issues with evidence, options, decisions and grants by page or exact case.

- Optional `--case`, `--cursor`, `--limit`.

### issue preview

Previews one data-issue option's consequences; nothing is applied.

- Required `<case>`, `--evidence-hash`, `--option-hash`, `--option`.

### issue revoke

Revokes a data-issue grant by its hash.

- Required `--grant`.
- Optional `--person-said`.

### portfolio-update plan

Plans a Portfolio update that settles observed sessions for an installed package; fits nothing.

- Required `--package`.
- Optional `--through`, `--prepared-input`, `--recovery-task-hash`, `--recovery-task-id`.

### portfolio-update run

Runs a planned Portfolio update as a Task, or reuses the identical published one.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### portfolio-update show

Shows a Portfolio update Task, or a strategy's latest, with the book it published.

- Optional `--package`, `--task`.

### preparation confirm

Starts a planned workspace preparation: the CLI starts one under the workspace's first-use goal, or resumes one under a person's grant.

- Required `--plan`.
- Optional `--grant`, `--person-said`, `--recovery-task-hash`, `--recovery-task-id`.

### preparation plan

Plans first-use workspace preparation, or recovery of a stopped one; acquires nothing.

- Optional `--recovery-task-hash`, `--recovery-task-id`.

### preparation preview

Shows what a running preparation has so far: its universe, then a preliminary market view over the listings loaded; never an input.

- Optional `--task`.

### preparation show

Shows the latest preparation Task, or the one named, and the inputs it published.

- Optional `--task`.

### record list

Lists everything done in the workspace, the last moved first and a page at a time: each entry's id and title, what was asked, what it came to, what it taught, how it stands and how many files it tried.

- Optional `--cursor`, `--limit`, `--kind`, `--state`, `--words`.

### record show

Shows one entry whole by its id, or the id's last eight characters: what it rests on, what was not done, what it taught, what comes next, and where it stopped with the request that goes on; with --export, its report as one page too.

- Required `<id>`.
- Optional `--export`.

### research-update plan

Plans the stages a running strategy needs through the latest completed session or the close before the trade date given by --date, with --package to name one of several strategies.

- Optional `--through`, `--date`, `--recovery-task-hash`, `--recovery-task-id`, `--package`.

### research-update run

Runs a planned research update as one Task, or reuses the identical completed one.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### research-update show

Shows a research update Task, or a strategy's latest, with the book it published.

- Optional `--package`, `--task`.

### score plan

Plans scoring of a package's models for a formation session; nothing is scored yet.

- Required `--package`.
- Optional `--component`, `--session`, `--recovery-task-hash`, `--recovery-task-id`.

### score run

Runs a planned scoring as a Task, or reuses the identical published score.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### score show

Shows a scoring Task, or a strategy's latest, and the score snapshot it published.

- Optional `--package`, `--task`.

## The workspace's care

### backup list

Lists the kept backup generations and the backup root; makes none.

This command has no command-specific arguments.

### backup run

Backs up what the workspace cannot rebuild, outside it, keeping the newest generations.

- Optional `--keep`.

### cpu-budget set

Sets the CPU budget (auto or a core count) or how many Tasks may wait.

- Optional `--cores`, `--running`, `--queue`.

### cpu-budget show

Shows the CPU budget, the machine's load and how many Tasks may wait.

This command has no command-specific arguments.

### host stop

Stops this workspace's Host at safe points and retains Tasks for resumption.

This command has no command-specific arguments.

### incident list

Lists the supervisor's incident records, open first, with what was done about each.

This command has no command-specific arguments.

### incident remediate

Performs one remedy the Host offers for an open incident: cancel, recover or re-plan.

- Required `<incident>`, `--remedy`, `--task`.
- Optional `--expected`.

### network set

Turns this workspace's network access on or off.

- Required `--enabled`.
- Optional `--person-said`.

### network show

Shows whether this workspace may reach the network and what decided it.

This command has no command-specific arguments.

### storage cap

Shows the operator storage cap, its automatic estimate and free disk.

This command has no command-specific arguments.

### storage confirm

Applies a storage clean-up plan: deletes the Panel chunks or missing workspace it names.

- Required `--plan`.
- Optional `--person-said`.

### storage pin

Refuses: a research input takes no pin and the retrieval store keeps no evidence index.

- Required `--binding`, `--pinned`.
- Optional `--person-said`.

### storage plan

Plans a storage clean-up of Panel chunks, and one of each missing workspace, to confirm.

This command has no command-specific arguments.

### storage rebuild

Deprecated: refuses; the retrieval store keeps no evidence index.

- Required `--index`.

### storage set

Sets the workspace storage cap to auto or a positive whole byte count; preserves retained work.

- Required `--cap-bytes`.

### storage show

Shows storage use, evidence bytes, pending clean-up and missing workspaces.

This command has no command-specific arguments.

### upgrade acknowledge

Records the installed identities you saw on the upgrade overview, by their set hash.

- Required `<upgrade-set>`.

### upgrade show

Shows what the installed upgrade changed: saved studies, reviews and waiting Tasks.

This command has no command-specific arguments.

### usage-reading set

Turns reading the bound agent Sessions' usage on or off for this workspace.

- Required `--enabled`.
- Optional `--person-said`.

### usage-reading show

Shows whether the Host may receive and read native agent telemetry, and what it keeps.

This command has no command-specific arguments.

## The CLI itself

### event declare

Records an event this client declares about its own work in the activity feed.

- Required `--file`.

### operation list

Lists every operation with its required and allowed fields, and the request schema.

- Optional `--schema-operation`, `--package`.
