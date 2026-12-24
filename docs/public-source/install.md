# Install and start / 安装并启动

## Start AlphaLattice 0.2.16

Open a terminal in the folder where you want your workspace. Run the
command for your shell. It installs [0.2.16 from PyPI](https://pypi.org/project/alphalattice/0.2.16/)
with the package versions its [release](https://github.com/xinglin-li/alphalattice/releases/tag/v0.2.16)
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

## 启动 AlphaLattice 0.2.16

在你选定的工作区目录中打开终端，执行适合当前终端的命令。它会[从 PyPI 安装 0.2.16](https://pypi.org/project/alphalattice/0.2.16/)，
依赖版本以[该版本的发布文件](https://github.com/xinglin-li/alphalattice/releases/tag/v0.2.16)锁定的为准，然后启动本地 Host，并使用 `alphalattice-workspace` 和
`alphalattice-data` 子目录。旧版 Host 可继续使用自己的机器数据根目录。打开 Host
打印的 Workbench 链接。这个 Host 在终端中运行，按 Ctrl+C 停止它。它停止后，受支持的工作区命令会在后台启动一个 Host
（帮助命令不会；再次运行本页的 `serve` 命令仍会在终端中运行 Host）。关闭终端后，后台 Host 会继续运行。没有待处理的工作时，空闲十五分钟后会自动停止。
要停止 Host，请沿用截至 `--workspace ./alphalattice-workspace` 的启动命令前缀，
将 `serve --no-browser` 换成 `host stop`，并保留启动时的数据根设置。
等到[工作区写入租约释放](cli.md#background-host-residency)后，再启动新的 Host。

在新会话中执行后续命令时，请沿用截至
`--workspace ./alphalattice-workspace` 的命令前缀。从 AlphaLattice 0.2.10 开始，新建的工作区会记住数据根目录，
可以省略数据根设置。使用独立数据根目录的旧工作区仍需沿用原有设置。如果记录的目录不存在，
请重新创建该目录，或通过 `--data-root` 指定新的绝对路径。系统依赖见[入门](getting-started.md)，
已有工作区的处理方式见[升级](upgrading.md)。

### Windows PowerShell

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from alphalattice==0.2.16 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.2.16/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.2.16/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

### macOS and Linux / macOS 和 Linux

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from alphalattice==0.2.16 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.2.16/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.2.16/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser; else printf '%s\n' 'Install uv / 安装 uv: curl -LsSf https://astral.sh/uv/install.sh | sh (https://docs.astral.sh/uv/getting-started/installation/)' >&2; false; fi
```

## From a downloaded release folder

If you downloaded `alphalattice-0.2.16-py3-none-any.whl`,
`alphalattice-runtime-requirements.txt` and `alphalattice-runtime-overrides.txt` into one
folder, open a terminal inside that folder and run the command for your shell. It names the
three files by their relative paths, so it works when the folder's path holds a space
(uv splits an `--overrides` path at its spaces). It starts the same Host as the commands
above, with the workspace and data in subfolders of this folder. For Codex, also save the
release's [`.codex/config.toml`](https://raw.githubusercontent.com/xinglin-li/alphalattice/v0.2.16/.codex/config.toml)
as `.codex/config.toml` in this folder, then open a new session there: Codex starts
AlphaLattice's server only when a session starts.

## 从已下载的发布文件夹启动

如果你已把 `alphalattice-0.2.16-py3-none-any.whl`、`alphalattice-runtime-requirements.txt`
和 `alphalattice-runtime-overrides.txt` 下载到同一个文件夹，请在该文件夹中打开终端，执行适合当前终端的命令。
命令以相对路径指定这三个文件，因此文件夹路径含空格时也能运行（uv 会在空格处拆开 `--overrides` 的路径）。
它启动的 Host 与上面的命令相同，工作区和数据位于该文件夹的子目录中。使用 Codex 时，请再把该版本的
[`.codex/config.toml`](https://raw.githubusercontent.com/xinglin-li/alphalattice/v0.2.16/.codex/config.toml)
保存为该文件夹中的 `.codex/config.toml`，然后在这个文件夹里新开一个会话：Codex 只在会话开始时启动 AlphaLattice 的服务。

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from ./alphalattice-0.2.16-py3-none-any.whl --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from ./alphalattice-0.2.16-py3-none-any.whl --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser; else printf '%s\n' 'Install uv / 安装 uv: curl -LsSf https://astral.sh/uv/install.sh | sh (https://docs.astral.sh/uv/getting-started/installation/)' >&2; false; fi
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

### 首次使用检查

请在启动目录运行下方适合当前终端的完整检查命令。该命令检查 Claude Code 的就绪情况（`--host claude-code`）；使用 Codex 时，请改为 `--host codex`。
研究前请根据 `host_readiness` 的报告处理缺失项，后续遇到缺少依赖时也可运行同一条检查命令。
wheel 已附带构建好的工作台，doctor 会报告这些资源是否就绪。
在 POSIX 上，CPU 条目也会显示实际生效的打开文件数限制。Session 绑定后，该值来自工作区 Host。

首次使用插件时，在为会话绑定配置项目之前，doctor 会报告
`native_bridge.project_declaration_missing`，同时提供环境就绪报告。执行工作区命令时，
请沿用启动命令中的显式 `--workspace` 参数。
在 Codex 会话中，doctor 改为报告 `BIND_ON_FIRST_RESEARCH_REQUEST`：已启动的 Host 会在首个研究请求时
绑定该会话，无需配置或绑定步骤。

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from alphalattice==0.2.16 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.2.16/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.2.16/alphalattice-runtime-overrides.txt python -m alphalattice.interface.local_application.native_setup --project . doctor --host claude-code } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from alphalattice==0.2.16 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.2.16/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.2.16/alphalattice-runtime-overrides.txt python -m alphalattice.interface.local_application.native_setup --project . doctor --host claude-code; else printf '%s\n' 'Install uv / 安装 uv: curl -LsSf https://astral.sh/uv/install.sh | sh (https://docs.astral.sh/uv/getting-started/installation/)' >&2; false; fi
```

## Claude Code

Run this command in Claude Code 2.1.275 or later to add the AlphaLattice marketplace
and install the plugin. Then use `/alphalattice:start` in your chosen workspace. You can also give
your agent the [repository link and a research intent](getting-started.md).

在 Claude Code 2.1.275 或更新版本中执行以下命令来添加 AlphaLattice 市场并安装插件。然后在你选定的
工作区中运行 `/alphalattice:start`。也可以把[仓库链接和研究意图](getting-started.md)
直接交给智能体。

```text
/plugin install alphalattice --marketplace xinglin-li/alphalattice
```

The plugin starts AlphaLattice's server through uv, with nothing else to install first
([how it starts](cli.md#mcp-over-stdio)). When a release runner
loads a plugin copy for an isolated wheel, that copy's manifest starts MCP through the
same resolver, wheel and dependency arguments as the recorded AlphaLattice launch.

插件通过 uv 启动 AlphaLattice 的服务，不需要先安装别的东西（[启动方式](cli.md#mcp-over-stdio)）。发布运行器使用隔离 wheel 加载
插件副本时，副本的清单会用 AlphaLattice 启动记录中的同一解析器、wheel 和依赖参数
启动 MCP 服务器。

## Codex

Run these two commands in a terminal, or give them to Codex and ask it to run them. Then
open a new session in the folder you want to work in and send your request. Plugins work in
the Codex terminal and in the ChatGPT desktop app, not in the IDE extension.

在终端里运行下面两条命令，也可以把它们发给 Codex，让它替你运行。然后在你要使用的文件夹里打开一个
新会话，发出你的要求。插件可用于 Codex 终端和 ChatGPT 桌面应用，IDE 扩展不支持。

```text
codex plugin marketplace add xinglin-li/alphalattice
codex plugin add alphalattice@alphalattice-tools
```

You do not have to trust the folder for the plugin's server to start. In a folder where you
want no plugin, use the [downloaded release folder](#from-a-downloaded-release-folder)
and its Codex settings instead.

插件的服务启动时，不要求你先信任这个文件夹。如果不想安装插件，请改用上面的已下载发布文件夹和其中的
Codex 配置。

## Remove AlphaLattice / 卸载 AlphaLattice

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

你的研究会一直留在电脑上，直到你自己删除。

1. 停止每个工作区的 Host：沿用启动命令，把 `serve --no-browser` 换成 `host stop`。
2. 复制要保留的内容。工作区文件夹和它的数据文件夹要一起保留；项目里的 `.alphalattice/user`
   是你写给智能体的笔记和设置。
3. 删除程序。本页的命令把 AlphaLattice 和它依赖的软件包放在 uv 的缓存里：`uv cache clean alphalattice` 清除 AlphaLattice，
   `uv cache prune` 清除不再使用的软件包。如果你执行过 `uv tool install`，请运行 `uv tool uninstall alphalattice`。在 Claude Code 中，打开 `/plugin` 卸载 AlphaLattice。
4. 删除启动时所在的文件夹（包括其中的工作区和数据子目录），再删除下表中的文件夹。**第一个文件夹保存着所有工作区的备份，**请最后删除。

| Windows | macOS and Linux / macOS 和 Linux | What it holds / 内容 |
| --- | --- | --- |
| `%LOCALAPPDATA%\AlphaLattice` | `~/.local/share/alphalattice` | backups, the model that reads filings, and the data of a workspace started without its own data folder / 备份、阅读披露文件所用的模型，以及启动时未指定数据文件夹的工作区的数据 |
| `%LOCALAPPDATA%\AlphaLatticeCache` | `~/.cache/alphalattice` | caches that are rebuilt when missing / 可自动重建的缓存 |
| `%USERPROFILE%\.alphalattice` | `~/.alphalattice` | where an earlier version put that model; it may be absent / 早期版本记录模型位置的文件，可能不存在 |

A folder you named yourself, with `ALPHALATTICE_DATA_ROOT`, `ALPHALATTICE_BACKUP_ROOT`,
`ALPHALATTICE_MODEL_STORE` or `ALPHALATTICE_CACHE_ROOT`, is where you put it.

如果你用 `ALPHALATTICE_DATA_ROOT`、`ALPHALATTICE_BACKUP_ROOT`、`ALPHALATTICE_MODEL_STORE` 或
`ALPHALATTICE_CACHE_ROOT` 指定过文件夹，内容就在你指定的位置。
