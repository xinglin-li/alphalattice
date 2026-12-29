# Install and start

Open a new, empty folder in the agent app you use, follow the steps for that app, then ask your
first question. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) first; it
brings Python and every other package. Linux needs [two system packages](getting-started.md#prerequisites-by-system)
as well.

| You use | Go to |
| --- | --- |
| Claude Code | [Claude Code](#claude-code) |
| Codex or the ChatGPT desktop app | [Codex](#codex) |
| Another agent app | [Agent apps](agent-apps.md) |
| No agent, or a terminal of your own | [Start AlphaLattice 0.3.3](#start-alphalattice-033) |
| A workspace you have already | [Upgrading](upgrading.md) |

## Claude Code

Claude Code 2.1.275 or later. Send these three messages, one after another:

```text
/plugin install alphalattice --marketplace xinglin-li/alphalattice
```

```text
/alphalattice:start
```

```text
How has Rocket Lab done this year?
```

If the second message answers with a terminal command, run that command in a terminal of your own,
in this folder, before you ask.

## Codex

Run these two commands in a terminal, or give them to Codex and ask it to run them:

```text
codex plugin marketplace add xinglin-li/alphalattice
codex plugin add alphalattice@alphalattice-tools
```

Then **open a new session** in the same folder and ask your question. Codex starts AlphaLattice's
server only when a session starts. Plugins work in the Codex terminal and in the ChatGPT desktop
app, not in the IDE extension. The plugin's server starts whether or not you trust the folder.

To work without the plugin, use the
[downloaded release folder](#from-a-downloaded-release-folder) and its Codex settings.

## What happens the first time

1. The plugin downloads AlphaLattice and Python through uv. Until that is done, an answer says how
   many MB have arrived; send the message again a little later.
2. Your agent makes the workspace and asks you once whether it may use the network.
3. It answers your question and gives you the link to the Workbench, the page in your browser that
   shows research, positions and tasks.

Later sessions start from the copy on your computer. [Getting started](getting-started.md) goes on
from here.

## Start AlphaLattice 0.3.3

Without a plugin, one command installs [0.3.3 from PyPI](https://pypi.org/project/alphalattice/0.3.3/),
with the package versions its [release](https://github.com/xinglin-li/alphalattice/releases/tag/v0.3.3)
locks, and starts it. Open a terminal in the folder you chose and run the line for your shell. Then
open the Workbench link it prints.

### Windows PowerShell

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from alphalattice==0.3.3 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.3.3/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.3.3/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

### macOS and Linux

A Mac needs Apple silicon and macOS 14 or later.

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from alphalattice==0.3.3 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.3.3/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.3.3/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser; else printf '%s\n' 'Install uv / 安装 uv: curl -LsSf https://astral.sh/uv/install.sh | sh (https://docs.astral.sh/uv/getting-started/installation/)' >&2; false; fi
```

### What it makes, and how to stop it

- The command makes two folders beside each other: `alphalattice-workspace` holds your work and
  `alphalattice-data` its data. Another AlphaLattice on this computer goes on with its own.
- The service (the Host) runs in that terminal. Ctrl+C stops it.
- A later workspace command starts the Host in the background when none runs; help does not. That one
  outlives the terminal and stops by itself after fifteen idle minutes with no work due.
- To stop the background Host, repeat your launch command with `host stop` in place of
  `serve --no-browser`. Wait until the
  [workspace is released](cli.md#background-host-residency) before you start another.

### Run other commands

Keep your launch command up to and including `--workspace ./alphalattice-workspace` and put the new
command after it, for example `workbench link` for a fresh link.

A workspace made by 0.2.10 or later remembers its data folder. For an older one, keep the data-root
setting you launched it with. If that folder is missing, make it again, or name another with
`--data-root` and its absolute path.

## From a downloaded release folder

Download `alphalattice-0.3.3-py3-none-any.whl`, `alphalattice-runtime-requirements.txt` and
`alphalattice-runtime-overrides.txt` into one folder, open a terminal there and run the line for your
shell. It starts the same Host, with the workspace and its data in subfolders of this folder. The
files are named by their relative paths, so the folder's own path may hold a space (uv splits an
`--overrides` path at its spaces).

For Codex, also save the release's
[`.codex/config.toml`](https://raw.githubusercontent.com/xinglin-li/alphalattice/v0.3.3/.codex/config.toml)
as `.codex/config.toml` in this folder, then open a new session there.

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from ./alphalattice-0.3.3-py3-none-any.whl --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from ./alphalattice-0.3.3-py3-none-any.whl --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser; else printf '%s\n' 'Install uv / 安装 uv: curl -LsSf https://astral.sh/uv/install.sh | sh (https://docs.astral.sh/uv/getting-started/installation/)' >&2; false; fi
```

## First-use doctor

The doctor checks whether this computer is ready and names what is missing. Run the line for your
shell in the launch folder. It reads for Claude Code; for Codex, change `claude-code` to `codex` at
its end.

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from alphalattice==0.3.3 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.3.3/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.3.3/alphalattice-runtime-overrides.txt python -m alphalattice.interface.local_application.native_setup --project . doctor --host claude-code } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from alphalattice==0.3.3 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.3.3/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.3.3/alphalattice-runtime-overrides.txt python -m alphalattice.interface.local_application.native_setup --project . doctor --host claude-code; else printf '%s\n' 'Install uv / 安装 uv: curl -LsSf https://astral.sh/uv/install.sh | sh (https://docs.astral.sh/uv/getting-started/installation/)' >&2; false; fi
```

- `host_readiness` lists each requirement. Repair what it names before you begin research, and run the
  doctor again whenever something is missing.
- In a new plugin folder it says `native_bridge.project_declaration_missing` until a project is
  configured. The rest of the report still holds.
- Inside a Codex session it says `BIND_ON_FIRST_RESEARCH_REQUEST`: the running Host binds the session
  at your first request, and there is nothing to configure.
- On macOS and Linux the CPU entry also shows the limit on open files. The Workbench comes built with
  the wheel, and the doctor says whether its files are there.

## When it does not install

| You see | Do this |
| --- | --- |
| `uvx` is not found | Install uv and open the terminal again |
| Codex has no `serve_workspace` tool | The server has not started. Open a new session in the same folder |
| A new session still has none | Check the network. With project settings instead of the plugin, trust the folder too |
| `data_layer.host_running` | Another workspace uses the same data folder. Stop it, or give the new workspace a data folder of its own |
| Windows says an extension's path is too long | In PowerShell, run `$env:UV_TOOL_DIR = "$env:LOCALAPPDATA\uvt"` and install again |

## How the plugin starts its server

The plugin starts AlphaLattice's server through uv ([how it starts](cli.md#mcp-over-stdio)). When a
release is tested from its own wheel, the plugin copy's manifest starts the server with the same
resolver, wheel and dependency arguments as the recorded launch.

## Remove AlphaLattice

Your research stays on your computer until you delete it.

1. Stop the Host of each workspace: your launch command with `host stop` in place of
   `serve --no-browser`.
2. Copy anything you want to keep. A workspace folder and its data folder belong together;
   `.alphalattice/user` in your project holds your own notes and settings for the agent.
3. Remove the program. The commands on this page keep it in uv's package cache:
   `uv cache clean alphalattice` clears AlphaLattice, and `uv cache prune` clears what nothing uses
   any more. If you ran `uv tool install`, run `uv tool uninstall alphalattice`. In Claude Code, open
   `/plugin` and uninstall AlphaLattice there.
4. Delete the folder you started it in, with its workspace and data subfolders, and then the
   folders below. **The first one holds every workspace's backups,** so delete it last.

| Windows | macOS and Linux | What it holds |
| --- | --- | --- |
| `%LOCALAPPDATA%\AlphaLattice` | `~/.local/share/alphalattice` | backups, the model that reads filings, and the data of a workspace started without its own data folder |
| `%LOCALAPPDATA%\AlphaLatticeCache` | `~/.cache/alphalattice` | caches that are rebuilt when missing |
| `%USERPROFILE%\.alphalattice` | `~/.alphalattice` | where an earlier version noted the place of that model; it may be absent |

A folder you named yourself, with `ALPHALATTICE_DATA_ROOT`, `ALPHALATTICE_BACKUP_ROOT`,
`ALPHALATTICE_MODEL_STORE` or `ALPHALATTICE_CACHE_ROOT`, is where you put it.
