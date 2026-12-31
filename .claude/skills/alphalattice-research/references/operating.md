# Operating the CLI
Last checked: 2026-12-30 against 0.3.4

## Report a problem

Run `alphalattice problem report --output "<workspace>/output/<session>/report.json"`; optionally name the
expected operations with `--expected-route <operation>`. Use only the admitted
sentence form `Report the <OPERATION> problem to the developers.` with a registered
operation for `--sentence`, never a conversation excerpt. The report lists its
included fields and contains no workspace paths, holdings, figures or file contents.
Show the whole report, then ask: "May I send this report to the developers?"
Without the person's yes, send nothing. After yes, run `gh auth status`; if signed
in, run `gh issue create --repo xinglin-li/alphalattice --title "[Bug]: Product problem" --label bug --body-file "<workspace>/output/<session>/report.json"`
with the exact file the person reviewed. If gh is unavailable or signed out, give
the report's prefilled `issue_url` for that same repository. Never add raw diagnostics,
conversation text or private data to either form.

## Setup and launch

### Source checkout only

At first use and any missing-dependency refusal, run the doctor from the checkout's root, `uv run python -m alphalattice.interface.local_application.native_setup doctor`, after the `uv sync` below and before any tool install. Fill each missing `host_readiness` item by its `who_decides` (only a missing item carries one), disclosing locked repairs and relaying one question before an outside-lock install.

Windows is the supported platform for this source-checkout setup; on macOS and Linux, CI checks installation and offline first use. Use Python 3.14, uv and a browser from the checkout root; the lock brings the Node that builds the Workbench. macOS needs nothing more. Linux also needs libatomic1, which the locked Node loads, and libgomp1, which LightGBM loads (`sudo apt install libatomic1 libgomp1`). They are system packages outside the lock: doctor's `system_libraries` names those missing with one install command, and the person is asked once. The agent discloses locked dependency downloads in one line; they prepare no research data:

```powershell
uv sync --locked --all-extras
uv run python -m alphalattice.interface.local_application.native_setup doctor
uv run python scripts/build_local_web_ui.py --product
uv export --locked --all-extras --no-dev --no-emit-project --no-hashes --output-file .venv/alphalattice-runtime-requirements.txt
uv run python -c "from pathlib import Path; from scripts.release.wheel_build import runtime_overrides; Path('.venv/alphalattice-runtime-overrides.txt').write_bytes(runtime_overrides().encode())"
uv tool install --python 3.14 --editable . --with-requirements .venv/alphalattice-runtime-requirements.txt --constraints .venv/alphalattice-runtime-requirements.txt --overrides .venv/alphalattice-runtime-overrides.txt
```

`uv sync` installs the checkout command editable, and the tool install pins its runtime to the exported lock. From a checkout you may also run `python scripts/run_alphalattice.py` or `uv run alphalattice`.

To build a wheel from a checkout, run these commands in its root:

```powershell
uv run python scripts/build_local_web_ui.py --product
uv build --wheel
```

### Release and manual setup

In a downloaded release folder, first use checks the release's own launcher. Report any missing setup, including the launcher and reason if listed. Skip `uv tool install`, `uv tool dir` and doctor there. Codex starts the server with the session. On Windows with Codex, call `serve_workspace`, naming none, and follow its reply: it serves the workspace the first use recorded, or says how that first use begins; while a first use is unfinished, its `first_use` says so and lists the `next_commands` to run in order. Take the prefix before `--workspace` from `STARTED`'s printed `host stop` or `ALREADY_SERVING`'s `workbench link` in `next_commands`. Replace only `alphalattice` in each CLI command and pass that prefix to specialists. Discover the launcher and the MCP tools once: keep the prefix and the tool names you found, and once `serve_workspace` is listed, read neither the provider's tool list nor its description again. On Windows Codex, if `serve_workspace` is absent, end your turn with one line and stop: open a new session in this folder and send the request there. The plugin's server needs no trust; one set up by the project's own configuration starts only in a trusted folder. If you have done both, the server could not start: check the network, then open another.
Outside a downloaded release folder, run each missing item's `facts.commands` (the Workbench's `facts.command`), including the offered locked retrieval setup. Its dependencies come from the checkout retrieval lock or the wheel's runtime requirements. Give one-line `disclosure` even on an empty cache. Locked installs read the index under the first use's delegation. A local wheel is not an offline install. Use `--offline` only if asked to use the cache without network. Ask permission for software outside the lock. Rerun doctor after repair and configuration. Optional user-layer reads and Host measurements do not hold research.

