# 安装并启动

新建一个空文件夹，在你使用的智能体应用中打开，按下面的步骤安装，完成后直接提问。安装前先装好 [uv](https://docs.astral.sh/uv/getting-started/installation/)，Linux 所需的系统包见[开始使用](getting-started.md#prerequisites-by-system)。

## 在智能体应用中安装 {#agents}

### Claude Code

需要 2.1.275 或更新的版本。依次发送：

```text
/plugin install alphalattice --marketplace xinglin-li/alphalattice
```

```text
/alphalattice:start
```

```text
Rocket Lab 今年表现怎么样？
```

第二条消息之后，如果智能体给出一条终端命令，先打开你自己的终端，在这个文件夹里运行它，再发送问题。

### Codex

在终端里运行两条命令，也可以发给 Codex，请它代为运行：

```text
codex plugin marketplace add xinglin-li/alphalattice
codex plugin add alphalattice@alphalattice-tools
```

然后在同一文件夹中**新开会话**，再发送问题。Codex 只在会话开始时启动 AlphaLattice 的服务。插件可用于 Codex 终端和 ChatGPT 桌面应用，IDE 扩展不支持。使用插件时，不要求先信任这个文件夹。

### 首次启动时会看到什么

插件先下载安装 AlphaLattice 和 Python。下载未完成时，回答会写明已下载多少 MB，稍后再发送一次即可。之后的会话从本机缓存启动，不需要联网。

安装完成后，智能体会建好工作区，询问一次能否联网，然后回答问题，并给出工作台的链接。接下来见[开始使用](getting-started.md)。

## 从终端启动 {#start}

不使用插件时，可以从 PyPI 安装并直接启动。启动命令含有版本号和锁定的依赖文件，请从[安装说明](https://alphalattice.dev/docs/guide/handbook/install/)复制当前版本的完整命令，页面中英对照，分为 Windows PowerShell 与 macOS、Linux 两种。

命令在当前文件夹中创建两个子文件夹：`alphalattice-workspace` 是工作区，`alphalattice-data` 是数据。服务在终端中运行，按 Ctrl+C 停止。之后运行其他命令时，服务会自动在后台启动；没有任务且空闲十五分钟后自动停止。

后续命令沿用启动命令的前半部分，直到 `--workspace ./alphalattice-workspace`，再接上要执行的操作。工作区会记住自己的数据文件夹，不必重复指定。

已经下载发布文件时，同一页面给出从本地 wheel 启动的命令。

## 打开工作台 {#open}

工作台在本机浏览器中打开，显示研究、持仓和任务。每个链接只能打开一次，需要新链接时运行：

```powershell
alphalattice --workspace ./alphalattice-workspace workbench link
```

打开回答中 `workbench.launch_url` 给出的地址。也可以直接对智能体说「打开工作台」。

## 安装不成功时 {#repair}

| 情况 | 怎样处理 |
| --- | --- |
| 提示找不到 `uvx` | 安装 uv，重新打开终端 |
| Codex 没有 `serve_workspace` 工具 | 服务尚未启动。在同一文件夹中新开会话 |
| 再次新开会话仍然没有 | 检查网络。使用项目配置而不是插件时，还要信任这个文件夹 |
| `data_layer.host_running` | 另一个工作区正在使用同一数据文件夹。先停止它，或为新工作区另建数据文件夹 |
| Windows 提示扩展路径过长 | 在 PowerShell 中运行 `$env:UV_TOOL_DIR = "$env:LOCALAPPDATA\uvt"`，再重新安装 |

需要逐项检查环境时，[安装说明](https://alphalattice.dev/docs/guide/handbook/install/#first-use-doctor)中有检查命令，报告中的 `host_readiness` 列出缺少的项目。

## 卸载 {#remove}

研究会一直留在电脑上，直到你自己删除。

1. 停止每个工作区的服务：`alphalattice --workspace ./alphalattice-workspace host stop`。
2. 复制要保留的内容。工作区和数据两个文件夹要一起保留；项目里的 `.alphalattice/user` 是你写给智能体的笔记和设置。
3. 删除程序：运行 `uv cache clean alphalattice`。执行过 `uv tool install` 的，再运行 `uv tool uninstall alphalattice`。在 Claude Code 中，打开 `/plugin` 卸载。
4. 删除启动时所在的文件夹，再删除下表中的文件夹。第一个文件夹保存着所有工作区的备份，请最后删除。

| Windows | macOS 和 Linux | 内容 |
| --- | --- | --- |
| `%LOCALAPPDATA%\AlphaLattice` | `~/.local/share/alphalattice` | 备份、阅读公告的模型，以及未指定数据文件夹的工作区的数据 |
| `%LOCALAPPDATA%\AlphaLatticeCache` | `~/.cache/alphalattice` | 可以重新生成的缓存 |
| `%USERPROFILE%\.alphalattice` | `~/.alphalattice` | 早期版本记录模型位置的文件，可能不存在 |

用环境变量指定过文件夹的，内容在你指定的位置。
