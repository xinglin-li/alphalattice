# 安装与启动

在所用的智能体应用中打开一个新的空文件夹，按对应步骤安装，然后提出第一个问题。

| 使用方式 | 对应步骤 |
| --- | --- |
| Claude Code | [Claude Code](#claude-code) |
| Codex 或 ChatGPT 桌面应用 | [Codex](#codex) |
| 其他智能体应用 | [智能体应用](agent-apps.md) |
| 不使用智能体，仅使用终端 | [通过终端安装](#in-a-terminal) |
| 已有工作区 | [升级](upgrading.md) |

Claude Code 与 Codex 的插件通过 [uv](https://docs.astral.sh/uv/getting-started/installation/)（免费的安装工具）启动 AlphaLattice。尚未安装时，请先安装 uv，再重新打开应用。使用终端命令安装时，uv 会一并安装。

## Claude Code {#claude-code}

需要 Claude Code 2.1.275 或更高版本。依次发送以下三条消息：

```text
/plugin install alphalattice --marketplace xinglin-li/alphalattice
```

```text
/alphalattice:start
```

```text
Rocket Lab 今年的表现怎么样？
```

如第二条消息返回一条终端命令，请先在此文件夹中打开终端运行该命令，再提问。

<a id="codex"></a>

## 在 Codex 中安装 {#how-do-i-install-it-in-codex}

Codex 有自己的插件，安装步骤与 Claude Code 不同。请在终端运行以下两条命令，也可以让 Codex 代为运行：

```text
codex plugin marketplace add xinglin-li/alphalattice
codex plugin add alphalattice@alphalattice-tools
```

随后在同一文件夹中**新建会话**并提问。插件适用于 Codex 终端和 ChatGPT 桌面应用，不适用于 IDE 扩展。

## 首次启动 {#what-happens-the-first-time}

1. 插件下载 AlphaLattice 与 Python。下载期间提问，回答会显示已下载的数据量，稍后重新发送即可。
2. 智能体读取问题中所点名公司的公开数据并回答。提问不会在文件夹中留下任何内容。
3. 首次创建策略、模型或组合时，才会在该文件夹的 `workspaces` 中建立工作区。其中的研究、持仓和任务可在工作台中查看，工作台是浏览器中的页面。

此后的会话直接使用本机已安装的版本。后续步骤见[开始使用](getting-started.md)。

## 通过终端安装 {#in-a-terminal}

Windows（PowerShell）：

```powershell
irm https://alphalattice.dev/install.ps1 | iex
```

macOS 与 Linux：

```bash
curl -LsSf https://alphalattice.dev/install.sh | sh
```

安装程序会自动安装 [uv](https://docs.astral.sh/uv/)（如尚未安装）、Python 3.14 和 AlphaLattice 0.3.3.1，全程无需确认，也无需管理员权限。首次安装的下载量：Windows 约 270 MB，macOS 约 260 MB，Linux 约 360 MB。安装完成后：

1. 打开新的终端，新建一个空文件夹并进入。
2. 提出第一个问题。`RKLB` 是 Rocket Lab 的代码，可以换成任意代码：

    ```text
    alphalattice analyze look RKLB
    ```

    该命令读取对应的公开行情，不会在文件夹中留下任何内容。回答采用供程序读取的格式，其中 `sentence` 一项用一句话说明走势。

3. 需要在浏览器中查看研究时，启动工作台：

    ```text
    alphalattice serve
    ```

    该命令创建两个文件夹：`alphalattice-workspace` 保存研究，`alphalattice-data` 保存数据。使用工作台期间，请保持此终端打开。

**系统要求**

- Windows：无额外要求。
- macOS：Apple 芯片，macOS 14 或更高版本；不支持 Intel 芯片。
- Linux：需要 `libatomic1` 和 `libgomp1` 两个系统软件包。Ubuntu 与 Debian 可运行 `sudo apt install libatomic1 libgomp1`。

**停止运行：** 在运行 `alphalattice serve` 的终端中按 Ctrl+C。

## 安装问题 {#when-it-does-not-install}

| 现象 | 处理方法 |
| --- | --- |
| 找不到 `uv` | 重新运行安装命令。如仍找不到，请手动安装 uv，并打开新的终端 |
| 会话中没有 AlphaLattice 工具，或 Codex 显示 `alphalattice: failed (0 tools)` | 在终端运行 `uv --version`；如提示找不到命令，请先安装 uv。然后重新打开应用，在同一文件夹中新建会话 |
| 组件缺失或安装中断 | 向智能体发送“检查 AlphaLattice 的安装情况”，由其查明缺失项并给出处理步骤 |
| 该文件夹中已有 AlphaLattice 在运行 | 在对应终端中按 Ctrl+C 停止，再运行 `alphalattice serve` |

## 卸载 {#remove-alphalattice}

研究与数据在手动删除之前始终保留在本机。

1. 在终端中按 Ctrl+C 停止运行。
2. 备份需要保留的内容。工作区文件夹与数据文件夹须一并保存；智能体的笔记与设置位于项目的 `.alphalattice/user`。
3. 运行 `uv tool uninstall alphalattice` 卸载程序。Claude Code 用户在 `/plugin` 中卸载插件。
4. 删除启动时所在的文件夹。
5. 如需彻底清除，再删除以下文件夹。**其中第一项包含所有工作区的备份，请最后删除。**

**备份、用于检索公告的模型、建立工作区之前的提问记录，以及未单独指定数据文件夹的工作区数据**

```text
Windows          %LOCALAPPDATA%\AlphaLattice
macOS 与 Linux   ~/.local/share/alphalattice
```

**缓存，缺失时自动重建**

```text
Windows          %LOCALAPPDATA%\AlphaLatticeCache
macOS 与 Linux   ~/.cache/alphalattice
```

用过早期版本的，还可删除用户主目录中的 `.alphalattice` 文件夹。通过环境变量另行指定的数据或备份文件夹，需自行删除。