For manual setup off PATH, pass the shared guides' absolute prefix for `alphalattice` to every specialist, with no shell update or restart. Printed bundle and committee commands work in Bash and PowerShell. Set ALPHALATTICE_SHELL (posix or powershell) for your own offered commands. Each host command uses a fresh shell. The session that ran `first-use prepare` owns the Goal. Another session reuses it by sentence and date. Without an agent session, put `--goal <goal_id>` before each later step. Run `uv tool uninstall alphalattice` before switching manual installation legs.
For manual wheel setup, use a separate folder with no checkout. Substitute the version and use the Python series its wheel's `Requires-Python` names (3.14 below, for 0.3.3.1). Extract the locked requirements and overrides, then pass both to the installer:

```powershell
python -c "from zipfile import ZipFile; from pathlib import Path; wheel = ZipFile('alphalattice-<version>-py3-none-any.whl'); Path('alphalattice-runtime-requirements.txt').write_bytes(wheel.read('alphalattice/_runtime/config/release/runtime-requirements.txt')); Path('alphalattice-runtime-overrides.txt').write_bytes(wheel.read('alphalattice/_runtime/config/release/runtime-overrides.txt'))"
uv tool install --python 3.14 ./alphalattice-<version>-py3-none-any.whl --with-requirements alphalattice-runtime-requirements.txt --constraints alphalattice-runtime-requirements.txt --overrides alphalattice-runtime-overrides.txt
```

Configure a checkout from its root with `uv run python -m alphalattice.interface.local_application.native_setup configure --host codex`. Use the app's declared ID or `agent` for a shell-capable app without a declaration. For a manually installed wheel, use its Python under `uv tool dir`. Give doctor the same `--host` as configure. These PowerShell examples use Codex; on macOS and Linux the interpreter is `bin/python`:

```powershell
$toolDir = uv tool dir
& "$toolDir/alphalattice/Scripts/python.exe" -m alphalattice.interface.local_application.native_setup --project <agent-project> doctor --host codex
& "$toolDir/alphalattice/Scripts/python.exe" -m alphalattice.interface.local_application.native_setup --project <agent-project> configure --host codex
```

On macOS and Linux the interpreter is `bin/python`:

```bash
"$(uv tool dir)/alphalattice/bin/python" -m alphalattice.interface.local_application.native_setup --project <agent-project> configure --host codex
```

`configure` adds to the project's configuration, keeps the settings that stand and refuses guidance or roles that conflict. Its `continue_here` gives the files to read, the cards to start specialists from and a one-line `disclosure` for the person. Follow the [specialist launch rule](specialist-handoff.md). On Codex, if the role is absent, make the `next_command` call of the answer that hands out its bundle; without one, or if the agent cannot start, stop at the checkpoint without filing its answer. On Claude Code, if the role is absent, open a fresh session headlessly with `open_session`, then resume its returned `session_id` from the configured project with the Claude CLI's `--print` and `--resume`. Use the handoff as the prompt, including the workspace, Goal and current action. If the role is still missing, stop and report it. On Claude Code with Bedrock, Vertex or Foundry, set `ANTHROPIC_DEFAULT_SONNET_MODEL` to pin a Sonnet version. Evidence review needs its declared retrieval environment, local model packs and an admitted issuer-source package; outside downloaded release folders, run any setup command `serve` offers for a missing one.

