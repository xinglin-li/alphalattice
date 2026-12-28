# Install and start

## Start AlphaLattice 0.3.2

Open a terminal in the folder where you want your workspace. Run the
command for your shell. It installs [0.3.2 from PyPI](https://pypi.org/project/alphalattice/0.3.2/)
with the package versions its [release](https://github.com/xinglin-li/alphalattice/releases/tag/v0.3.2)
locks, and starts the local Host. It uses the `alphalattice-workspace` and
`alphalattice-data` subfolders, so an older Host can keep serving on its own
machine data root. Open the Workbench
link printed by the Host. This Host runs in the terminal; Ctrl+C stops it. Once it
has stopped, a supported workspace command starts a Host in the background
(help does not, and rerunning this `serve` command runs its Host in the terminal
again). The background Host outlives the terminal and stops after fifteen idle
minutes when it has no work due. To stop it, keep the launcher prefix through
`--workspace ./alphalattice-workspace` and replace `serve --no-browser` with
`host stop`. Keep the data-root setting from your launch. Before starting a
replacement, wait for the [workspace lease to be released](cli.md#background-host-residency).

For follow-up commands in a new session, keep the launcher prefix through
`--workspace ./alphalattice-workspace`. Starting in AlphaLattice 0.2.10, a new workspace
remembers its data root, so you can leave out the data-root setting. For an older
workspace, keep its setting if it uses a separate data root. If the recorded
folder is missing, create it again or pass `--data-root` with the absolute path
to the new data root. See [Getting started](getting-started.md) for system
prerequisites and [Upgrading](upgrading.md) for existing workspaces.

### Windows PowerShell

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from alphalattice==0.3.2 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.3.2/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.3.2/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

### macOS and Linux

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from alphalattice==0.3.2 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.3.2/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.3.2/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser; else printf '%s\n' 'Install uv / 安装 uv: curl -LsSf https://astral.sh/uv/install.sh | sh (https://docs.astral.sh/uv/getting-started/installation/)' >&2; false; fi
```

## From a downloaded release folder

If you downloaded `alphalattice-0.3.2-py3-none-any.whl`,
`alphalattice-runtime-requirements.txt` and `alphalattice-runtime-overrides.txt` into one
folder, open a terminal inside that folder and run the command for your shell. It names the
three files by their relative paths, so it works when the folder's path holds a space
(uv splits an `--overrides` path at its spaces). It starts the same Host as the commands
above, with the workspace and data in subfolders of this folder. For Codex, also save the
release's [`.codex/config.toml`](https://raw.githubusercontent.com/xinglin-li/alphalattice/v0.3.2/.codex/config.toml)
as `.codex/config.toml` in this folder, then open a new session there: Codex starts
AlphaLattice's server only when a session starts.

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from ./alphalattice-0.3.2-py3-none-any.whl --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from ./alphalattice-0.3.2-py3-none-any.whl --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser; else printf '%s\n' 'Install uv / 安装 uv: curl -LsSf https://astral.sh/uv/install.sh | sh (https://docs.astral.sh/uv/getting-started/installation/)' >&2; false; fi
```

## First-use doctor

Run the full command for your shell below from the launch folder. It checks readiness for
Claude Code (`--host claude-code`); for Codex, change it to `--host codex`.
Use its `host_readiness` report to decide any repairs before
research. Run the same doctor again when a required dependency is missing.
The wheel includes a built Workbench. Its doctor reports readiness for the
packaged assets. The CPU entry also shows the effective open-file limit on
POSIX, from the workspace Host when a Session is bound.

In a fresh plugin folder the doctor reports `native_bridge.project_declaration_missing`
until you configure a project for Session binding. It still reports readiness.
For workspace commands, keep the explicit `--workspace` from the launch guide.
Inside a Codex session it reports `BIND_ON_FIRST_RESEARCH_REQUEST` instead: the served
Host binds the session on its first research request, so no configure or bind step is needed.

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from alphalattice==0.3.2 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.3.2/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.3.2/alphalattice-runtime-overrides.txt python -m alphalattice.interface.local_application.native_setup --project . doctor --host claude-code } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from alphalattice==0.3.2 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.3.2/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.3.2/alphalattice-runtime-overrides.txt python -m alphalattice.interface.local_application.native_setup --project . doctor --host claude-code; else printf '%s\n' 'Install uv / 安装 uv: curl -LsSf https://astral.sh/uv/install.sh | sh (https://docs.astral.sh/uv/getting-started/installation/)' >&2; false; fi
```

## Claude Code

Run this command in Claude Code 2.1.275 or later to add the AlphaLattice marketplace
and install the plugin. Then use `/alphalattice:start` in your chosen workspace. You can also give
your agent the [repository link and a research intent](getting-started.md).

```text
/plugin install alphalattice --marketplace xinglin-li/alphalattice
```

The plugin starts AlphaLattice's server through uv, the one thing to install first
([how it starts](cli.md#mcp-over-stdio)). When a release runner
loads a plugin copy for an isolated wheel, that copy's manifest starts MCP through the
same resolver, wheel and dependency arguments as the recorded AlphaLattice launch.

## Codex

Run these two commands in a terminal, or give them to Codex and ask it to run them. Then
open a new session in the folder you want to work in and send your request. Plugins work in
the Codex terminal and in the ChatGPT desktop app, not in the IDE extension.

```text
codex plugin marketplace add xinglin-li/alphalattice
codex plugin add alphalattice@alphalattice-tools
```

You do not have to trust the folder for the plugin's server to start. In a folder where you
want no plugin, use the [downloaded release folder](#from-a-downloaded-release-folder)
and its Codex settings instead.

## Remove AlphaLattice

Your research stays on your computer until you delete it.

1. Stop the Host of each workspace: your launch command with `host stop` in place of
   `serve --no-browser`.
2. Copy anything you want to keep. A workspace folder and its data folder belong together;
   `.alphalattice/user` in your project holds your own notes and settings for the agent.
3. Remove the program. The commands on this page keep it in uv's package cache, with the packages
   it needs: `uv cache clean alphalattice` clears AlphaLattice, and `uv cache prune` clears what
   nothing uses any more. If you ran `uv tool install`, run `uv tool uninstall alphalattice`. In
   Claude Code, open `/plugin` and uninstall AlphaLattice there.
4. Delete the folder you started it in, with its workspace and data subfolders, and then the
   folders below. **The first one holds every workspace's backups,** so delete it last.

| Windows | macOS and Linux | What it holds |
| --- | --- | --- |
| `%LOCALAPPDATA%\AlphaLattice` | `~/.local/share/alphalattice` | backups, the model that reads filings, and the data of a workspace started without its own data folder |
| `%LOCALAPPDATA%\AlphaLatticeCache` | `~/.cache/alphalattice` | caches that are rebuilt when missing |
| `%USERPROFILE%\.alphalattice` | `~/.alphalattice` | where an earlier version put that model; it may be absent |

A folder you named yourself, with `ALPHALATTICE_DATA_ROOT`, `ALPHALATTICE_BACKUP_ROOT`,
`ALPHALATTICE_MODEL_STORE` or `ALPHALATTICE_CACHE_ROOT`, is where you put it.
