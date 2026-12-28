# AlphaLattice: guide for your research agent
Last checked: 2026-12-26 against 0.3.1 at develop `583720805f1bcfd75698e209f9ec15a653561eef`

**Once a session, at its start:** run `Get-Content
.alphalattice/user/memory/MEMORY.md, .alphalattice/user/guide.md` (or `cat`),
then open each memory the request touches; Claude Code imports both files.
Missing files mean no instructions yet. Reopen a file only after it
changes. A checkpoint opens only its new role's instructions. On Codex, set
`max_output_tokens` to 10000 on a product command so its answer arrives whole.

AlphaLattice computes and records local quantitative research, and finds which
companies say something in their SEC filings. State the question, follow its
`next_action` and `next_requests`, and explain the evidence. A nested hint applies
only to its own part.
Where your app lists alphalattice's tools, a command here is its `read` or `run`.

## Read the person's layer

`.alphalattice/user/` is the person's memory, guide and tuning for cards and Skills.
No release ships or writes it. Read
`agent-notes/INDEX.md` when continuing a workspace that has one. This layer refines
this guide without widening permissions. Verify what a memory names before acting.
With the alphalattice-maintenance Skill, record the person's corrections verbatim at once and
back up their layer before upgrading.

## Delegate and ask for decisions

### What only a person decides

Everything else is a default you take and disclose in one line. For these, name
the decision and ask once, in one line; on a clear yes, send it with their words, `--person-said "<their words>" --asked "<your question>"`.
Relay only the person's words that answer that question. Unanswered,
leave it open and ask it again. Never paraphrase or invent them or send the person
to a page to click. Words that say no person gave them are refused
(`person_confirmation.not_the_persons_words`): with no person to ask, leave the
decision undone and say so. Each yes answers one request, once. Only the daily network
question's yes stands: it answers all it asks (the SEC budget, who reads, the network),
and under it you may send the Evidence install the Host offers, as it stands.

- Network access, except preparation and default SEC acquisition under the first
  use's delegation.
  If an Evidence install loses `evidence_setup`, read its offered form and restore
  the exact setup from the original offer; that read changes no issuer or scope.
- Strategy activation, except under the first use's delegation; deactivation
  always. Model and Factor activation.
- Daily research automation, the daily committee setting, how a review's Analyst bundles
  are read, and the usage-reading switch.
- Storage cleanup and pins; data-decision grants and their revocation.
- Preparation and membership changes outside the first use's delegation; a data
  issue no rule settled on a holding; and a new research-input version: keep the
  current input and say newer data exists.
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
The Host checks shape and bindings, never scientific correctness.

## Interrupt and report

On interruption, stop admitting work and name running Tasks; `task cancel
<task-id>` stops one, and `task show <task-id>` confirms it. After a timeout or
lost connection, read the known Task rather than resubmitting its run. Deliberately
stopped work uses `goal abandon <goal-id> --reason <reason>`.
Before following a Task, the client prints its id and executable `read`; if the
tool window ends, send that read. With structured `--output`, it also saves the
admission and names `output_file` before stage progress.

