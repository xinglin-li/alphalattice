# Getting started


Open a new, empty folder in your agent app and [install AlphaLattice there](install.md). Then say what
you want to know. This page goes from the first question to the first portfolio, and ends with what an
engineer needs to run it from the source.

To hand the setup to your agent, give it the repository's link and one request. It follows
[For AI agents](../../README.md#for-ai-agents), sets the folder up and asks you to open a new session
and send the request again. The Claude Code plugin goes on in the same session.

## Ask a question first

Ask about any company, fund or index by its name or symbol:

```text
How has Rocket Lab done this year?
```

AlphaLattice makes the workspace, asks once whether it may use the network, brings in the prices and
answers. There is no list to choose first. An industry, a ranking or a strategy needs a list; the answer
says so and names the first use, which can come later in the same folder.

## First preparation

For research positions on a day, name the day:

```text
Positions for December 22, 2026, reviewed.
```

1. Your agent prepares the Nasdaq-100's data and runs one short strategy file, which you can open, ask
   about and change. For some 500 companies and two trained models, ask for the S&P 500.
2. It follows the day's positions through a review of the companies' SEC filings and a committee, and
   writes the report.
3. While you read, the prices of the earlier years come in by themselves and the file is judged on them,
   each day read on the companies the index held that day. **Strategies** then shows the result and names
   each company whose prices are missing. Nobody asks you for this; stop its Task on the page to end it.

### The one question it asks

First use asks whether to keep the workspace up to date each day, and goes on without waiting for your
answer. A yes allows, until you say stop:

- market data and SEC filings within the default budget: 3 per issuer, 600 documents and 3 GB overall;
- up to three helpers of your agent to read the filings, on your own plan's usage. In an app that starts no
  helpers, the question says that the same agent reads them;
- once the first use is over, the daily update of the strategy that runs;
- the changes an index makes to its own companies, once two trading days have read the same change and none
  between them read another. The report names who joined and who left, and the next trading day's names the
  position that exits.

It still asks you about an unusual change, such as many companies at once or a company that only changed
its ticker. You can change any part by saying so.

### What your agent may do for you

Your first sentence becomes the goal, and nobody rewrites it. For 24 hours your agent handles the
preparation and starts the strategy, and tells you each act. A finished, abandoned or expired first use
ends that. The yes to the daily update stands until you take it back. The
[agent guide](../../AGENTS.md) lists [what only a person decides](../../AGENTS.md#what-only-a-person-decides).

## Each trading day

With the daily update on, prices and research positions are updated on every trading day while
AlphaLattice runs. The update does not review by itself. For a reviewed report, open a new session in the
same folder and say `Positions for <next session>, reviewed.` It updates the data, reviews that day's
positions and follows your committee setting. It asks nothing further unless a decision is yours.

The update begins two hours after the US market closes, as a rule at 18:00 in New York. If the computer is
asleep then, the update begins once it wakes. If it was off, AlphaLattice has to run again first, because it
does not start with the computer. Ask your agent, for example: `Bring my positions up to date.` One update
then works out every trading day that was missed, in order.

Positions that are ready before the market opens for them are in time. Later ones are kept and marked as
not in time, and do not count when AlphaLattice says
[how the strategy has done since it began](cli.md#see-whether-it-still-does-as-its-history-did).

A first use holds its own committee. A later day gives the portfolio manager's view instead; ask for a
committee on one day, or on every day, whenever you like.

Ask the agent to stop the book or to run [another strategy in its place](cli.md#put-another-strategy-to-work).
**Daily update** in Settings turns the automatic updates off. **Stop** in the Workbench ends a goal; a
running Task is canceled separately.

## Try a strategy idea

```text
Does buying last year's biggest winners beat holding the whole list? Try eight versions, one change at a time.
```

Your agent writes the versions and judges each. Read a version's return together with its verdict, how many
were tried and which days were judged ([how to read it](https://alphalattice.dev/docs/guide/strategy-lead/)).

- `strategy judge` with `--vary` writes and judges a set of versions of one file. Name several files together,
  without `--vary`, to judge files you have.
- `universe` in each file chooses the list, from those the workspace can read.
- `strategy new my-idea --from-table ranked --score score` starts from a saved table that already ranks the names.
- `strategy limits` shows the limits you have set. Tell the agent what to cap; it asks for your decision
  where one is needed.

On **Evaluation** you adopt a finished result, ask for another try or drop it. See
[a strategy of your own](extending.md#a-strategy-of-your-own).

## Look before you begin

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

## When it stops or refuses

Every answer names a next step. A refusal says what is missing: data, a permission or a decision of yours.
Read the reason, then run the command it gives.

- After a fault in a first use, the agent follows the printed step in the same workspace. What was done stays.
- When the price provider asks to wait, the stocks and names already fetched are kept, and the preparation
  goes on from there.
- When the Host stopped after it took a piece of work, the answer shows how to start it again and read that Task.

[Data and care](data-and-care.md) explains recovery.

## Network access

A workspace starts with its network closed. `ALPHALATTICE_NETWORK_DISABLED=1` keeps AlphaLattice offline
even where the workspace allows access. Research computes offline. Your agent goes to the network only when
an answer names it as the missing step and your yes covers it; a first use never replaces your own setting.
[Privacy](privacy.md#workspace-network-and-consent) gives the exact words of consent, what is shown of each
access and how to stop it.

## Prerequisites by system

The 0.3.3 checkout and wheel use Python 3.14, uv and a browser. A source checkout
uses locked Node dependencies to build the Workbench.
From 0.3.2, 0.3.1, 0.3.0, 0.2.16, 0.2.15.2, 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13, [upgrade in place](upgrading.md#upgrade-from-032) using
your existing data root and workspace. From releases before 0.2.10,
[start with a fresh data root and workspace](upgrading.md#start-with-fresh-data-on-0210).

- **Windows:** nothing more.
- **macOS:** a Mac with Apple silicon and macOS 14 or later, and nothing more. An Intel Mac cannot install it: a
  package that search needs has no build for one. The models use the OpenMP runtime scikit-learn's package brings, or Homebrew's `libomp`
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
   0.3.3.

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

## Measured preparation and CPU budget

In 0.3.3's measured runs on the Nasdaq-100, first use reached the committee's
report in 9.6 minutes with Claude Code and Haiku and 17.0 minutes with Codex and
GPT-6 Luna; the [0.3.3 release notes](release-notes.md#033) hold the table.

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
