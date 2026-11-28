# Install and start / 安装并启动

## Start AlphaLattice 0.2.9

After the [0.2.9 release](https://github.com/xinglin-li/alphalattice/releases/tag/v0.2.9)
is available, open a terminal in the folder where you want your workspace. Run the
command for your shell. It starts the local Host with the versioned release wheel
and its locked runtime packages. It uses the `alphalattice-workspace` and
`alphalattice-data` subfolders, so an older Host can keep serving on its own
machine data root. Open the Workbench
link printed by the Host. This Host runs in the terminal; Ctrl+C stops it. Once it
has stopped, a supported workspace command starts a resident Host in the background
(help does not, and rerunning this `serve` command runs its Host in the terminal
again). The background Host outlives the terminal. After two idle minutes it
releases its workspace database connections and writer lease, then reopens them
for the next request. After thirty idle minutes or under memory pressure it also
unloads cached models and retires extra workers. A request from another build
replaces the older Host after it drains. Use `alphalattice host stop` to shut the
Host down in order, or start it with `serve --detach --no-resident` to have it stop
after fifteen idle minutes.

For follow-up commands keep the data-root setting and the launcher prefix through
`--workspace ./alphalattice-workspace` in this folder. See [Getting started](getting-started.md) for
system prerequisites and [Upgrading](upgrading.md) for existing workspaces.

## 启动 AlphaLattice 0.2.9

[0.2.9 发布](https://github.com/xinglin-li/alphalattice/releases/tag/v0.2.9)后，
在你选定的工作区目录中打开终端，执行适合当前终端的命令。它使用固定版本的发布 wheel
及其锁定的运行依赖来启动本地 Host，并使用 `alphalattice-workspace` 和
`alphalattice-data` 子目录。旧版 Host 可继续使用自己的机器数据根目录。打开 Host
打印的 Workbench 链接。这个 Host 在终端中运行，按 Ctrl+C 停止它。它停止后，受支持的工作区命令会在后台启动一个常驻 Host
（帮助命令不会；再次运行本页的 `serve` 命令仍会在终端中运行 Host）。后台 Host 在关闭终端后仍在运行。空闲两分钟后会释放工作区的数据库连接和写入租约，收到下一个请求时重新获取。空闲三十分钟或内存紧张时，还会卸载缓存的模型并回收多余的工作进程。不同构建发来的请求会等旧 Host 收尾后启动当前构建。用 `serve --detach --no-resident` 启动时，Host 会在空闲十五分钟后停止。
`alphalattice host stop` 会在正在运行的任务和请求完成后有序关闭它。

在同一目录中执行后续命令时，请沿用数据根设置及截至
`--workspace ./alphalattice-workspace` 的命令前缀。系统依赖见[入门](getting-started.md)，
已有工作区的处理方式见[升级](upgrading.md)。

### Windows PowerShell

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.12 --from https://github.com/xinglin-li/alphalattice/releases/download/v0.2.9/alphalattice-0.2.9-py3-none-any.whl --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.2.9/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.2.9/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

### macOS and Linux / macOS 和 Linux

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.12 --from https://github.com/xinglin-li/alphalattice/releases/download/v0.2.9/alphalattice-0.2.9-py3-none-any.whl --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.2.9/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.2.9/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser; else printf '%s\n' 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' >&2; false; fi
```

## First-use doctor

Run the [pinned wheel doctor](../../AGENTS.md#open-the-workspace) from the
launch folder. Use its `host_readiness` report to decide any repairs before
research. Run the same doctor again when a required dependency is missing.

In a fresh plugin folder the doctor reports `native_bridge.project_declaration_missing`
until you configure a project for Session binding. It still reports readiness.
For workspace commands, keep the explicit `--workspace` from the launch guide.

### 首次使用检查

请在启动目录运行[固定版本的 doctor 命令](../../AGENTS.md#open-the-workspace)。
研究前请根据 `host_readiness` 的报告处理缺失项，后续遇到缺少依赖时也可运行同一条检查命令。

首次使用插件时，在为会话绑定配置项目之前，doctor 会报告
`native_bridge.project_declaration_missing`，同时提供环境就绪报告。执行工作区命令时，
请沿用启动命令中的显式 `--workspace` 参数。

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