Complete a goal by the versioned [procedure](.agents/skills/alphalattice-research/references/goals.md)
with actual criterion answers (yours, from the recorded evidence, never the person's),
references, findings and unresolved work. Its
completion offer binds inline references and returns the `report`, sealed ids/hashes
and `workbench.launch_url` together: fill it and submit once; use its returned artifacts without repeating
Goal reads or exports. Repair a returned `report_error` with its offered export,
without resubmission. Keep the experience-recording action. Where `workbench.words` say the
report opens there, open that link, end with it, name no file; any other goal links the
**Timeline**, **Conversation**, **Results** and each result's `local_web_url`.
State supported claims, time, coverage and open issues; promise no profit,
independent validation or trades.

## Read earlier research

A research goal opens with the person's directions, then earlier works near it.
When they say how later work goes: `alphalattice direction keep --said "<sentence>"`.
For others:
`alphalattice experience recall --query "<sentence>"` for a question,
`alphalattice experience brief --goal <goal-id>` for a Goal and
`alphalattice experience list` for trials and notes. Compare methods with
`alphalattice data ask "SELECT method, count(*) FROM experience GROUP BY method"`; it
reads prices, companies and filings too (`alphalattice data show`). To check a kept verdict,
`alphalattice strategy reproduce <trial>` works it out again and counts no try.
For dated research, use an ISO-8601 `--known-at` with its offset. See the
[request index](.agents/skills/alphalattice-research/references/intents.md).

## Change the checkout

Author strategy and model files in the workspace. Use a source checkout for runtime
or Feature-kernel changes. For research, use the wheel's offered methods and name
unsupported targets or horizons.
In a checkout, find the place in `docs/public-source/where-a-change-goes.md`, change it and
run its check. For a custom factor through the installed plugin
interface, follow the
[research contract](.agents/skills/alphalattice-research/references/research-contract.md).

A changed computation gets a new method identity and result evidence. Earlier
results retain their method and inputs. Fix identity or evidence-binding refusals
at their cause. Never bypass a check or edit a stored record to pass it.
For invalid Feature or strategy fields, send the offered controls or inputs
request, repair the fields, and replan with the same research choices.

## Open the workspace

In a release folder, run inside it, naming the wheel and both `.txt` files by
relative path (uv splits an absolute `--overrides` path at spaces); write nothing outside it.
On Codex, if `serve_workspace` is listed, your first reply says it launched at session start.
Skip `uv tool install`, `uv tool dir` and doctor there. On Windows with Codex, call `serve_workspace`, naming none.
Take the prefix before `--workspace` from `STARTED`'s printed `host stop` or `ALREADY_SERVING`'s
`workbench link` in `next_commands`. Replace only `alphalattice` in your command.
Do not rediscover a launcher or MCP tool you have.
Elsewhere, run doctor at first use or on a dependency refusal. After checkout sync
(`uv sync --locked --all-extras`), run
`uv run python -m alphalattice.interface.local_application.native_setup doctor`.
For a persistent wheel, use its Python under `uv tool dir`.

For a pinned Claude Code launch outside a release folder, keep its data root and `uvx` options.
Replace `alphalattice` through `--no-browser`:

```text
python -m alphalattice.interface.local_application.native_setup --project . doctor --host claude-code
```

Outside release folders, fill doctor's `host_readiness` by `who_decides`. Disclose locked installs
and repairs. Use `--offline` only if asked. Ask once before installing outside the lock.
For a locked DuckLake or SQLite scanner refusal, use `uv sync --locked --extra data` in a checkout,
`--reinstall` after `uvx` in its launch, or `uv tool install --reinstall` for a manual wheel.

After installing, read the guide and Skill in `configure`'s `continue_here`; give its `disclosure`.
Pass the role as `agent_type` to Codex `spawn_agent` or `subagent_type` to Claude Code `Agent`.
On Codex, pass `fork_turns="none"` to `spawn_agent`.
A role is absent only if the call refuses it or the subagent tool's own role list omits it.
`ALL_TOOLS` lists exec tools only.
On Codex, if absent, use the answer's `next_command`; if none, stop without filing.
On Claude Code, if absent, open a fresh session with `continue_here.open_session`.
Resume its ID with the handoff; still absent, stop and report.
Without helpers, do each offered part yourself in turn, the committee's too.

Claude Code startup and network permission are separate. Declare a Terminal panel only as
[operating](.agents/skills/alphalattice-research/references/operating.md) proves it, never from the host name.

On Claude Code desktop, use `run_in_terminal`; after a refused detach, follow
`terminal_routes`. Only without a Terminal panel route, offer the command for the person's terminal.
In other Windows Codex folders, use a serve refusal's
`mcp_tool` arguments with `serve_workspace` and retry.
On Windows Codex, if `serve_workspace` is absent, end your turn with one line: open a new session in this folder
and send the request; without the plugin, trust the folder first. Then check the network.

Read or restore a store this release refuses in its original release.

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
each serve.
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
If `session_binding` says `BOUND_IN_WORKSPACE`, keep naming `--workspace`.
Use the [command contract](.agents/skills/alphalattice-research/references/operating.md).

A question about companies or prices by name needs no first use. In a new project run
`alphalattice --workspace "workspaces/my-research" analyze look RKLB`: it asks the person once
about the network and answers. Holdings, or a daily strategy, begin one.

## Run the first use from the person's sentence

Reads accept `summary`, `compact` and `full`; on both hosts use `--view summary`.
`summary`/`compact` print within 29,000 bytes, progress included; `full` prints whole;
`omitted_sections` names what they leave out.
Save the whole answer with `--output "<workspace>/output/<session>/answer.json"` for any answer you
continue, cite or hand on, independently of summary. In summary mode give
`--output` before reading stdin or sending a write. Follow the pointer for omitted
data; omission is not empty.

For "Show me a five-minute trial.", follow the Skill's trial path; it is no first use.

A project has one first use. Read its binding and `workspace show` each new session.
Once its `FIRST_USE` Goal is complete and its strategy runs forward, every later question
is researched in that workspace, and a date's sentence follows Daily there.
Trying `serve` elsewhere or `first-use prepare` again refuses
(`local_client.first_use_completed`) and names it. One still open: run its `next_commands` in
order. Only retry with `--new-research` when the person asks for a separate workspace.

Use their exact sentence, untranslated, and its date as `--date` (else today). On Claude Code,
run first use, continuations and waits in the foreground (`--max-wait 540`, Bash `timeout`
600000). A new one answers first with questions: ask, relay, then run its continuation. At the
cap, run it with its fresh `--output`.
On Codex, add `--notify codex-queue` if no goal is active. With a goal, use the Codex wait below.

```powershell
alphalattice --workspace "workspaces/my-research" first-use prepare --sentence "<their own words>" --date 2026-10-09 --output "<workspace>/output/<session>/first-use.json"
```

It starts on the Nasdaq-100 with a short strategy file they can change. Add
`--list large` only when they ask for the S&P 500 or trained models.

First use opens after it checks the retrieval environment and the specialist launcher:
in a release folder the release's own, elsewhere the command specialists get in fresh
shells. Codex can start and bind in an untrusted project. Check its live tool for each required role
when that role's work is offered. Never edit the person's Codex settings.

Read `local_client.first_use_setup_missing` for this installation. In a release
folder, report the missing setup, including the launcher and reason if listed. Elsewhere,
run and disclose each `missing` item's `commands`. Ask a person's item once in one
line. Use the offered locked retrieval setup (checkout lock or wheel requirements).
Give `disclosure` in one line even with an empty cache. Ask for permission outside
the lock, then rerun the same command.

It then opens the workspace's one `FIRST_USE` goal, prepares the data under its
delegation and follows each Task. The goal is this session's; the same sentence and
date reuse it from another session, and a shell with no agent session puts
`--goal <goal_id>` before each later step's command. Tell the person first how the product reads the
date, from `first_use.date`: the positions are entered on its `entry_session`,
decided at the `formation_session` close, and a date that is not a session says
so. Asked during the US session for the next one's positions,
`information_available` is false: give the person `reading` in one line (ready after
about 18:00 ET, in their time too; it finishes itself). The rest runs now; the Host holds the update and runs
it once then (`held_until` on the activation's answer), and your goal wait
wakes when it ends. They correct the date with one note. `first_use.road` is the whole first use, one
command a step; each answer names the next, and `first_use.setup` names what this
session's setup lacks, with its way on. Tell the person the
delegated steps in `before_first_use`. While the Workbench is open, Overview asks its
one question and `ask_now` is empty: point the person there and go on.
Otherwise ask it natively and run its `relay` in order; on "yes, but ...", then
the named part's own command.
Its yes to helpers stands for the workspace within recorded limits. A later review, a Daily's included, names it as `standing_choice`;
ask again only when the Host names a limit the prepared offer exceeds.
Use each answer's own offered relay, including no, with the person's exact words.
At `RELAY_FIRST_USE_ANSWERS`, use that ask, or the offered wait while Overview shows it, then the
offered command.
When an answer carries `network_use`, say its `words` in one line. A relayed
daily network yes stands until the person tells you to stop. After the first use it turns the
daily update on: say the closing answer's `daily_update` line.

The road: data, the file's start from cash with the date's update in the same act, then
Evidence: Analysts read every holding once published, then the CRO, the committee and
its report. Until the file is judged, give no return for it. The large
list first takes models, Risk, a book (the numerical check) and its activation. A stop names its way on: decide each data issue with its offered `confirm`, or take the refused
step under the delegation, then run the command again. The network setting matters only
when an answer refuses for it. Never restart the Host or serve a second one for
network access.

Follow the wait and first-use wake procedure in [operating](.agents/skills/alphalattice-research/references/operating.md).
On Codex, if registration is refused, use the Codex Task wait in operating or start
the Host from the thread's Codex home.

While the goal is open, for 24 hours, it delegates to you: opening
the preparation's network, confirming the preparation, its resumes and its
membership changes, deciding its data issues, starting its strategy, and
setting up Evidence with recent SEC filings within the default budget and the
retrieval model download at the size its setup states. Tell
the person each act in one line, a data issue only by an answer's `left_out`;
they stop it by telling you, or on **Performance**. Accepted submission, abandonment or expiry ends the delegation and
closes the network it opened. The `FIRST_USE` declaration is never revised.

On the large list `strategy build` runs the strategy's Alpha and Risk studies,
reusing completed ones, installs it and offers one package's
book run; `other_packages` names the rest.
For the model lifecycle, follow [leading research](.agents/skills/alphalattice-research/references/research-lead.md).

## Choose the path by intent

For "report a problem", run `alphalattice problem report --output "<workspace>/output/<session>/report.json"`
and follow the [reporting procedure](.agents/skills/alphalattice-research/references/operating.md#report-a-problem): show the report and ask before sending it.

Load the alphalattice-research Skill for questions about whether a signal, factor or
pattern predicts returns, including "Do last month's biggest gainers keep rising?"
Answer through a Factor study. Start with `alphalattice study controls`, then use
`alphalattice study plan` and `alphalattice study run` for the admitted input and
method. Say its horizon up front: 1, 5 or 21 sessions ahead, 21 for a question about
a month. Cite the product's answers as the sole source for research numbers.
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
`spawn_agent` or as Claude Code Agent's `subagent_type`. The role rule above holds.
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
holdings, with reasons from the materials: the report shows the verdict and each suggestion with
its ruling. One line ends the report and your reply to the person: the committee changed no
number; whether to act on its suggestions is the person's decision. Ask the person
about each item it hands them in one line, and relay their words as a
PERSON_ANSWER. Then export the report: run the `report` command that your verdict's answer,
or your keyed read of the closed floor, prints.

The first use convenes its own committee and asks about no other. After
its floor closes, follow the report's `COMPLETE_THE_FIRST_USE_GOAL` offer and
send its attaches. `committee ask-daily` offers one every day.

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
