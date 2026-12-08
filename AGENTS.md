# AlphaLattice: guide for your research agent
Last checked: 2026-11-29 against 0.2.11

**Before any answer in every session:** run `Get-Content
.alphalattice/user/memory/MEMORY.md, .alphalattice/user/guide.md` (or `cat`),
then open each memory the request touches. Missing files mean no personal
instructions yet. Claude Code imports those two files; still open each relevant
memory.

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
with actual criterion answers, references, findings and unresolved work. Its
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
Use the requested cutoff for dated research and verify what still applies. See the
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

Run the active installation's doctor at first use and on a missing-dependency refusal.
From a checkout after `uv sync --locked --all-extras`, run
`uv run python -m alphalattice.interface.local_application.native_setup doctor`.
With a persistent wheel, run that module with the tool Python under `uv tool dir`.

From the pinned Claude Code launch folder, keep the launch command's data-root
setting and `uvx` options. Replace the command from `alphalattice` through
`--no-browser` with this one, which uses the pinned wheel's Python.

```text
python -m alphalattice.interface.local_application.native_setup --project . doctor --host claude-code
```

Fill missing `host_readiness` items by `who_decides`. Disclose locked repairs;
relay one question before an outside-lock install. DuckLake and SQLite scanner
binaries come from locked dependencies. For a failed DuckLake or SQLite
scanner load, follow the refusal: `uv sync --locked --extra data` in a checkout,
the same launch with `--reinstall` after `uvx`, or `uv tool install --reinstall`
for the same wheel with its locked requirements.

Off PATH, use the shared guides' binding block and give every specialist the matching
absolute prefix. No shell update or restart is needed. Examples use `alphalattice` as
a placeholder. When serving from another shell, set `ALPHALATTICE_SHELL` to the
specialists' shell, `posix` or `powershell`.

After installing, continue here: read the guide and research Skill by the paths
in `configure`'s `continue_here`, and tell the person its `disclosure` in one line
([setup](.agents/skills/alphalattice-research/references/operating.md)).
Before each specialist, check the host's subagent tool. If the tool lists the role
(for example, `alphalattice_alpha`), start that shipped role with its assignment.
On Codex, pass `fork_turns="none"` to `spawn_agent`. If the tool does not list the role,
open a fresh session headlessly in the configured project with `continue_here.open_session`,
then resume its session ID with the research handoff. If still absent, stop and report it.

Claude Code startup and network permission are separate. For a new Host on Claude
Code desktop, probe the Terminal panel with `run_in_terminal` as the operating guide
says. Only after it proves the shell outside every Job, set
`ALPHALATTICE_TERMINAL_PANEL_HOST=claude-code` for that serve alone, then remove it.
Codex's panel capability is undeclared; never infer a panel from the host name.

<!-- message: host.start.terminal.guide -->
On Claude Code desktop, use `run_in_terminal`. After a refused detach, follow `terminal_routes`. In Codex, request approval through a declared tool that can run the foreground command outside the sandbox. Only without such a tool, offer the command for the person's terminal. If the person declines, stop. Apply `terminal_environment` if supplied and run `terminal_command`. On readiness, retry only the operation that triggered an implicit start. For explicit `serve`, readiness completes startup. If asked to choose a data root, relay `offered_data_root` if offered and retry with `--data-root` and the person's chosen absolute folder.

The app may ask the person to approve that one line.

Use a new workspace for new research. For a move to 0.2.10, preserve earlier
workspaces, roots and backups for their original release. Serve the new Host with
a fresh absolute root and new workspace. Read or restore a refused old store in
its original release.

For a new workspace under the current data root, run:

```powershell
alphalattice --workspace "workspaces/my-research" serve --no-browser --detach
```

Use `--detach` on Claude Code and Codex. A background Bash task can time out and
kill serve and its Tasks; never use it for a long-lived Host. STARTED needs a ready,
authenticated Host proved outside its parent Job. A readiness timeout can leave
the named process starting: follow the offered log or stop recovery before retrying.
For an explicitly session-only Host, `--stop-on-stdin` still works; a held update
waits for the next session. Never bypass Job containment via broker, service or
scheduler. `alphalattice host stop` joins running work and stops your Host.
With no work due, a detached Host stops after fifteen idle minutes. Use `--resident`
for one launch or `ALPHALATTICE_HOST_RESIDENT=1` for future ones; `--no-resident`
selects detached idle shutdown. A resident Host releases workspace connections
and writer lease after two idle minutes and reopens on request. It unloads cached
models and retires idle workers after thirty idle minutes or under memory pressure.
Terminal-attached Hosts also trim by default.