When Claude Code startup returns `SERVE_FROM_A_PERSON_OWNED_TERMINAL` and no Terminal panel route applies, give the person its offered command once and wait for their word before continuing. This is separate from research network consent.

For a new Host on Claude Code desktop, use its available `run_in_terminal` tool to probe the Terminal panel shell. Only a successful `ok: True, in_job: False` result permits declaring `ALPHALATTICE_TERMINAL_PANEL_HOST=claude-code` for this serve invocation (set the environment variable for the launch, then remove it).

In the Claude Code desktop Terminal panel (never the command tool), run this Windows probe; a failed API call is not proof of escape:

```powershell
uv run python -c "import ctypes; inside=ctypes.c_int(); ok=ctypes.WinDLL('kernel32',use_last_error=True).IsProcessInJob(ctypes.c_void_p(-1),None,ctypes.byref(inside)); print({'ok':bool(ok),'in_job':bool(inside.value)})"
```

<!-- message: host.start.terminal.guide -->
On Claude Code desktop, use `run_in_terminal`. After a refused detach, follow `terminal_routes`. Only without a Terminal panel route should Claude Code offer the command for the person's terminal. In other Windows Codex folders, start the Host only with `serve_workspace` and the `mcp_tool` arguments a refused serve names. Apply any `terminal_environment` and run the offered `terminal_command`. Readiness completes explicit `serve`. For an implicit start, retry only its triggering operation. Relay any `offered_data_root` and retry with `--data-root` and the person's chosen absolute folder if asked.

In VS Code, run the terminal call it offers, with its async and detach settings. The app may ask the person to approve that one line.

For shell starts outside the Windows Codex release path, name the workspace explicitly. Use a new directory for new research. Startup initializes it without preparing data. Keep `--workspace` on first use until bound:

```powershell
alphalattice --workspace "workspaces/my-research" serve --no-browser --detach
```

Keep `serve --no-browser --detach` for those shell starts. Never keep a long-lived serve in a background Bash task: its time limit can stop the Host and running Tasks. STARTED requires an authenticated ready Host proved outside its parent Job. A readiness timeout can leave the named process starting: follow its offered log or stop recovery before another launch. An explicitly session-only Host still accepts `--stop-on-stdin`; a held update then waits for the next session. Never bypass Job containment through a broker, service or scheduler.

<!-- message: host.reuse.guide --> A start-capable command reuses a matching serving Host before attempting another launch. ALREADY_SERVING reuses only an authenticated Host of the same build for this workspace and instance, preserving its authority and idle policy. Activity's observer names its instance, process and start time; the Workbench shows the same Host. On an unverified or stale descriptor, check the Host's launch log if available and identify its owning process before retrying the original serve command; leave the descriptor and writer lease unchanged. Run `host stop` through the serving release's launcher with the same workspace and data root. `HOST_STOPPING` means Tasks are settling at safe points and completed work stays available for resumption. Task status stays readable while the Host stops. The Host starts a 30-second shutdown window. If work is still running when it needs to exit, the Host logs what is still running, tries to stop its child processes and exits. The log says if it could not confirm they stopped. The next Host resumes Tasks it can recover. Use `recovery show` for a Task that still needs attention. Wait for the lease to be released before starting a replacement. A client disconnect does not stop it. Where your shell holds the launch's standard input open, the Host is also tied to it: sending `stop` to it, or closing it, does the same. A detached Host stops after fifteen idle minutes when it has no work due. Add `--resident` for one launch or set `ALPHALATTICE_HOST_RESIDENT=1` for future launches. `--no-resident` selects idle shutdown for a detached launch. A resident Host releases its workspace connections and writer lease after two idle minutes and reopens them for the next request. After thirty idle minutes or under memory pressure it unloads cached models and retires idle workers. Terminal-attached Hosts also trim by default. Once it serves, its ready lines give the Workbench's launch link and say how to open it. The rule: the Workbench opens in the coding app's built-in browser, visibly, once, never in a separate system browser, so keep `--no-browser` on every serve you start. In Claude Code's desktop app, load the browser pane's tools and open the printed link with `preview_start` (url), which shows the person a card in the chat; never `navigate` or a background tab for this first open. In Codex, open it in Codex's built-in browser. Then tell the person in one line that the Workbench is open there. A launch link opens once: for the person to open the Workbench elsewhere, run `workbench link` for a fresh one and give them that. Only a host with no built-in browser (a terminal CLI) gives the person the launch link alone, unopened, never the Host's bare address or a page's link. The first use's first `before_first_use` line carries that `workbench link` command, to relay as it stands. On a Host already serving, the session that opens or takes up a Goal receives `workbench`: the same words and its own one-use link, `launch_url`. Open that link the same way. Never navigate or click the Workbench to show work. Reuse the Host already serving a workspace, never start a second writer, and never stop someone else's service. An installation upgrade does not authorize stopping or restarting a running Host; take any required transition from the upgrade or readiness answer, and stop your own Host with `host stop` where it asks for that. If `serve_workspace` returns `ALREADY_SERVING`, use its Workbench link. If it refuses a checkout's start because its installation is inside the project, give the person the command in the reply to run from their own terminal.

