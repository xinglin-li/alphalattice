# Install and start / 安装并启动

## Start AlphaLattice 0.2.15.1

After the [0.2.15.1 release](https://github.com/xinglin-li/alphalattice/releases/tag/v0.2.15.1)
is available, open a terminal in the folder where you want your workspace. Run the
command for your shell. It starts the local Host with the versioned release wheel
and its locked runtime packages. It uses the `alphalattice-workspace` and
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

## 启动 AlphaLattice 0.2.15.1

[0.2.15.1 发布](https://github.com/xinglin-li/alphalattice/releases/tag/v0.2.15.1)后，
在你选定的工作区目录中打开终端，执行适合当前终端的命令。它使用固定版本的发布 wheel
及其锁定的运行依赖来启动本地 Host，并使用 `alphalattice-workspace` 和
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
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from https://github.com/xinglin-li/alphalattice/releases/download/v0.2.15.1/alphalattice-0.2.15.1-py3-none-any.whl --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.2.15.1/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.2.15.1/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

### macOS and Linux / macOS 和 Linux

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from https://github.com/xinglin-li/alphalattice/releases/download/v0.2.15.1/alphalattice-0.2.15.1-py3-none-any.whl --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.2.15.1/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.2.15.1/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser; else printf '%s\n' 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' >&2; false; fi
```

## From a downloaded release folder

If you downloaded `alphalattice-0.2.15.1-py3-none-any.whl`,
`alphalattice-runtime-requirements.txt` and `alphalattice-runtime-overrides.txt` into one
folder, open a terminal inside that folder and run the command for your shell. It names the
three files by their relative paths, so it works when the folder's path holds a space
(uv splits an `--overrides` path at its spaces). It starts the same Host as the commands
above, with the workspace and data in subfolders of this folder. For Codex, put the asset
set's `.codex/config.toml` at the project root with the wheel: it starts AlphaLattice's server
in the session that installs, from those three files only.

## 从已下载的发布文件夹启动

如果你已把 `alphalattice-0.2.15.1-py3-none-any.whl`、`alphalattice-runtime-requirements.txt`
和 `alphalattice-runtime-overrides.txt` 下载到同一个文件夹，请在该文件夹中打开终端，执行适合当前终端的命令。
命令以相对路径指定这三个文件，因此文件夹路径含空格时也能运行（uv 会在空格处拆开 `--overrides` 的路径）。
它启动的 Host 与上面的命令相同，工作区和数据位于该文件夹的子目录中。使用 Codex 时，请把发布文件中的
`.codex/config.toml` 与 wheel 一起放在项目根目录：它只用这三个文件，在安装的同一会话中启动 AlphaLattice 的服务。

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from ./alphalattice-0.2.15.1-py3-none-any.whl --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from ./alphalattice-0.2.15.1-py3-none-any.whl --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser; else printf '%s\n' 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' >&2; false; fi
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
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from https://github.com/xinglin-li/alphalattice/releases/download/v0.2.15.1/alphalattice-0.2.15.1-py3-none-any.whl --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.2.15.1/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.2.15.1/alphalattice-runtime-overrides.txt python -m alphalattice.interface.local_application.native_setup --project . doctor --host claude-code } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from https://github.com/xinglin-li/alphalattice/releases/download/v0.2.15.1/alphalattice-0.2.15.1-py3-none-any.whl --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.2.15.1/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.2.15.1/alphalattice-runtime-overrides.txt python -m alphalattice.interface.local_application.native_setup --project . doctor --host claude-code; else printf '%s\n' 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' >&2; false; fi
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

The installed plugin runs `alphalattice-mcp` from the session's path. When a release runner
loads a plugin copy for an isolated wheel, that copy's manifest starts MCP through the
same resolver, wheel and dependency arguments as the recorded AlphaLattice launch.

已安装的插件会运行会话路径中的 `alphalattice-mcp`。发布运行器使用隔离 wheel 加载
插件副本时，副本的清单会用 AlphaLattice 启动记录中的同一解析器、wheel 和依赖参数
启动 MCP 服务器。