<!-- message: host.reuse.guide -->
A start-capable command reuses a matching serving Host before attempting another launch. ALREADY_SERVING reuses only an authenticated Host of the same build for this workspace and instance, preserving its authority and idle policy. Activity's observer names its instance, process and start time; the Workbench shows the same Host. On an unverified or stale descriptor, check the Host's launch log if available and identify its owning process before retrying the original serve command; leave the descriptor and writer lease unchanged.

When the ready lines end with OPEN_THE_WORKBENCH, open it visibly once in the
coding app's built-in browser, never a separate system browser. Keep `--no-browser` on each serve. In Claude Code
desktop, load browser pane tools and use `preview_start` (url), which shows a card
in chat; never `navigate` or a background tab for first open. In Codex use its
built-in browser. Tell the person in one line it is open there, with the link.
Only a host without a built-in browser (terminal CLI) gives just the link. Do this
at the start of every session, first use or daily. On an already-serving Host,
your Session's first answer supplies its own launch link and action in `workbench`.
Never navigate or click to show work.

A Session binds itself on first workspace work. Its first research request opens a
goal if it holds none. A committee member's bundle, message or review answer counts
toward the floor's or thread's open goal; a committee message never opens one.
After that goal closes, a member request opens its Session's own goal as usual.
Usage notices belong to the selected host Session. Unverified-participant counts
may exceed displayed identifiers. Then omit `--workspace`. When a sandbox (such as
Codex workspace-write) protects project `.codex`, the Host binds in the workspace
folder and shows that in each `session_binding`; keep naming `--workspace` on
each command, with nothing to approve. Use the **alphalattice-research** Skill
([command contract](.agents/skills/alphalattice-research/references/operating.md)).

## Run the first use from the person's sentence

Reads accept `summary`, `compact` and `full`; on both hosts use `--view summary`.
Its complete envelope fits 32 KiB with whole offers and a `full_answer` pointer.
Save exact owner bytes with `--output "<workspace>/output/<session>/answer.json"` for any answer you
continue, cite or hand on, independently of summary. In summary mode give
`--output` before reading stdin or sending a write. Goal-profile displays stay
compact and their output contains the full profile. Follow the pointer for omitted
data; omission is not empty. Legacy `--view full` stdout is deprecated.

Refusal `error_info` names the category and owner domain from the registry;
`reason` keeps the exact code. Read the catalog message and safe field paths.
Unknown keys are `<unrecognized>`. A category grants neither retry nor authority;
follow the unchanged offer or ask where required.

A project has one first use. Read its binding and `workspace show` each new session.
Once its `FIRST_USE` Goal is complete and its strategy runs forward, a date's
sentence follows Daily in that workspace.
Trying `serve` in another new workspace or `first-use prepare` again refuses
before a second first use (`local_client.first_use_completed`), names the workspace
and offers `research-update plan`. Only retry with `--new-research` when the person
asks for separate research in one line.

Start first use in the background with the exact sentence and date (today if omitted).
On Claude Code, use Bash `run_in_background: true` for launch, continuations and waits.
On Codex, add `--notify codex-queue` if no goal is active. With a goal, start with a short
shell yield and keep the session for the result.

```powershell
alphalattice --workspace "workspaces/my-research" first-use prepare --sentence "Positions for 2026-10-09, reviewed." --date 2026-10-09 --output "<workspace>/output/<session>/first-use.json"
```

First use opens nothing before setup: it checks the specialist command in fresh
shells (absolute uv launcher off PATH) and the retrieval environment. On Codex it
also checks trust. An untrusted project loads neither `.codex/config.toml` nor the
specialists and Codex warns. `project_trust` is the person's item: relay its `words`
and `codex exec --trust` in the project in one line. Never edit their Codex settings.
Null `present` means the named configuration is unreadable; first use continues
and you relay its `words`.