## Command contract

The grammar is `alphalattice <object> <action>`, then any id and flags. An internal operation's whole document goes to the `run` tool as its `document`. Commands do not prompt. `strategy judge` reads checked strategy and model files. If both folders have the same name, give the full workspace-relative name. Use `committee submit` to send a verdict. Global `--workspace`, `--view`, `--goal` and `--lang` may appear anywhere. Global `--data-root <dir>` overrides `ALPHALATTICE_DATA_ROOT` for this command and the Host it starts. Use an absolute path without leading or trailing whitespace. If the option repeats, the last value wins.

- Every command prints one envelope: `{"outcome", "status", "data", "failure_code", "detail", "next_requests", "next_commands", "next_gives", "timing"}`. The owner's answer sits under `data`, its `next_action` with it; a refusal fills `failure_code` and `detail`. A file saved with `--output` is the owner's whole answer, not the envelope, and `answer show --file` reads it.
- A refusal may add `error_info`: registered `category` and owner `domain`, exact failure `reason`, catalog `message_id`/`message` and safe `field_violations`. Unknown supplied keys appear as `<unrecognized>`; list indices stay numeric. When the compact or summary view cannot hold every field violation, it shows the leading ones whole and `field_violations_left` counts the rest and names the `--section` path that reads them from the saved answer. A category grants no retry or authority. An offered request you take is sent as it stands; taking it is yours. Ask the person where required.
- On Claude Code and Codex, use `--view summary` for reads. In the summary and compact views a command's whole print, its progress lines and its envelope together, stays within 29,000 bytes, and its answer within 12,000 for `strategy-book controls` and 4,000 for the answers you act on, which print their step and a few facts (`--view full` prints the complete answer whole): progress past its share ends in one `WITHHELD` line, and the envelope keeps its room, with a `full_answer` pointer or its `output_file`; `omitted_sections` names each part of `data` it leaves out, read with `--section <path>`; `omitted_left` counts any more, `next_page` counts the offers left and gives the option that lists them, and `error_info.field_violations_left` counts the violations not shown. `--output "<workspace>/output/<session>/answer.json"` saves the owner's whole answer, a report's page as the file it names; give it before reading stdin or sending a write in summary mode. Follow the pointer for omitted data; an omission is not an empty value. Legacy `--view full` stdout remains available with a deprecation notice; prefer the summary and saved answer.
- The answer's top-level `next_action` names what something begun waits for or still owes, or a refusal's way out. With none, what follows is yours to choose: `next_requests` stand by name, which ranks nothing, and `next_gives` says what each command gives. A part's own `next_action`, such as a nested `network_access`, describes that part only.
- Send a command you choose from `next_commands` as returned. The installed command or safe uvx prefix and any explicit data root are already carried. If a uvx launch may carry credentials, offers use the environment's installed command. Fill a `next_templates` entry only with its named choices, or wait for its stated condition before running it. Give a command the saved answer with `--from` when it needs the answer’s bound fields. `--choices` fills open fields and never replaces a bound reference.
- For an invalid Feature document or strategy declaration, send its offered controls or inputs request, repair the invalid fields and plan again with the same research choices.
- Take ids, hashes and choices exactly from an answer. A compact id is usable only when unique. An offered edge is navigation, not proof its prerequisites hold; the Host revalidates every continuation.
- Save every answer, declaration and document under `<workspace>/output/<session>/`: `<workspace>` is the workspace you pass with `--workspace`, `output/` is its one folder for what you save, and `<session>` is this session's folder, its date and a short topic such as `2026-12-03-g6-review`. Start one per session; never write into the checkout or elsewhere in the workspace, and never remove an earlier session's folder. The folder is the person's work: the product never deletes it. `alphalattice task show <task> --section storage` reports `output_bytes`, the size of the workspace's whole `output/` folder, every session's folder together. `--output` saves the full answer, `--save-declaration` an editable declaration; `--file` reads a document, `-` reads stdin. A retry may replace a saved JSON/YAML refusal without an admitted Task and prints `output_note`; other files stay protected.
- An answer's `next_requests` are whole, so sending one needs no `--help` or `schema show`. Use help for a field or form the answer lacks.
- Long workflows print request steps and Task stage changes on stderr; stdout stays one envelope. Compact update readback keeps counts, top holdings, dates, review and next steps; read each `omitted_sections` path with `--section <path>`, or save the complete answer with `--output "<workspace>/output/<session>/answer.json"`.

