# 使用命令行

可在终端查看工作区、查找命令或打开工作台。首次配置请参阅[快速开始](getting-started.md)。

<a id="workspace"></a>

## 如何确认当前工作区？ {#which-workspace-am-i-using}

在项目目录中运行以下命令，即可查看当前工作区及可执行的操作。

```console
alphalattice workspace show
```

如需在多个项目间切换，可通过[命令参考](commands.md)中的工作区选项指定目标。

<a id="ask-the-product-in-a-sentence"></a>

## 如何用一句话查找命令？ {#how-do-i-find-a-command-for-my-question}

输入要查询的问题，即可获得相关命令和指南。文档搜索支持中英文，无需联网或预先创建工作区。

```console
alphalattice search docs "这组持仓可能亏损多少"
```

如已知命令名称，可直接搜索该名称，查看参数和示例。完整命令见[命令参考](commands.md)。如需检索上市公司的披露内容，请参阅[查询公司公告](https://alphalattice.dev/docs/zh/ask/filings/)。

<a id="open-the-workbench"></a>

## 如何打开工作台？ {#how-do-i-open-the-workbench}

在工作区运行以下命令，并在浏览器中打开返回的链接。如需新链接，可再次运行该命令。

```console
alphalattice workbench link
```

智能体的配置方式见[接入智能体应用](agent-apps.md)。

<a id="background-host-residency"></a>

## 如何让它一直运行？ {#how-do-i-keep-it-running}

没有待办工作时，AlphaLattice 空闲 15 分钟后自动停止，需要时再启动。由智能体应用启动时，只要系统允许，关闭应用后仍会继续运行；在 Windows 的 Codex 中，会随会话结束而停止。开启每日更新后，它会自行保持运行。如需一直运行到手动停止：

```console
alphalattice serve --detach --resident
```

运行 `alphalattice host stop` 即可停止。如需以后每次启动都保持运行，请将环境变量 `ALPHALATTICE_HOST_RESIDENT` 设为 `1`。

<a id="saved-answers-and-live-continuations"></a>

## 如何保存或重新打开回答？ {#how-do-i-save-or-reopen-an-answer}

[保存回答](https://alphalattice.dev/docs/zh/reference/answers/#save)说明如何将回答写入文件并重新查看指定章节。如需接续此前的研究，请参阅[在其他应用中继续研究](https://alphalattice.dev/docs/zh/record/go-on/)。

<a id="answers-and-refusals"></a>

## 命令中止后如何处理？ {#what-should-i-do-if-a-command-stops}

先查看回答中的原因及后续操作。数据缺失、权限确认及任务恢复见[中止时如何处理](https://alphalattice.dev/docs/zh/help/when-it-stops/)。退出码见[回答格式、退出码与拒绝](https://alphalattice.dev/docs/zh/reference/answers/#exit-codes)。

<a id="other-commands"></a>

## 其他命令在哪里查看？ {#where-do-i-find-other-terminal-commands}

<a id="inspect-and-reclaim-storage"></a>
[检查或清理存储](commands.md#storage-reclaim)时，可先审阅清理范围再确认。

<a id="installed-capabilities"></a>
可[查看已安装的功能](commands.md#plugin-list)或[运行指定功能](commands.md#plugin-run)。

<a id="the-daily-committee"></a>
每日投委会的设置见[确认命令](commands.md#committee-ask-daily)。