For `local_client.first_use_setup_missing`, read this installation's refusal
(checkout, uvx or wheel). Run each `missing` item's `commands` and disclose them;
ask a person's item once in one line. Use the offered locked retrieval setup:
checkout retrieval lock or packaged runtime requirements. Relay `disclosure` in one
line even with an empty cache. Anything outside the lock needs the person's
permission. Run the same command again.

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
anything this session's setup still lacks, with its way on. Follow `ask_now`'s
returned words: disclose its delegated steps in one line, then ask the person its
questions in its words; ask nothing else. On each yes, run each command it offers once,
their words verbatim in place of `<their words>`: a `network set` under the delegation
never answers that question. On each step whose answer carries `network_use`, read its
`words` to the person in one line, as returned. Under a relayed yes, its `yes` (and
`network show`'s `set_by`) names the person's words, the question, when and what it covers:
the daily yes stands until they say stop; name it when asked, and ask again only to
change it.

The road: data, the strategy's models and Risk, its whole-support book (the
numerical check), activation with the date's update in the same act, then Evidence:
Analysts read the activated book early, the date's changed holdings once published,
then the CRO and committee on the date's book, and its report. The historical
book's own review runs only when someone asks for it. A stop names
its way on: decide each data issue with its offered `confirm`, or take the refused
step under the delegation, then run the same command again. The network setting and the offline switch matter only
when an answer refuses for them. Never restart the Host or serve a second one for
network access, and never ask the person to.

Optional trace and metric export is the person's separate choice. Do not set an
`OTEL_EXPORTER_OTLP_*ENDPOINT`, or enable
`OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT`, without their explicit decision.
The workspace network control and offline switch still apply.

Follow the wait and first-use wake procedure in [operating](.agents/skills/alphalattice-research/references/operating.md).
On Codex, if registration is refused, run `alphalattice activity wait --task <task-id>`
in the foreground or start the Host from the thread's Codex home.

While the goal is open, for 24 hours from opening, it delegates to you: opening
the preparation's network, confirming the preparation and its resumes, deciding
its data issues, confirming its membership changes, activating its book, and
setting up Evidence with recent SEC filings within the default budget and the
retrieval model download at the size its setup states. Tell
the person each act in one line; they stop the book by telling you, or on
**Portfolio**. Accepted submission, abandonment or expiry ends the delegation and
closes the network it opened. The `FIRST_USE` declaration is never revised. So
ask once at the start, in `ask_now`'s words, whether daily updates may keep the
network on; their yes is theirs until they say stop (relay `network set --enabled
false`, which also stops SEC acquisition).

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

Start with a new or empty Analyst directory. The first command starts the Host's review
road: it reads the update's published positions, bound by their publication, prepares their
Evidence and writes every Analyst bundle. The Host runs every step between checkpoints;
each command answers at the next one:

- `JUDGEMENT`: start one Evidence Analyst per share in `checkpoint.analyst_shares` (role
  rule above), all in one message; each submits its folders in turn and takes the Host's
  corrections. Say one progress line (`reviewing 9 bundles (3/9)`). Each answer reaches the
  road once accepted. Then send `run` (the second command): it answers with the CRO's bundle
  (`checkpoint.cro_bundle`), or `road.caller_step_owed` naming each `answer_<n>` still to
  send. Start the CRO the same way: its run answers `ENDED` once the review is published.
- `PERSON_DECISION`: the Analyst reading choice. Ask `ask_now`'s question as worded, relay
  the person's exact answer by `next_requests.relay`, then send `run`.
- `REFUSED`: follow `failure_code` and `detail`. Without installed Evidence it offers the
  install ready (`install`): send it as it stands, once, then run the first command
  again. An install whose issuers all filed nothing offers the next eight. Owed
  corrections are in `checkpoint.corrections`: send them back, then the run request.
- `ENDED`: the published review. Follow `checkpoint.next_action`.

On Claude Code run each command in the background and act on its completion notice; on
Codex add `--notify codex-queue` and run the line the Host queues at the next checkpoint.
Never read the road's Tasks or wait on activity between checkpoints.
`review continue --dir "<workspace>/output/<session>/analysts"` sends unsent answers.
Without `--update` it reviews the whole-support book, when someone asks for that.
Once the date's review is published, `research-update show` offers its committee.

## Convene the committee

```powershell
alphalattice committee open --update <task>
alphalattice bundle prepare --role ALPHA --task <task> --dir "<workspace>/output/<session>/committee/alpha"
```

