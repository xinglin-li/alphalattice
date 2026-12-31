# Install and start

Open a new, empty folder in your agent app, follow the steps for that app, then ask your
first question. Choose how you work:

| You use | Go to |
| --- | --- |
| Claude Code | [Claude Code](#claude-code) |
| Codex or the ChatGPT desktop app | [Codex](#codex) |
| Another agent app | [Agent apps](agent-apps.md) |
| A terminal, with no agent | [In a terminal](#in-a-terminal) |
| A workspace you already have | [Upgrading](upgrading.md) |

The plugins of Claude Code and Codex start AlphaLattice through
[uv](https://docs.astral.sh/uv/getting-started/installation/), a free installer. If you have none, install it
first and open the app again. The line for a terminal brings uv by itself.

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

If the second message answers with a terminal command, run that command in a terminal of your
own, in this folder, before you ask.

## Codex

Run these two commands in a terminal, or give them to Codex and ask it to run them:

```text
codex plugin marketplace add xinglin-li/alphalattice
codex plugin add alphalattice@alphalattice-tools
```

Then **open a new session** in the same folder and ask your question. Plugins work in the Codex
terminal and in the ChatGPT desktop app, not in the IDE extension.

## What happens the first time

1. The plugin downloads AlphaLattice and Python through uv. Until that is done, an answer says how
   many MB have arrived; send the message again a little later.
2. Your agent makes the workspace and reads the public data of the companies you named.
3. It answers your question and gives you the link to the Workbench, the page in your browser that
   shows research, positions and tasks.

Later sessions start from the copy on your computer. [Getting started](getting-started.md) goes on
from here.

## In a terminal

Windows, in PowerShell:

```powershell
irm https://alphalattice.dev/install.ps1 | iex
```

Mac and Linux:

A Mac needs Apple silicon and macOS 14 or later.

```bash
curl -LsSf https://alphalattice.dev/install.sh | sh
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

**What your computer needs**

- Windows: nothing more.
- Mac: Apple silicon and macOS 14 or later. An Intel Mac cannot install AlphaLattice.
- Linux: two system packages, `libatomic1` and `libgomp1`. On Ubuntu or Debian:
  `sudo apt install libatomic1 libgomp1`.

**To stop it:** press Ctrl+C in the terminal where `alphalattice serve` runs.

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

1. Stop AlphaLattice with Ctrl+C in its terminal.
2. Copy anything you want to keep. A workspace folder and its data folder belong together. Your
   agent's own notes and settings are in `.alphalattice/user` in your project.
3. Remove the program with `uv tool uninstall alphalattice`. In Claude Code, open `/plugin` and
   uninstall AlphaLattice there.
4. Delete the folder you started it in, with its workspace and data folders.
5. To clear everything, delete the folders below as well. **The first one holds every workspace's
   backups,** so delete it last.

**Backups, the model that reads filings, and the data of a workspace started without its own data
folder**

A folder you named yourself, with `ALPHALATTICE_DATA_ROOT`, `ALPHALATTICE_BACKUP_ROOT`,
`ALPHALATTICE_MODEL_STORE` or `ALPHALATTICE_CACHE_ROOT`, is where you put it.
