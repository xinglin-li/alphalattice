# 使用命令行

可在终端查看工作区、查找命令或打开工作台。首次配置请参阅[快速开始](getting-started.md)。

## 如何确认当前工作区？ {#workspace}

在项目目录中运行以下命令，即可查看当前工作区及可执行的操作。

```console
alphalattice workspace show
```

如需在多个项目间切换，可通过[命令参考](commands.md)中的工作区选项指定目标。

## 如何用一句话查找命令？ {#ask-the-product-in-a-sentence}

输入要查询的问题，即可获得相关命令和指南。文档搜索支持中英文，无需联网或预先创建工作区。

```console
alphalattice search docs "这组持仓可能亏损多少"
```

如已知命令名称，可直接搜索该名称，查看参数和示例。完整命令见[命令参考](commands.md)。如需检索上市公司的披露内容，请参阅[查询公司公告](https://alphalattice.dev/docs/zh/ask/filings/)。

## 如何打开工作台？ {#open-the-workbench}

在工作区运行以下命令，并在浏览器中打开返回的链接。如需新链接，可再次运行该命令。

```console
alphalattice workbench link
```

智能体的配置方式见[接入智能体应用](agent-apps.md)。

## 如何保存或重新打开答复？ {#saved-answers-and-live-continuations}

[保存答复](https://alphalattice.dev/docs/zh/reference/answers/#save)说明如何将答复写入文件并重新查看指定章节。如需接续此前的研究，请参阅[在其他应用中继续研究](https://alphalattice.dev/docs/zh/record/go-on/)。

## 命令中止后如何处理？ {#answers-and-refusals}

先查看答复中的原因及后续操作。数据缺失、权限确认及任务恢复见[中止时如何处理](https://alphalattice.dev/docs/zh/help/when-it-stops/)。退出码见[答复与拒绝](https://alphalattice.dev/docs/zh/reference/answers/#exit-codes)。

## 其他命令在哪里查看？ {#other-commands}

<a id="inspect-and-reclaim-storage"></a>
[检查或清理存储](commands.md#storage-reclaim)时，可先审阅清理范围再确认。

<a id="installed-capabilities"></a>
可[查看已安装的功能](commands.md#plugin-list)或[运行指定功能](commands.md#plugin-run)。

<a id="the-daily-committee"></a>
每日复核委员会的设置见[确认命令](commands.md#committee-ask-daily)。
