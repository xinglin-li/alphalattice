# 安装并启动

在你使用的智能体应用中打开一个新的空文件夹，按对应的步骤安装，然后提出第一个问题。先装好 [uv](https://docs.astral.sh/uv/getting-started/installation/)，Python 和其他依赖由它自动下载。Linux 还需要[两个系统包](getting-started.md#prerequisites-by-system)。

<a id="agents"></a>

| 你使用的应用 | 看这一节 |
| --- | --- |
| Claude Code | [Claude Code](#claude-code) |
| Codex 或 ChatGPT 桌面应用 | [Codex](#codex) |
| 其他智能体应用 | [智能体应用](agent-apps.md) |
| 不用智能体，直接在终端启动 | [启动 AlphaLattice 0.3.3](#start-alphalattice-033) |
| 已有工作区 | [升级工作区](upgrading.md) |

## Claude Code {#claude-code}

需要 2.1.275 或更新的版本。依次发送三条消息：

```text
/plugin install alphalattice --marketplace xinglin-li/alphalattice
```

```text
/alphalattice:start
```

```text
Rocket Lab 今年表现怎么样？
```

第二条消息之后，如果智能体给出一条终端命令，先在你自己的终端里、在这个文件夹中运行它，再提问。

## Codex {#codex}

在终端里运行这两条命令，也可以发给 Codex，请它代为运行：

```text
codex plugin marketplace add xinglin-li/alphalattice
codex plugin add alphalattice@alphalattice-tools
```

然后在同一文件夹中**新开会话**，再提问。Codex 只在会话开始时启动 AlphaLattice 的服务。插件可用于 Codex 终端和 ChatGPT 桌面应用，不支持 IDE 扩展。是否信任这个文件夹，都不影响插件启动服务。

不想安装插件时，可以使用[下载的发布文件夹](#from-a-downloaded-release-folder)和其中的 Codex 配置。

## 第一次启动时会发生什么 {#what-happens-the-first-time}

1. 插件通过 uv 下载 AlphaLattice 和 Python。下载完成之前，回答会写明已下载多少 MB，稍等片刻再发送一次即可。
2. 智能体建好工作区，并询问一次能否联网。
3. 它回答你的问题，并给出工作台的链接。工作台是浏览器中的一个页面，显示研究、持仓和任务。

之后的会话从本机已有的副本启动。接下来见[开始使用](getting-started.md)。

## 启动 AlphaLattice 0.3.3 {#start-alphalattice-033}

<a id="start"></a>

不使用插件时，一条命令就能从 [PyPI 安装 0.3.3](https://pypi.org/project/alphalattice/0.3.3/) 并启动，依赖版本以[这一版的发布文件](https://github.com/xinglin-li/alphalattice/releases/tag/v0.3.3)锁定的为准。在选好的文件夹中打开终端，运行对应的命令，然后打开它打印的工作台链接。

### Windows PowerShell {#windows-powershell}

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from alphalattice==0.3.3 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.3.3/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.3.3/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

### macOS 和 Linux {#macos-and-linux}

Mac 需要 Apple 芯片和 macOS 14 或更新版本。

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from alphalattice==0.3.3 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.3.3/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.3.3/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser; else printf '%s\n' 'Install uv / 安装 uv: curl -LsSf https://astral.sh/uv/install.sh | sh (https://docs.astral.sh/uv/getting-started/installation/)' >&2; false; fi
```

### 命令创建了什么，怎样停止 {#what-it-makes-and-how-to-stop-it}

- 命令会创建两个并列的文件夹：`alphalattice-workspace` 保存你的研究，`alphalattice-data` 保存数据。电脑上已有的其他 AlphaLattice 不受影响。
- 服务（Host）在这个终端中运行，按 Ctrl+C 停止。
- 之后运行工作区命令时，如果服务没有运行，会自动在后台启动，查看帮助除外。后台服务在终端关闭后继续运行，没有待处理的工作时，空闲 15 分钟后自动停止。
- 要停止后台服务，把启动命令中的 `serve --no-browser` 换成 `host stop` 再运行一次。等[工作区释放](cli.md#background-host-residency)后，再启动新的服务。

### 运行其他命令 {#run-other-commands}

<a id="open"></a>

保留启动命令中直到 `--workspace ./alphalattice-workspace` 的部分，后面换成新的命令。例如换成 `workbench link`，会得到一个新的工作台链接。也可以直接对智能体说「打开工作台」。

用 0.2.10 或更新版本创建的工作区会记住自己的数据文件夹。更早的工作区，需要沿用当初启动时的数据根目录设置。如果那个文件夹已经不在，请重新创建，或用 `--data-root` 指定另一个文件夹的绝对路径。

## 从下载的发布文件夹启动 {#from-a-downloaded-release-folder}

把 `alphalattice-0.3.3-py3-none-any.whl`、`alphalattice-runtime-requirements.txt` 和 `alphalattice-runtime-overrides.txt` 下载到同一个文件夹，在那里打开终端，运行对应的命令。启动的服务与上文相同，工作区和数据放在这个文件夹的子文件夹中。命令用相对路径指定文件，所以文件夹的路径可以含有空格（uv 会在空格处截断 `--overrides` 的路径）。

使用 Codex 时，还要把这一版的 [`.codex/config.toml`](https://raw.githubusercontent.com/xinglin-li/alphalattice/v0.3.3/.codex/config.toml) 保存为这个文件夹中的 `.codex/config.toml`，然后在这里新开会话。

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from ./alphalattice-0.3.3-py3-none-any.whl --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from ./alphalattice-0.3.3-py3-none-any.whl --with-requirements ./alphalattice-runtime-requirements.txt --overrides ./alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser; else printf '%s\n' 'Install uv / 安装 uv: curl -LsSf https://astral.sh/uv/install.sh | sh (https://docs.astral.sh/uv/getting-started/installation/)' >&2; false; fi
```

## 检查电脑是否就绪 {#first-use-doctor}

检查命令会确认这台电脑是否满足要求，并列出缺少的项目。在启动文件夹中运行对应的命令。它默认按 Claude Code 检查，使用 Codex 时，把命令末尾的 `claude-code` 换成 `codex`。

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from alphalattice==0.3.3 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.3.3/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.3.3/alphalattice-runtime-overrides.txt python -m alphalattice.interface.local_application.native_setup --project . doctor --host claude-code } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

```bash
if command -v uvx >/dev/null 2>&1; then ALPHALATTICE_DATA_ROOT="$PWD/alphalattice-data" uvx --isolated --python 3.14 --from alphalattice==0.3.3 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.3.3/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.3.3/alphalattice-runtime-overrides.txt python -m alphalattice.interface.local_application.native_setup --project . doctor --host claude-code; else printf '%s\n' 'Install uv / 安装 uv: curl -LsSf https://astral.sh/uv/install.sh | sh (https://docs.astral.sh/uv/getting-started/installation/)' >&2; false; fi
```

- `host_readiness` 列出每一项要求。开始研究之前，先修复它指出的项目。以后缺少依赖时，可以再检查一次。
- 新的插件文件夹在配置项目之前会显示 `native_bridge.project_declaration_missing`，报告的其他部分仍然有效。
- 在 Codex 会话中会显示 `BIND_ON_FIRST_RESEARCH_REQUEST`，表示运行中的服务会在你第一次提出研究要求时绑定会话，不需要配置。
- 在 macOS 和 Linux 上，CPU 一项还会显示能同时打开的文件数。工作台已随 wheel 构建好，检查会确认它的文件是否齐全。

## 安装不成功时 {#when-it-does-not-install}

<a id="repair"></a>

| 情况 | 怎样处理 |
| --- | --- |
| 找不到 `uvx` | 安装 uv，重新打开终端 |
| Codex 没有 `serve_workspace` 工具 | 服务还没有启动。在同一文件夹中新开会话 |
| 新开会话后仍然没有 | 检查网络。使用项目配置而不是插件时，还要信任这个文件夹 |
| `data_layer.host_running` | 另一个工作区正在使用同一个数据文件夹。先停止它，或给新工作区另建数据文件夹 |
| Windows 提示扩展的路径过长 | 在 PowerShell 中运行 `$env:UV_TOOL_DIR = "$env:LOCALAPPDATA\uvt"`，再重新安装 |

## 插件怎样启动服务 {#how-the-plugin-starts-its-server}

插件通过 uv 启动 AlphaLattice 的服务，见[启动方式](cli.md#mcp-over-stdio)。用发布版自己的 wheel 做测试时，插件副本使用与启动记录相同的解析器、wheel 和依赖参数。

## 卸载 AlphaLattice {#remove-alphalattice}

<a id="remove"></a>

研究会一直留在电脑上，直到你自己删除。

1. 停止每个工作区的服务：把启动命令中的 `serve --no-browser` 换成 `host stop` 再运行。
2. 复制要保留的内容。工作区文件夹和它的数据文件夹要一起保留；项目中的 `.alphalattice/user` 是你写给智能体的笔记和设置。
3. 删除程序。本页的命令把程序放在 uv 的软件包缓存中：`uv cache clean alphalattice` 清除 AlphaLattice，`uv cache prune` 清除不再使用的软件包。运行过 `uv tool install` 的，再运行 `uv tool uninstall alphalattice`。在 Claude Code 中，打开 `/plugin` 卸载。
4. 删除启动时所在的文件夹，包括其中的工作区和数据，再删除下表中的文件夹。**第一个文件夹保存着所有工作区的备份，**请最后删除。

| Windows | macOS 和 Linux | 内容 |
| --- | --- | --- |
| `%LOCALAPPDATA%\AlphaLattice` | `~/.local/share/alphalattice` | 备份、阅读公告的模型，以及启动时没有指定数据文件夹的工作区的数据 |
| `%LOCALAPPDATA%\AlphaLatticeCache` | `~/.cache/alphalattice` | 缺失时会自动重建的缓存 |
| `%USERPROFILE%\.alphalattice` | `~/.alphalattice` | 早期版本记录该模型位置的文件，可能不存在 |

用 `ALPHALATTICE_DATA_ROOT`、`ALPHALATTICE_BACKUP_ROOT`、`ALPHALATTICE_MODEL_STORE` 或 `ALPHALATTICE_CACHE_ROOT` 指定过文件夹的，内容在你指定的位置。