On a date's published positions, you, the PM, convene the investment committee
with Alpha, Risk and the CRO. `alphalattice committee open` offers each specialist's bundle: its
view of the date's positions and its `submit` and `wait` on the floor. Prepare the
three (ALPHA, RISK, CRO), then in one turn start them using the role-selection rule above
(each bundle's route runs two commands, which the registered CRO type's allowlist also covers),
each with its bundle's path and, on Claude Code, with the Agent tool's `run_in_background`: a
member started in the foreground holds your turn while it waits for the reveal, which waits for
your stance. In that same turn submit your own stance,
argued from `alphalattice committee show --update <task>`, which lists each member's questions with the
floor's facts by their S alias. As PM you judge whether the book adds
up: what changed and what it cost, its research envelope, whether it can be carried out,
and what the committee hands on; its dates are in the CRO's process fact. The open's answer gives your PM key
(`pm_key`), and your session's later open gives it again: pass it as `--key` with
`--role PM`, and keep it out of every file a specialist reads; each specialist's
key is in its own bundle. Each specialist
moves itself: it submits its stance, waits, takes the one discussion turn its wait offers
(`TAKE_YOUR_DISCUSSION_TURN`: speak or pass) and waits again; brief it to follow its route to the end. Keep `alphalattice committee
wait --update <task> --role PM --key <key>` running in the background and rule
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
PERSON_ANSWER. Then export the report from the closed floor:

```powershell
alphalattice committee show --update <task> --output "<workspace>/output/<session>/committee/floor.json"
alphalattice request --from "<workspace>/output/<session>/committee/floor.json" --action report
```

The first use's report asks the person once (`ask_now`), in its words, whether each
daily update also convenes the committee, and its next action, COMPLETE_THE_FIRST_USE_GOAL,
offers the goal's read beside the question: ask it, then complete the goal at once, as the
goals procedure says, sending each attach it offers. Never wait for their answer: it may come
at any later time, and until it does the setting stays off. Relay it when it comes with the
command offered; one sentence from them changes it later (`committee daily --enabled
true|false`, relayed).

## Run an installed strategy forward

A new session runs forward in the workspace its project binding names, never a new one. On
every fresh session read `strategy-book controls --package <package>` for
`activation`, its book and horizon before a forward plan, and show the person
the offer's `review_holdings`: the book's last sealed holdings, not next positions.
Before activating, read `strategy_dates.information_cutoff` and the conditional
`strategy_dates.first_actionable_session`. Activation admits the first update in
the same act, for the first use's date while its goal is open: follow it at once,
then review its published positions on their own publication. A reviewed date runs
through Evidence and the CRO; with the person's daily committee setting on, its
published review convenes the committee and its report, as the first use does. With
the setting off, follow `COMPLETE_THE_GOAL` and its offered goal read when the
Session has an open goal. Include your PM view in the final message. With no open
goal, `GIVE_THE_PM_VIEW` delivers that view directly. Draw on the reviewed positions,
the date's Risk and the CRO's review. Use the findings to suggest changes for the
person to decide. Offer the optional committee for that date in one line
(`committee open --update <task>`). Complete a goal that the committee's report
offers as you would the first use's. For a date the
person names, plan `research-update plan --package <package> --date <date>`: as
in the first use, the date is the trade date its positions are entered on, decided
at the close before it, and the plan's `positions_for` names that date. With no
date it plans the latest settled close (about two hours after the close), whose
positions are the next session's, so tomorrow's positions after today's settled
close need no other request. Hold positions only
from the first actionable session; sessions before it are a causal replay, inside
the research window where marked. Report each position with its basis, dates and
the publication's `claim`
([reading the dates](.agents/skills/alphalattice-research/references/research-lead.md)):
research positions, not trade advice or orders. Past the horizon, about eleven
months, request a newer book. Time a phase from its Goal and Task records, never
from one `--wait`, and resume a stopped Task as itself after a fix.

Outside the first use, activation is the person's: introduce the strategy once,
from the controls with no number of your own, then ask in one line. Name its
components; its holdings count and rules (top-k, exits, tranches, capital split);
the book's results, as a replay and never a forecast; the date whose positions
activation produces and its entry session; and how to stop it.
