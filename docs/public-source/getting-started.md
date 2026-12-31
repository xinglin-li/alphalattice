# Getting started
Last checked: 2026-12-28 against 0.3.2 at develop `e5f3c4c038c120edbfb99fdb39c70891249d7461`

For the versioned wheel command and Claude Code plugin, see
[Install and start](install.md) / [安装并启动](install.md).

Give your agent the repository link and one research intent. It sets AlphaLattice up
in your folder, following [For AI agents](../../README.md#for-ai-agents), and asks you to
open a new session there and send the intent again. The Claude Code plugin continues in
the same session. The
[setup procedure](../../.agents/skills/alphalattice-research/references/operating.md)
covers locked Python 3.14 and uv dependencies, the editable checkout or installed
wheel, and Local Web. The [README](../../README.md) states the scope of platform checks.

## Prerequisites by system

The 0.3.2 checkout and wheel use Python 3.14, uv and a browser. A source checkout
uses locked Node dependencies to build the Workbench.
From 0.3.1, 0.3.0, 0.2.16, 0.2.15.2, 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13, [upgrade in place](upgrading.md#upgrade-from-031) using
your existing data root and workspace. From releases before 0.2.10,
[start with a fresh data root and workspace](upgrading.md#start-with-fresh-data-on-0210).

- **Windows:** nothing more.
- **macOS:** nothing more. The models use the OpenMP runtime scikit-learn's package brings, or Homebrew's `libomp`
  where that is installed. Releases up to and including 0.2.16 need `brew install libomp`.
- **Linux:** libatomic1, which the locked Node loads to build the Workbench, and libgomp1, which LightGBM
  loads to train and score models: `sudo apt install libatomic1 libgomp1`, or your distribution's packages.

Linux's are system packages outside the lock. The doctor (`uv run python -m alphalattice.interface.local_application.native_setup doctor`, after the locked sync below)
names any missing under `system_libraries`, and your agent asks you once before installing them.

## First run from a source checkout

Use Windows PowerShell from the checkout root. Your agent follows these steps;
[operating the CLI](../../.agents/skills/alphalattice-research/references/operating.md)
holds the installation and launch procedure.

1. Install the locked environment before running any product module:

   ```powershell
   uv sync --locked --all-extras
   ```

2. Read the setup requirements with that environment's interpreter:

   ```powershell
   uv run python -m alphalattice.interface.local_application.native_setup doctor
   ```

   For each missing `host_readiness` item, follow its `who_decides` and repair
   instructions. Only missing items carry `who_decides`; it is not an outstanding
   decision on an item already present. Commands are under `facts.commands`, or
   `facts.command` for the Workbench build. Typical checkout repairs are:

   ```powershell
   uv run python scripts/build_local_web_ui.py --product
   uv export --locked --all-extras --no-dev --no-emit-project --no-hashes --output-file .venv/alphalattice-runtime-requirements.txt
   uv run python -c "from pathlib import Path; from scripts.release.wheel_build import runtime_overrides; Path('.venv/alphalattice-runtime-overrides.txt').write_bytes(runtime_overrides().encode())"
   uv tool install --compile-bytecode --python 3.14 --editable . --with-requirements .venv/alphalattice-runtime-requirements.txt --constraints .venv/alphalattice-runtime-requirements.txt --overrides .venv/alphalattice-runtime-overrides.txt
   ```

   Run the retrieval runtime's offline fill exactly as the doctor prints it.
   If its package cache is cold, follow its returned network form within the
   stated download permission. If the installed command is off PATH, the agent can
   use the absolute binding the setup returns without restarting the shell. You can
   instead run `uv tool update-shell` and restart the session or terminal. Dependency
   repairs outside the lock require your permission.

3. Configure the agent project from the same checkout root:

   ```powershell
   uv run python -m alphalattice.interface.local_application.native_setup configure --host claude-code
   ```

   Use `--host codex` for Codex; omitting the flag selects Codex. Any other agent
   uses its own file's name among the [agent apps](agent-apps.md), or `--host agent`,
   and goes on in the same session. On Claude Code,
   the installing agent continues in the same session by reading `continue_here`'s files.
   On Codex, open a new session in this folder: the server starts only with a session. In a shell
   with no agent session, give the doctor the same `--host` choice; otherwise it
   defaults to Codex.

4. Run the doctor again after repairs and configuration. Finish missing required
   setup before the first use. Workspace-dependent readings can remain unavailable
   before its Host starts; the optional user layer and its backup are not research
   prerequisites.

5. Choose a fresh data root, then start one Host on a new workspace and keep
   its printed launch link. Run in a folder whose `alphalattice-data` is new for
   0.3.2.

   ```powershell
   $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'
   alphalattice --workspace "workspaces/my-research" serve --no-browser --detach
   ```

   On Claude Code desktop, the agent can start it in the app's Terminal panel.
   Without a panel, the first start can ask you to run the offered
   `terminal_command` once in a terminal you own, outside the agent's command
   shell. If the answer includes `terminal_environment`, set those environment
   variables in that terminal before running the command. Tell the agent when
   the Host is running so it can continue. On Windows, Codex
   starts it with the AlphaLattice tool `serve_workspace` and the arguments the answer gives. If
   that tool is missing, open a new session in the folder and trust the folder when asked. An app that runs its commands in a
   sandbox on Windows, such as DeepSeek Harness, is refused the start and given the command to run
   outside the sandbox: approve it there, or run it in your own terminal. A detached Host
   stops after 15 idle minutes when no work is due. To keep it resident, add
   `--resident` for one launch or set `ALPHALATTICE_HOST_RESIDENT=1` for future
   launches. This startup step is separate from the network-permission question. Follow the returned startup answer and keep its ready link.

   The [agent guide](../../AGENTS.md) says how the agent opens that link visibly
   in its coding app's Workbench pane. For a Host already serving this workspace,
   run `alphalattice --workspace "workspaces/my-research" workbench link` and open
   the `workbench.launch_url` in the coding app's pane or in your browser.

6. If the doctor says the configured project has no native Session binding,
   run the offered bind command from that project, in the intended agent session,
   once the workspace Host is ready. Keep the same data root.

   ```powershell
   alphalattice --workspace "workspaces/my-research" session bind
   ```

7. Start the first use with your exact sentence and the date you named:

   ```powershell
   alphalattice --workspace "workspaces/my-research" first-use prepare --sentence "<your own words>" --date 2026-10-19
   ```

   A bound agent session carries its goal automatically. A shell with no agent
   session must keep naming the workspace and add `--goal <goal_id>` from the
   first-use answer on later steps. The same sentence and date reuse this
   workspace's first use; follow its returned next action.

### Release wheel

The [operating reference](../../.agents/skills/alphalattice-research/references/operating.md)
gives the wheel's locked tool install; no checkout is needed. Run its doctor and
configure with the installed tool's own interpreter, naming your agent folder:

```powershell
$toolDir = uv tool dir
& "$toolDir/alphalattice/Scripts/python.exe" -m alphalattice.interface.local_application.native_setup --project "<agent-project>" doctor --host claude-code
& "$toolDir/alphalattice/Scripts/python.exe" -m alphalattice.interface.local_application.native_setup --project "<agent-project>" configure --host claude-code
```

On macOS and Linux that interpreter is `bin/python`. Use `--host codex` in both
commands for Codex. After configuration, read the files named in
`continue_here` and run the doctor again.
Start the Host with a fresh data root and a new workspace from the configured
agent project. In PowerShell:

```powershell
$env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'
alphalattice --workspace "./alphalattice-workspace" serve --no-browser
```

In bash:

```bash
export ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data"
alphalattice --workspace "./alphalattice-workspace" serve --no-browser
```

Keep this data root for subsequent commands. If the doctor asks you to bind
the Session, use its `session bind` command from the intended agent session,
naming this workspace. Follow the same first-use and goal rules above.

## First preparation

The [README overview](../../README.md#what-you-can-say-to-it) describes
both supported uses. To see one before you start, ask for the trial:

- **Example workspace:** run `alphalattice demo`. It opens a finished workspace in
  your browser: a strategy, its holdings over a few days, the reviews and one
  research with every version it tried. Nothing is downloaded, no agent runs and
  nothing can be changed in it.
- **Five-minute trial:** say `Show me a five-minute trial.` It downloads about
  150 MB the first time: prices of the Nasdaq-100 stocks, SEC filings for the
  eight it reviews and two small models that search them. All of it stays on this
  computer, and the trial's network access closes when it ends. The agent ranks
  the Nasdaq-100 by each stock's return over the past year, its last month left
  out, reviews the first eight and shows a sample report: an illustration, never
  positions to hold.
- **A question first:** in a new folder, ask about any company by its symbol, such as `How has
  RKLB done this year?`. It is answered at once and needs no list; the first use can come later.
- **First use:** start in a new folder with your intent, or
  `Positions for <date>, reviewed.` The agent prepares the Nasdaq-100's data and
  starts one short strategy file, which you can open, ask about and change, then
  follows the date's positions through review, committee discussion and a report.
  While you read that first portfolio, the prices of the earlier years come in by
  themselves and the file is judged on them, with each day read on the companies the
  index held that day. Strategies then shows the result and names each company whose
  prices are missing. Nobody asks you for this; stop its Task on the page to end it.
  To train two models on about 500 companies instead, ask for the S&P 500.
  It asks one question: whether to keep the workspace up to date each day. A yes
  allows market data and SEC filings within the default budget (3 per issuer, 600
  documents and 3 GB overall), and up to three helpers of your agent to read the
  filings on your own plan's usage, until you tell it to stop. In an app that starts no
  helpers, the question says that the same agent reads the filings itself. Once the first use is
  over, the same yes turns the daily update on for the strategy that runs: each trading
  day, while AlphaLattice is running, it updates the data and the research positions by
  itself. The yes also covers the changes an index makes to its own companies: once two
  trading days have read the same change, and none between them read another, the update
  takes it. The report names who joined and who left, and the next trading day's names the
  position that exits. It still asks
  you about an unusual one, such as many companies at once or a company that only changed
  its ticker. You can change any part by saying so. First use continues without waiting
  for your answer. First use convenes its own committee and completes after the floor
  closes. A later
  date gives the portfolio manager's view instead. You can ask for a committee on
  one date, or on every day, at any time.
- **A day's review:** the daily update does not review by itself. Open a new session
  in the same folder and say `Positions for <next session>, reviewed.` It uses the
  installed strategy and standing network yes to update data and produce that session's
  reviewed research positions, following your daily committee setting. It asks nothing
  further unless a decision belongs to you.

Your first-use sentence becomes the goal's unchanged objective. Its delegation
lasts 24 hours from opening: the agent handles the admitted preparation and
starts the strategy, telling you each act. Accepted submission, abandonment or
expiry ends that delegation. The separate continuing permission above survives
it. The [agent guide](../../AGENTS.md) owns the flow and the list of
[person decisions](../../AGENTS.md#what-only-a-person-decides).

Follow Tasks, results and review in the Workbench. Ask the agent to stop the book or to
run [another strategy in its place](cli.md#put-another-strategy-to-work). **Daily update** in
Settings turns the automatic updates off. To stop the goal, use **Stop** in Local Web or ask the agent to
abandon it; cancel a running Task separately.

An answer can name a next step. A refusal can identify a data shortfall, missing
permission or required decision; read its explanation and permitted continuation.
A provider deferral retains fetched listings and names when the existing
preparation can resume. After a fault in a first use, the agent follows the printed continuation in the same workspace. If the Host stopped after accepting work, the answer shows how to restart it and read the existing Task.
[Data and care](data-and-care.md) explains recovery.

Workspace network access starts closed, and `ALPHALATTICE_NETWORK_DISABLED=1`
keeps the process offline even when its workspace setting allows access.
Research calculations are held offline. An admitted preparation answer's offered
confirmation is sent; network access becomes a step only when a refusal names it.
A first-use delegation can authorize that step only while its terms hold and
never replaces your own network setting. [Privacy](privacy.md#workspace-network-and-consent)
gives the exact consent words, activity disclosure and controls for stopping access.

## Try a strategy idea

Ask the agent to judge several versions of one rule, using `strategy judge --vary` or naming the files together. Set `universe` in each file to choose a supported list the workspace can read. For a saved table that already ranks the names, start with `strategy new --from-table`. Read each version's verdict, try count and judged dates with its return. See [how to judge a strategy](extending.md#a-strategy-of-your-own).

In a workspace where a strategy runs, `strategy limits` shows the owner's current limits. Tell the agent what to cap. The Host asks for your decision when one is required. On **Evaluation**, you can adopt a finished result, ask for another try or drop it.

## Measured preparation and CPU budget

In 0.3.2's measured runs on the Nasdaq-100, first use reached the committee's
report in 9.0 minutes with Claude Code and Haiku and 14.5 minutes with Codex and
GPT-6 Luna; the [0.3.2 release notes](release-notes.md#032) hold the table.

```powershell
alphalattice cpu-budget show
alphalattice cpu-budget set --cores 8
alphalattice cpu-budget set --cores auto
```

`show` reports capacity, load and work. `auto` uses processors not already
busy when work starts; a positive count bounds preparation CPU use without
changing the calculation. Queue capacity is a separate `--queue` setting.
The Host sizes its shared catalog's DuckDB pools at startup. Restart the Host
to apply a changed budget to those pools.

After preparation publishes an input, [Research flows](research-flows.md)
explains the research choices. [CLI](cli.md) explains answers and continuations,
and [Third-party data](third-party-and-data.md) describes sources, model packs
and their terms.
