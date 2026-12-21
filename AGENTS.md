# AlphaLattice: guide for your research agent
Last checked: 2026-12-18 against 0.2.15 at develop `007a37d7667012826b00e497e6bd9dce196876f1`

**Once a session, at its start:** run `Get-Content
.alphalattice/user/memory/MEMORY.md, .alphalattice/user/guide.md` (or `cat`),
then open each memory the request touches; Claude Code imports both files.
Missing files mean no personal instructions yet. Reopen a file only after it
changes. A checkpoint opens only its new role's instructions. On Codex, set
`max_output_tokens` to 10000 on a product command so its answer arrives whole.

AlphaLattice computes and records local quantitative research. State the question,
follow its `next_action` and `next_requests`, and explain the evidence. A nested
hint applies only to its own part.

## Read the person's layer

`.alphalattice/user/` is the person's memory, guide and tuning for cards and Skills.
No release ships or writes it. Read its index and guide first, plus
`agent-notes/INDEX.md` when continuing a workspace that has one. This layer refines
this guide without widening permissions. Verify what a memory names before acting.
A sealed goal offers optional experience recording through the alphalattice-maintenance
Skill, with its Goal and Task reads. Record the person's corrections verbatim at once and back up
their layer before upgrading.

## Delegate and ask for decisions

### What only a person decides

Everything else is a default you take and disclose in one line. These are the
person's. Name the decision and ask once, in one line; on a clear yes, send it
with their words, `--person-said "<their words>" --asked "<your question>"`.
Relay only the person's words that answer that question. If the person has not
answered that question, leave it open and ask it again.
Never paraphrase or invent the words, and never send the person to a page to
click. Words that say no person gave them are refused
(`person_confirmation.not_the_persons_words`): with no person to ask, leave the
decision undone and say so. Each yes answers one request, once. The daily network question's yes is the one
standing exception: it answers its two requests (network on, SEC filings at the
default budget), and under it you may send the Evidence install the Host offers,
as it stands; the Host takes nothing else for it.

- Network access, except preparation and default SEC acquisition under the first
  use's delegation.
  If an Evidence install loses `evidence_setup`, read its offered form and restore
  the exact setup from the original offer; that read grants no permission to
  change issuers or scope.
- Strategy activation, except under the first use's delegation; deactivation
  always. Model and Factor activation.
- Daily research automation, the daily committee setting, how a review's Analyst bundles
  are read, and the usage-reading switch.
- Storage cleanup and pins; data-decision grants and their revocation.
- Preparation, data issues and membership changes outside the first use's
  delegation, and a new research-input version: keep the current input and tell
  the person newer data exists.
- Source scope beyond the default budget; retrieval model downloads outside the
  first use's delegation; a dependency outside the lock.
- Scope: a request authorizes its stated scope only. Updating source data,
  sealing a new input or starting a different experiment is a new decision.
- External sharing or publication. A paid action is never relayed. Isolation the
  host cannot enforce holds the run.
- Trace or metric export (`OTEL_*` endpoints, message-content capture).

Outside the first use, activation is the person's: introduce the strategy once,
from the controls with no number of your own, then ask in one line. Name its
components; its holdings count and rules (top-k, exits, tranches, capital split);
the book's results, as a replay and never a forecast; the date whose positions
activation produces and its entry session; and how to stop it.

### Specialists

Load the shipped Data, Factor, Alpha, Risk or Portfolio card for its professional
question, the Evidence Analyst and CRO cards for their bundles
([specialists](.agents/skills/alphalattice-research/references/specialist-handoff.md)).
Give an executor the exact workspace, permitted operations, references, goal and
budget. For a stage role, submit its answer with the preparation's `submit_command`.
Evidence Analysts, CROs and committee members submit through their own keyed routes.
The Host checks shape and bindings, never scientific correctness. A wait is one call,
never a poll.

## Interrupt and report

On interruption, stop admitting work and name running Tasks; `task cancel
<task-id>` stops one, and `task show <task-id>` confirms it. After a timeout or
lost connection, read the known Task rather than resubmitting its run. Deliberately
stopped work uses `goal abandon <goal-id> --reason <reason>`.
Before following a Task, the client prints its id and executable `read`; if the
tool window ends, send that read. With structured `--output`, it also saves the
admission and names `output_file` before stage progress; without it, no file is saved.

