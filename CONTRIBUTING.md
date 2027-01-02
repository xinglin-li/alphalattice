# Contributing to AlphaLattice
Date: 2026-10-17

Contributions are open. Pull requests to `main` need the public checks to pass and
the maintainer's review; your first pull request asks you to sign the
[Contributor License Agreement](CLA.md) through CLA Assistant. See
[governance](GOVERNANCE.md) for final authority, contribution credit and maintainer
permissions. Issues labelled `good first issue` are a good place to start.

## Propose a change

Open an issue before starting nontrivial work so the maintainer can confirm its
scope. Describe the problem and proposed change with synthetic or redacted
examples. Report security vulnerabilities privately through [SECURITY.md](SECURITY.md).

On your first pull request, sign the [Contributor License Agreement](CLA.md)
through CLA Assistant. Link the agreed issue, describe the change and include
the check results. The maintainer reviews and decides whether to accept it.

## Verification

Install the locked environment and build Local Web before public verification:

```powershell
uv sync --locked --all-extras
uv sync --locked --project third_party/semgrep
npm ci --prefix scripts/test-shape-tools --ignore-scripts --no-audit --no-fund
uv run python scripts/build_local_web_ui.py --product
uv run python scripts/check_playpen.py --all-python --fast
uv run python scripts/build_local_web_ui.py --product --check
```

The source scanner uses the separate Semgrep lock and runs offline. The clone
check verifies its installed npm packages against the locked archives
in npm's cache. If the installation or cache is missing or changed, rerun the
`npm ci` command above before running the check.

The last two commands are the public checks. The build's `--check` compares
the generated output with its sources and checks JavaScript syntax. Tests do
this at session start and build once when output is missing or stale, including
parallel runs; a build failure fails the run with its error. Node.js must be on
PATH for the syntax check. Test temporary directories must be outside the
checkout, for example:

```powershell
$env:ALPHALATTICE_NETWORK_DISABLED = '1'
uv run python -m pytest tests/integration/product_host/test_local_web_service.py tests/integration/local_application/test_local_web_client.py tests/integration/product_host/test_research_flow_answers.py -n auto -m github --basetemp "$env:TEMP/alphalattice-public-tests"
```

The optional Git pre-commit hook also scans staged changes with gitleaks. Install
the official gitleaks 8.30.1 release for your platform and put `gitleaks` on PATH
before using that hook. The hook verifies the executable against the release;
the same exact-value allowances are used by the public CI secret scan. The hook
also checks declared dependencies with deptry and refuses dependency findings.

Full and real-evidence gates require the maintainer's private checkout and
refuse when its inputs are absent.

## How accepted changes ship

The maintainer imports accepted public pull requests into private development
while retaining the contributor's Git authorship. After the required verification,
the maintainer exports each shipped change to this repository and publishes
releases. The public pull request remains the record of the contribution.

## Run from a source checkout

This part is for people who change AlphaLattice or run it from its own code. A person who only
uses it installs with the [install page](docs/public-source/install.md).

### Prerequisites by system

The 0.3.4.1 checkout and wheel use Python 3.14, uv and a browser. A source checkout
uses locked Node dependencies to build the Workbench.
From 0.3.3.1, 0.3.3, 0.3.2, 0.3.1, 0.3.0, 0.2.16, 0.2.15.2, 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13, [upgrade in place](docs/public-source/upgrading.md#upgrade-to-034) using
your existing data root and workspace. From releases before 0.2.10,
[start with a fresh data root and workspace](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md#start-with-fresh-data-on-0210).

- **Windows:** nothing more.
- **macOS:** a Mac with Apple silicon and macOS 14 or later, and nothing more. An Intel Mac cannot install it: a
  package that search needs has no build for one. The models use the OpenMP runtime scikit-learn's package brings, or Homebrew's `libomp`
  where that is installed. Releases up to and including 0.2.16 need `brew install libomp`.
- **Linux:** libatomic1, which the locked Node loads to build the Workbench, and libgomp1, which LightGBM
  loads to train and score models: `sudo apt install libatomic1 libgomp1`, or your distribution's packages.

Linux's are system packages outside the lock. The doctor (`uv run python -m alphalattice.interface.local_application.native_setup doctor`, after the locked sync below)
names any missing under `system_libraries`, and your agent asks you once before installing them.

### First run from a source checkout

Use Windows PowerShell from the checkout root. Your agent follows these steps;
[operating the CLI](.agents/skills/alphalattice-research/references/operating.md)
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
   uses its own file's name among the [agent apps](docs/public-source/agent-apps.md), or `--host agent`,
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
   0.3.4.1. In PowerShell:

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

   The [agent guide](AGENTS.md) says how the agent opens that link visibly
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

#### Release wheel

The [operating reference](.agents/skills/alphalattice-research/references/operating.md)
gives the wheel's locked tool install; no checkout is needed. Run its doctor and
configure with the installed tool's own interpreter, naming your agent folder.
In PowerShell:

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


### Upgrade a checkout


From your existing checkout's root, get the new source:

```powershell
git pull
```

To select a particular release, use `git checkout <release-tag>` with its
published tag. Then follow the locked sync, doctor, and configuration steps in
[First run from a source checkout](#first-run-from-a-source-checkout)
through step 4. Continue with your saved workspace below.

#### Upgrade a release wheel

Download the replacement wheel to a separate installation directory. Replace
`<version>` with its version. Set `--python` to the series that wheel declares:
3.14 for this version. Extract the requirements and
resolver overrides from that same wheel. The replacement command uses
`--force` to replace the existing tool installation.

```powershell
python -c "from zipfile import ZipFile; from pathlib import Path; wheel = ZipFile('alphalattice-<version>-py3-none-any.whl'); Path('alphalattice-runtime-requirements.txt').write_bytes(wheel.read('alphalattice/_runtime/config/release/runtime-requirements.txt')); Path('alphalattice-runtime-overrides.txt').write_bytes(wheel.read('alphalattice/_runtime/config/release/runtime-overrides.txt'))"
uv tool install --force --compile-bytecode --python 3.14 ./alphalattice-<version>-py3-none-any.whl --with-requirements alphalattice-runtime-requirements.txt --constraints alphalattice-runtime-requirements.txt --overrides alphalattice-runtime-overrides.txt
```

To switch between the wheel and checkout methods, first run
`uv tool uninstall alphalattice`. Follow the doctor and configuration steps
under [Release wheel](#release-wheel) with your existing
agent project, then continue with your saved workspace below.


#### The doctor

The doctor checks whether this computer is ready and names what is missing. Run it in the
project folder with `uv run python -m alphalattice.interface.local_application.native_setup doctor`
(add `--host codex` for Codex).

- `host_readiness` lists each requirement. Repair what it names before you begin research, and run the
  doctor again whenever something is missing.
- In a new plugin folder it says `native_bridge.project_declaration_missing` until a project is
  configured. The rest of the report still holds.
- Inside a Codex session it says `BIND_ON_FIRST_RESEARCH_REQUEST`: the running Host binds the session
  at your first request, and there is nothing to configure.
- On macOS and Linux the CPU entry also shows the limit on open files. The Workbench comes built with
  the wheel, and the doctor says whether its files are there.