<!-- Generated from the CLI's registered outcomes and _PROCEED meanings. -->
| Exit | Outcome | Do |
| --- | --- | --- |
| 0 | OK | read `status` and `data`, a result's `standing` first; an OK read is not approval or a finished Task |
| 1 | INVALID_INPUT | correct the named command, document or field within scope |
| 2 | REFUSED | request refused or work blocked, cancelled or stopped: read `failure_code`, `fields`, `detail` and `next_requests`; take only an authorized continuation, else report the stop |
| 3 | PENDING | follow the admitted Task or answer its decision; never resubmit queued or running work; use the answer's offered deferral resume after its retry time |
| 4 | NO_HOST | Use an offered start and retry when nothing was submitted. Keep the launcher, workspace and `--data-root` in the offered retry prefix. If it offers a Task read, inspect that Task. Follow an explicitly offered keyed resend with the same key and unchanged answer file. If your role cannot use the route, give the lead the refusal. |
| 5 | NO_ANSWER | the Host is running and its answer is late: start nothing; send the command `next_command` names, which reads or resumes the same work, or the keyed resend it offers |

An accepted bundle submission exits 0; its `task_lifecycle` and offered Task read name the continuing review. Compact answers lead with `status`, `next_action` and `task_id`, repeated from the owner without removing its fields.

A refusal names its owner's code, detail and legal way on; take only that or a person-authorized act, never a workaround. If a compact reference is refused with `compact_reference_requires_full_response:<part>`, save the full answer or read that part with `--section <part>`.

## Failure and recovery

Keep the original Goal, Task and error, and tell a malformed request, a permission refusal, a data decision, a transport event and a product defect apart:

1. For a spelling or shape mistake, send the filled correction as offered. For an unreadable document, read the offered schema, repair the named line and column, and resend the original request. For a content mistake, read its named rule and offered valid values, change only the named field and send the corrected request; restore a missing plan hash from the original answer, never the latest plan. A permission refusal is a stop, not a bug; a code fix grants no authority and never weakens a scientific or integrity check.
2. Take a data decision through its offered preview and confirmation ([pipeline issues](pipeline-issues.md)).
3. After a timeout or lost connection, send the executable `read` printed with the Task id before stage progress: no answer does not prove no work was admitted. Structured `--output` saves the admission first and names `output_file`; without it, no file is saved.
4. Reproduce a product defect, fix its existing owner and add a regression. For changed source, stop only an idle Host you own with `host stop`, serve it again and open its new link.
5. Take the stopped Task's offered resume yourself and say so in one line; replan or cancel only when none is offered. Changed method or input needs new evidence: keep the earlier result and follow the owner's new plan, never rewriting stored bindings.