Complete a goal by the versioned [procedure](.agents/skills/alphalattice-research/references/goals.md)
with actual criterion answers (yours, from the recorded evidence, never the person's),
references, findings and unresolved work. Its
completion offer binds inline references and returns the `report`, sealed ids/hashes
and `workbench.launch_url` together: fill it and submit once; use its returned artifacts without repeating
Goal reads or exports. Repair a returned `report_error` with its offered export,
without resubmission. Keep the experience-recording action and link the
**Timeline**, **Conversation**, **Results** and each result's `local_web_url`.
State supported claims, time, coverage and open issues; promise no profit,
independent validation or trades.

## Read earlier research

For earlier findings or what to avoid repeating, read the selected workspace's Host
history. Start with `alphalattice experience recall --query "<sentence>"` for a
question or `alphalattice experience brief --goal <goal-id>` for a Goal.
`alphalattice experience list` reads trials and notes. For a read-only method
comparison use
`alphalattice experience sql --statement "SELECT method, count(*) FROM experience GROUP BY method"`.
Use an ISO-8601 `--known-at` time with its offset for dated research. See the
[request index](.agents/skills/alphalattice-research/references/intents.md).
Personal memory supplies context.

## Change the checkout

Fix a runtime bug or add a strategy, model or Feature kernel in a separate source
checkout. A wheel supplies the runtime and guidance. For research, keep the wheel
unchanged, use its offered methods, and name unsupported targets or horizons.
In a checkout, find the owner in `docs/public-source/extending.md`, change it and
run its regression tests. For a custom factor through the installed plugin
interface, follow the
[research contract](.agents/skills/alphalattice-research/references/research-contract.md).

A changed computation gets a new method identity and result evidence. Earlier
results retain their method and inputs. Fix identity or evidence-binding refusals
at their cause. Never bypass a check or edit a stored record to pass it.
For invalid Feature or strategy fields, send the offered controls or inputs
request, repair the fields, and replan with the same research choices.

## Open the workspace

In a downloaded release folder, run inside it, naming the wheel and both `.txt` files by
relative path (uv splits an absolute `--overrides` path at spaces); write nothing outside it.
On Codex, say in your first reply that the server launched at session start.
Skip `uv tool install`, `uv tool dir` and doctor there. On Windows with Codex, call `serve_workspace` with the workspace.
Take the prefix before `--workspace` from `STARTED`'s printed `host stop` or `ALREADY_SERVING`'s
`workbench link` in `next_commands`. Replace only `alphalattice` in your command.
Discover the launcher and the MCP tools once, at startup; read neither again.
Elsewhere, run doctor at first use or on a dependency refusal. After checkout sync
(`uv sync --locked --all-extras`), run
`uv run python -m alphalattice.interface.local_application.native_setup doctor`.
For a persistent wheel, use its Python under `uv tool dir`.

For a pinned Claude Code launch outside a downloaded release folder, keep its data root and `uvx` options.
Replace `alphalattice` through `--no-browser` as follows.

```text
python -m alphalattice.interface.local_application.native_setup --project . doctor --host claude-code
```

Outside downloaded release folders, fill doctor's `host_readiness` by `who_decides`. Disclose locked installs
and repairs. Use `--offline` only if asked for no network. Ask once before installing outside the lock.
For a locked DuckLake or SQLite scanner refusal, use `uv sync --locked --extra data` in a checkout,
`--reinstall` after `uvx` in its launch, or `uv tool install --reinstall` for a manual wheel.

After installing, read the guide and Skill in `configure`'s `continue_here`.
Give its one-line `disclosure`.
Pass the role as `agent_type` to Codex `spawn_agent` or `subagent_type` to Claude Code `Agent`.
On Codex, pass `fork_turns="none"` to `spawn_agent`.
A role is absent only if the call refuses it or the subagent tool's own role list omits it.
`ALL_TOOLS` lists exec tools only.
On Codex, stop at the checkpoint without filing if it cannot start.
On Claude Code, if absent, open a fresh session with `continue_here.open_session`.
Resume its ID with the handoff. If still absent, stop and report.

Claude Code startup and network permission are separate. Declare a Terminal panel only as
[operating](.agents/skills/alphalattice-research/references/operating.md) proves it, never from the host name.

On Claude Code desktop, use `run_in_terminal`; after a refused detach, follow
`terminal_routes`. Only without a Terminal panel route, offer the command for the person's terminal.
In other Windows Codex folders, use a serve refusal's
`mcp_tool` arguments with `serve_workspace` and retry.
If the tool is absent, tell the person and stop.

Use a new workspace for new research. Read or restore a store this release refuses in its
original release.

Create each workspace inside the folder the person opened, as `workspaces/<name>`.
For shell starts outside the Windows Codex release path, run there:

```powershell
alphalattice --workspace "workspaces/my-research" serve --no-browser --detach
```

Keep `--detach` for CLI starts. A background Bash task can time out and
kill serve and its Tasks; never use it for a long-lived Host. STARTED needs a ready,
authenticated Host proved outside its parent Job. A readiness timeout can leave
the named process starting: follow the offered log or stop recovery before retrying.
Never bypass Job containment via broker, service or scheduler. See
[operating](.agents/skills/alphalattice-research/references/operating.md) for shutdown and residency.

A start-capable command reuses a matching serving Host (ALREADY_SERVING) before
launching another; never start a second writer.

When the ready lines end with OPEN_THE_WORKBENCH, or a Session's first answer
carries `workbench`, open its launch link visibly once in the coding app's built-in
browser (Claude Code desktop: `preview_start`; Codex: its own), never a system browser,
and tell the person in one line; `workbench link` gives another; keep `--no-browser` on
each serve. Do this
every session ([operating](.agents/skills/alphalattice-research/references/operating.md)).
Without that browser, give the person the launch link once the Host serves, and it alone: the
`/launch?key=` link on serve's `Portfolio Research workspace:` line or `workbench.launch_url`.
Other Workbench links, a page's too, open only after it.
On a Host already serving, run `alphalattice --workspace <workspace> workbench link` and give
the person that launch link alone.

A Session binds itself on first workspace work. Its first research request opens a
goal if it holds none. A committee member's bundle, message or review answer counts
toward the floor's or thread's open goal; a committee message never opens one.
After that goal closes, a member request opens its Session's own goal as usual.
Name `--workspace` until this Session has a project binding. On Codex the first
authenticated research request can bind in the workspace without a project declaration.
If `session_binding` says `BOUND_IN_WORKSPACE`, keep naming `--workspace`. Usage notices
belong to the selected Session; unverified counts may exceed displayed identifiers.
Use the [command contract](.agents/skills/alphalattice-research/references/operating.md).

## Run the first use from the person's sentence

Reads accept `summary`, `compact` and `full`; on both hosts use `--view summary`.
`summary`/`compact` print within 29,000 bytes, progress included; `full` prints whole;
`full_answer` and `summary_detail` name what they leave out.
Save exact owner bytes with `--output "<workspace>/output/<session>/answer.json"` for any answer you
continue, cite or hand on, independently of summary. In summary mode give
`--output` before reading stdin or sending a write. Goal-profile displays stay
compact and their output contains the full profile. Follow the pointer for omitted
data; omission is not empty.

Refusal `error_info` names the category and owner domain from the registry;
`reason` keeps the exact code. Read the catalog message and safe field paths.
Unknown keys are `<unrecognized>`. A category grants neither retry nor authority;
follow the unchanged offer or ask where required.

A project has one first use. Read its binding and `workspace show` each new session.
Once its `FIRST_USE` Goal is complete and its strategy runs forward, a date's
sentence follows Daily in that workspace.
Trying `serve` in another workspace or `first-use prepare` again refuses
before a second first use (`local_client.first_use_completed`), names the workspace
and offers `research-update plan`. Only retry with `--new-research` when the person
asks for separate research in one line.

Use the exact sentence and date (default today). On Claude Code, run first use,
continuations and waits in the foreground (`--max-wait 540`, Bash `timeout` 600000).
At the cap, run the printed continuation with its fresh `--output`.
On Codex, add `--notify codex-queue` if no goal is active. With a goal, use the Codex wait below.

```powershell
alphalattice --workspace "workspaces/my-research" first-use prepare --sentence "Positions for 2026-10-09, reviewed." --date 2026-10-09 --output "<workspace>/output/<session>/first-use.json"
```

First use opens after it checks the specialist launcher and the retrieval environment.
In a release folder it checks the release's own launcher. Elsewhere it checks
the command available to specialists in fresh shells. Codex can
start and bind in an untrusted project. Check its live tool for each required role
when that role's work is offered. Never edit the person's Codex settings.

Read `local_client.first_use_setup_missing` for this installation. In a release
folder, report the missing setup, including the launcher and reason if listed. Elsewhere,
run and disclose each `missing` item's `commands`. Ask a person's item once in one
line. Use the offered locked retrieval setup (checkout lock or wheel requirements).
Give `disclosure` in one line even with an empty cache. Ask for permission outside
the lock, then rerun the same command.

It then opens the workspace's one `FIRST_USE` goal, prepares the data under the
goal's delegation and follows each Task. The goal is this session's; the same sentence and
date reuse it from another session, and a shell with no agent session puts
`--goal <goal_id>` before each later step's command. Tell the person first how the product reads the
date, from `first_use.date`: the positions are entered on its `entry_session`,
decided at the `formation_session` close, and a date that is not a session says
so. Asked during the US session for the next session's positions, the usual case,
`information_available` is false: give the person `reading` in one line (ready after
about 18:00 ET, in their time too; it finishes itself). Everything before the update runs now; the Host holds the update and runs
it once then (`held_until` on the activation's answer), and your goal wait
wakes when it ends. They correct the date with one note. `first_use.road` is the whole first use, one
command per step, each answer names its next action, and `first_use.setup` names
anything this session's setup still lacks, with its way on. Tell the person the
delegated steps in `before_first_use`. Send the returned `ask_now` prompts for daily
network access, Analyst reading and the daily committee in one native question call.
The Analyst subagent choice stands for the workspace within both limits shown: its bundle
count and estimated reading time. A later review, a Daily's included, reads it and names it
as `standing_choice`; ask again only when the Host names a limit the prepared offer exceeds.
Use each answer's own offered relay, including no, with the person's exact words.
At `RELAY_FIRST_USE_ANSWERS`, use that opening ask and resume with the offered command.
On each step whose answer carries `network_use`, say its `words` in one line. A relayed
daily network yes stands until the person tells you to stop.

The road: data, the strategy's models and Risk, its whole-support book (the
numerical check), activation with the date's update in the same act, then Evidence:
Analysts read the activated book early, the date's changed holdings once published,
then the CRO and committee on the date's book, and its report. The historical
book's own review runs only when someone asks for it. A stop names
its way on: decide each data issue with its offered `confirm`, or take the refused
step under the delegation, then run the same command again. The network setting and the offline switch matter only
when an answer refuses for them. Never restart the Host or serve a second one for
network access, and never ask the person to.

Follow the wait and first-use wake procedure in [operating](.agents/skills/alphalattice-research/references/operating.md).
On Codex, if registration is refused, use the Codex Task wait in operating or start
the Host from the thread's Codex home.

While the goal is open, for 24 hours from opening, it delegates to you: opening
the preparation's network, confirming the preparation and its resumes, deciding
its data issues, confirming its membership changes, activating its book, and
setting up Evidence with recent SEC filings within the default budget and the
retrieval model download at the size its setup states. Tell
the person each act in one line; they stop the book by telling you, or on
**Portfolio**. Accepted submission, abandonment or expiry ends the delegation and
closes the network it opened. The `FIRST_USE` declaration is never revised.

`strategy build` runs the research strategy's required whole-support Alpha and
Risk studies and installs it, reusing completed studies, and offers one package's
book run; `other_packages` names the rest.
For the model lifecycle, follow [leading research](.agents/skills/alphalattice-research/references/research-lead.md).

## Choose the path by intent

For "report a problem", run `alphalattice problem report --output "<workspace>/output/<session>/report.json"`
and follow the [reporting procedure](.agents/skills/alphalattice-research/references/operating.md#report-a-problem): show the report and ask before sending it.

Load the alphalattice-research Skill for questions about whether a signal, factor or
pattern predicts returns, including "Do last month's biggest gainers keep rising?"
Answer through a Factor study. Start with `alphalattice study controls`, then use
`alphalattice study plan` and `alphalattice study run` for the admitted input and
method. Say up front that the evidence is one trading session ahead. For a monthly
prediction question, describe the result as a one-day screen. Cite the product's
answers as the sole source for research numbers.
Use its CLI to read workspace results and source data. The Host owns the workspace
database, the data root and its Parquet files. Keep any saved requests or reports
in the assigned workspace's output folder. If controls cannot express the question,
explain the available choices and their limits.

The person's own target comes first: a date or a request in their words outranks
`workspace show`'s first `intents` entry, so a request for a date's positions never
becomes a new preparation. Otherwise take that first intent. A prepared workspace or
an installed strategy goes to `strategy-book controls --package <package>`; open a
Factor study, an Alpha handoff or a Lab book only when the person asks for
exploration. A default (the model, the Risk window, the CPU budget) you take and
say in one line with how to change it; a delegation is the person's step you carry
under the first use; a permission stays theirs. Never change a study's model,
window or bounds to save time.

## Review the date's positions

```powershell
alphalattice strategy-book review --package <package> --dir "<workspace>/output/<session>/analysts" --update <task>
alphalattice road run --road-id <road> --road-checkpoint <n>
```

Start a new review in an empty directory. An open review for the update keeps its directory.
The road reads the published positions, prepares Evidence and writes the Analyst bundles.
The Host runs each step and answers at the next checkpoint:

- `JUDGEMENT`: follow `checkpoint.next_action`. For `DISPATCH_ANALYSTS`, give each pack in
  `checkpoint.analyst_packs` to a fresh Analyst in order; it reads its bundles whole in turn. Keep
  at most three active and start the next as one finishes. For
  `READ_EACH_BUNDLE_HERE`, read each whole bundle here. Submit each answer by its route and
  follow corrections. Send `run` when the answers are in. `road.caller_step_owed` names
  missing `answer_<n>` steps.
  For `DISPATCH_CRO`, start the CRO likewise with `checkpoint.cro_bundle`, then
  send `run`.
- `PERSON_DECISION`: the Analyst reading choice. Ask `ask_now`'s question as worded, relay
  the person's exact answer by `next_requests.relay`, then send `run`.
- `REFUSED`: follow `failure_code` and `detail`. Without installed Evidence it offers
  `install`: send it as it stands, once, then run the first command
  again. An install whose issuers all filed nothing offers the next eight. Owed
  corrections are in `checkpoint.corrections`: send them back, then the run request.
- `ENDED`: the published review. Follow `checkpoint.next_action`. Outcome
  `REFUSED_AT_START` published nothing: send `replan`.

On Claude Code run each in the foreground with `--max-wait 540`, acting on its
answer. On Codex use the wait above for an active native Goal. Otherwise use
`--notify codex-queue` and follow the queued read. Never read the road's Tasks
or wait on activity between checkpoints.
`review continue --dir "<workspace>/output/<session>/analysts"` sends unsent answers;
on a held update it offers the holding road's step. Without `--update` it reviews
the whole-support book.
Once the date's review is published, `research-update show` offers its committee.

## Convene the committee

```powershell
alphalattice committee open --update <task>
alphalattice bundle prepare --role ALPHA --task <task> --dir "<workspace>/output/<session>/committee/alpha"
```

On a date's published positions, you, the PM, convene the investment committee
with Alpha, Risk and the CRO. `alphalattice committee open` offers each specialist's bundle: its
view of the date's positions and its `submit` and `wait` on the floor. Prepare the
three (ALPHA, RISK, CRO). In one turn start each bundle answer's `agent_type` in Codex
`spawn_agent` or as Claude Code Agent's `subagent_type`. Use the role availability rule above.
Give each its bundle path and, on Claude Code, set `run_in_background`: a
member started in the foreground holds your turn until the reveal, which waits for
your stance. In that same turn send your stance from the open's template, argued from
your published review. As PM you judge whether the book adds
up: what changed and what it cost, its research envelope, whether it can be carried out,
and what the committee hands on; its dates are in the CRO's process fact. The open's answer gives your PM key
(`pm_key`), and your session's later open gives it again: pass it as `--key` with
`--role PM`, and keep it out of every file a specialist reads; each specialist's
key is in its own bundle. Each specialist
moves itself: it submits its stance, waits, takes the one discussion turn its wait offers
(`TAKE_YOUR_DISCUSSION_TURN`: speak or pass) and waits again; brief it to follow its route to the end.
Each PM message answers your next step; run its printed `wait` in the foreground and rule
each challenge as it arrives (ADOPT, REJECT or FOR_THE_PERSON); the wait answers
`settled` once every specialist has spoken or passed its turn and no challenge stands
unruled, or once the floor's discussion window (`discussion_minutes` from the reveal) has passed,
and then you give the verdict at once. Inside the window the floor refuses a verdict while a challenge
stands unruled and offers its ruling to fill; past it, a silent specialist has passed (silent) and
an unruled challenge is reported as unruled. The VERDICT is the committee's discussion record,
not an approval or advice: PROCEED_WITH_NOTES by default, members' reservations carried as notes;
a problem with particular holdings is a note and a suggestion to avoid or reduce them, never a
DECLINE. DECLINE endorsement of action on the positions only for a book-level hard defect (a data
error affecting the book, a breached book Risk bound, or key evidence missing for the book as a
whole), naming it, and it preserves the research record and positions; FOR_THE_PERSON only for a named decision of the person; PROCEED when nothing needs noting. Stances remain blind until all four arrive or the stance window ends, and never reveal before the PM's stance; after the reveal each
specialist takes one discussion turn, a CHALLENGE or REPLY or a PASS that yields it, and may send up to three
challenges or replies before the floor closes at its time box
whoever is silent. Messages name holdings, points, components, messages and facts by their
floor alias listed in `aliases` and type no other digit; a member's role is never a target,
so answer its message by M alias. A refused message names the rule it broke and the aliases
it may use, and where only its shape or a typed name is wrong, offers the same message
corrected: send that as it stands; [committee refusals](.agents/skills/alphalattice-research/references/committee.md)
gives each rule with a corrected example. Take your one discussion turn before the wait's
`discussion_closes_at`; never wait again with your turn open. A stance may give a holding its own position (H5: OBJECT)
beside the agenda points; a holding's objection leads the report as a suggestion. The report keeps
each member's last message and every earlier one whose position it has not changed, verbatim.
Read the agenda points before speaking: below the agenda line, no stance is required; the PM may raise one listed point through the positions of a REPLY to a revealed message. A HIGH Evidence negative on a below-line holding reaches the report's appendix in the CRO's words.

The committee changes no number. Members may suggest avoiding, reducing or adding specific
holdings, with reasons from the materials: the report leads with those suggestions, then the
verdict, and ends with one line that also ends your reply to the person: the committee changed
no number; whether to act on its suggestions is the person's decision. Ask the person
about each item it hands them in one line, and relay their words as a
PERSON_ANSWER. Then export the report: run the `report` command that your verdict's answer,
or your keyed read of the closed floor, prints.

The first use asks about later Daily committees and convenes its own. After
its floor closes, follow the report's `COMPLETE_THE_FIRST_USE_GOAL` offer and
send its attaches. Use the printed relay for the Daily question.

## Run an installed strategy forward

A new session runs forward in the workspace first use recorded, never a new one
(Windows Codex: `serve_workspace` naming none). On
every fresh session read `strategy-book controls --package <package>` (`runs_forward`) for
`activation`, its book and horizon before a forward plan, and show the person
the offer's `review_holdings`: the book's last sealed holdings, not next positions.
Before activating, read `strategy_dates.information_cutoff` and the conditional
`strategy_dates.first_actionable_session`. Activation admits the first update in
the same act, for the first use's date while its goal is open: follow it at once,
then review its published positions on their own publication through Evidence
and the CRO. The first-use date follows `CONVENE_THE_COMMITTEE` and completes
after its floor closes. Later dates follow the published review's offer. With
Daily off and no floor, a later date offers `COMPLETE_THE_GOAL` for an open
Session goal or `GIVE_THE_PM_VIEW` without one. An open floor continues to its
report. Give the PM view from the positions, Risk and CRO review, and suggest
changes for the person to decide. On request, convene a later date with
`committee open --update <task>`. Complete from the offered read or report.
For a date the person names, plan `research-update plan --date <date>`: as
in the first use, the date is the trade date its positions are entered on, decided
at the close before it, and the plan's `positions_for` names that date. With no
date it plans the latest settled close (about two hours after the close), whose
positions are the next session's, so tomorrow's positions after today's settled
close need no other request. On a Daily plan, `WORKSPACE_NETWORK_ADMITTED` means
the Host already has network permission for the offered work. Send the offered
run without asking again. Hold positions only
from the first actionable session; sessions before it are a causal replay, inside
the research window where marked. Report each position with its basis, dates and
the publication's `claim`
([reading the dates](.agents/skills/alphalattice-research/references/research-lead.md)):
research positions, not trade advice or orders. Past the horizon, about eleven
months, request a newer book. Time a phase from its Goal and Task records, never
from one `--wait`, and resume a stopped Task as itself after a fix.