Reuse completed research; never rebuild data, retrain or rewrite an identity to display or export it. For exact reuse, `task_id: null` means no new Task: read the named publication.

## Inspect and continue answers

The compact view shortens ids to twelve characters and marks omitted sections; an omission is not an empty value. Read a part with `--section <path>`, page with `--list-next --next-from <N>`, or save the whole answer with `--output` when you will continue from it, cite it or hand it on. `answer show --file "<workspace>/output/<session>/answer.json" --list-sections` rereads a saved answer offline, as saved and never reverified; send the owner's read again for the present state. `alphalattice workspace show` is discovery, not validation: `alphalattice study show` verifies a study's evidence, `alphalattice study summary` only its metadata.

## Waits and return visits

Read each command's answer as it is printed; never save an answer to read it back, cut it or parse it. On Claude Code, run long product commands in the foreground with `--max-wait 540` and the Bash call's `timeout` at 600000. If the launch offers `activity wait`, run that command once at the wait boundary below.

A wait is one call, never a poll. `--wait` and `alphalattice activity wait` follow a Task until it ends, needs a decision, is deferred or reports an incident, across Host restarts. Your host's shell call may return before the Task ends. On Claude Code, run the wait or agent verb in the foreground with `--max-wait 540` and the Bash call's `timeout` at 600000, and act on its printed answer: one that reached its cap offers the same command to run again, so no turn ends only to report a wait and no output file is read. On Codex, a turn ends its shell's children, so leave nothing running past it; the Host started with `serve --detach` is apart from them. With no active Codex goal (`get_goal` reads none), `alphalattice activity wait --task <task-id> --notify codex-queue` registers the wake with the Host and returns at once; end your turn, and the line the Host queues when the Task ends, needs a decision or is deferred opens the next, naming the command to read. An agent verb given `--notify codex-queue` registers its first running Task and returns; the wake re-runs the command to continue. When registration answers `local_client.codex_thread_not_found` or `local_client.codex_unreachable`, use the Task wait below inside the turn or start the Host from the same Codex home as your thread and register again. A later failure appears in `wake_delivery` on the thread's next request with the Task read.

Under an active Codex goal, the next goal turn starts before the queued line, which then waits for the person's Steer. Keep the wait inside the turn.

In that Codex turn, use the `wait_task` MCP tool for an admitted Task when the server can resolve its workspace. Pass the same `task_id` and set `deadline_seconds` to 540. When it answers, its `next_action` names what the Task still owes; with none, what follows is yours to choose. Use the scoped CLI wait below for a workspace-local binding unless the MCP server is configured for that workspace. If MCP reports `local_client.workspace_unbound` or times out, read that same Task in its original workspace. In code mode, when `exec` answers `Script running with cell ID`, call `wait` once with that `cell_id` and `yield_time_ms: 600000`: Codex sets no cap of its own on that wait, so never poll it every 30 seconds.

On Codex, to wait for a command's own answer, such as first use or a road checkpoint, or when MCP is unavailable, start the offered command once with `--max-wait 540` and without `--notify`. For a Task wait, use `alphalattice --workspace <workspace> activity wait --task <task-id> --max-wait 540` with the original workspace and Task ID. Start `exec_command` with `yield_time_ms: 30000`. If it gives a live session ID, read it with one `write_stdin` using that ID, `chars: ""` and `yield_time_ms: 300000`. If it still runs at that cap, continue with a long read of that same session. An offer you take from its answer is sent as it stands; taking it is yours. A consent it asks for is the person's.

When that wait is long, the Task's `resource_estimate` or a hold's `held_until` more than about 20 minutes away, tell the person in one line (held until about 18:00 ET; the Host finishes it; I pick it up when you return) and never mark the goal complete: read the Task once on each goal turn, and when the same wait has held three goal turns, set the goal blocked with that reason. The Host finishes the work, and the next session's first read finds it. A goal's wait and `--max-wait` stay inside the turn. `--each-stage` returns at each verified stage; use it only when a stage lets you act early, as when an Evidence unit becomes `PREPARED`. A subagent waits in its own turn or hands the Task to the lead. `recovery list` shows unfinished Tasks and their permitted recovery; a late heartbeat is not a dead Task, and a cancellation request is not a cancellation result. Whenever a first-use step goes to the person, a Claude Code lead keeps `alphalattice activity wait --goal <goal>` in the background: their act's Task ends it. The Host also wakes a Codex lead when the person's act admits work under the first use.

Without `--dir`, the road continues and prepares the review in `output/first-use/review`. Run it in the foreground with `--max-wait 540`; at its cap, run the continuation it prints with its fresh `--output`. On Claude Code, the call that admits a new first use's preparation answers `ASK_THE_PERSON_THEN_RUN_THE_CONTINUATION` at once, only that once: ask its one question, relay the reply when it comes, then run its `next_command` in the foreground. The Host prepares meanwhile. It prepares the data, starts the strategy and joins the review road the Host starts on the date's update, which prepares the Analyst bundles; its first stop is its answer, whose `first_use` names its `strategy_package_id` and, in `steps`, each Task it admitted, the date's update as `dated_update`. Where its data cannot support the strategy, the build stops and the first use stands at its prepared data: its answer is the preparation's, `first_use.stop` naming why, and its next steps are the stop's own offers. When the open Workbench shows the opening's question, `ask_now` is empty and `before_first_use` says so: say its one sentence that points the person to Overview, ask nothing here, and go on; `if_answered_here` keeps its prompt and relay for an answer the person gives you instead. Otherwise send the `ask_now` item's `prompt` (or `prompt_zh`) to Claude Code's `AskUserQuestion` or Codex's `request_user_input_async`. For Codex's blocking `request_user_input`, use its `kind` as the ID, a short header, its `title` as the question and its option strings as option labels. An async acceptance only opens the ask: wait for the person's answer before taking the next road step. Match it to its option and run each argv of the matching `relay` list in order (an issued question's yes is one `decision answer`), replacing the `<their words>` argument verbatim and passing it as one shell-quoted argument, for no as well as yes. If the person says yes and wants you to read the filings yourself, also run `yes_but.you_read_the_filings_yourself`; another part they change is its own command after the yes. The progress or the final answer prints the ask, once. At `RELAY_FIRST_USE_ANSWERS`, the review is waiting for that opening reply: with the question on Overview, run the offered wait; otherwise relay it once. Then run the offered command. Follow its stderr for each request step and the review road's ID and continuation. Preparation previews are preliminary and print when the progress allowance has room. A `WITHHELD` line counts omitted detail by kind.

When a question carries `on_the_page`, the open Workbench already shows it on Overview, under Yours to decide: tell the person it waits for them there instead of asking it again, then run the offered `alphalattice decision wait --decision <id>`. It returns at the person's answer, or after two minutes; if they answer you instead, relay their words. Ask a question in the conversation only when it carries no `on_the_page`. When the wait ends without an answer, end the turn, and run it again when they tell you to go on. The first answer counts: never ask an answered question again, and never relay a yes for what they clicked.

## Studies and features

For execution capacity, daily automation or JSON/YAML conversion, use the [request index](intents.md); these are separate from the study's numerical method.

Continue a saved study with `alphalattice study draft --from "<workspace>/output/<session>/run.json" --save-declaration "<workspace>/output/<session>/next.yaml" --output "<workspace>/output/<session>/draft.json"`, edit the YAML and plan it from the draft; an omitted binding keeps the origin input. A formula feature is one `CREATE` with a `formula`, an explicit `preprocessing_recipe` and a `reason`, trialled against a completed Alpha study from Factor on the same input; a refusal lists eligible studies. Nothing activates by default.
