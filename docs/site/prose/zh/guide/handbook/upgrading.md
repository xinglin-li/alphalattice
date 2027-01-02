# 升级

本页说明如何将已有工作区升级到 0.3.4.1。首次安装见[安装与启动](install.md)。

## 升级到 0.3.4.1 {#upgrade-to-0341}

0.3.4.1 可打开 0.2.13 及更高版本的数据与工作区。我们升级过 0.2.15、0.3.1 和 0.3.3.1 的真实工作区，核对过的历史数值均未改变；更早版本见[更早版本的升级（英文）](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md)。已有工作区沿用原有方法，每日更新照常进行。

1. **备份并记录路径。** 备份项目中的 `.alphalattice/user/` 文件夹，并记录工作区与数据文件夹的完整路径，详见[升级前的准备](#before-you-upgrade)。也可由智能体代为完成：

    ```text
    我要升级 AlphaLattice。先备份工作区，再告诉我工作区和数据文件夹的完整路径。
    ```

2. **停止旧版本。** 在运行 `alphalattice serve` 的终端中按 Ctrl+C，或运行 `alphalattice --workspace "<workspace>" host stop`，并等待其完全停止。
3. **安装 0.3.4.1。** 使用[安装页](install.md#in-a-terminal)中对应系统的命令。旧版程序会被替换，工作区与数据不受影响。
4. **重新启动。** 在工作区所在的文件夹中运行：

    ```text
    alphalattice --workspace "<workspace>" serve
    ```

    0.2.10 及更高版本创建的工作区会记录其数据文件夹；更早的工作区需通过 `--data-root <data-folder>` 指定原数据文件夹。

5. **同意数据升级。** 从 0.3.4 以前的版本升级时，名单、行情与记录会移入数据文件夹，仅此一次，并事先征得你的同意。在应用中，智能体会在对话里告知你，并等待你的答复；工作台的数据升级页显示同样的内容，即升级内容、事先所做的备份，以及所需时间与磁盘空间。在你同意或点击**开始数据升级**之前，不会改动任何数据，也可以以后再升级。升级后，旧版本不能打开这些数据；升级前的备份会标记为长期保留在本机；如果标记失败，升级的回答和数据升级页会说明。升级完成之前，工作区不处理其他工作。

6. **更新项目里的说明。** 如果智能体项目是用 `configure` 接入的，其中的指南、专家说明，以及 Codex 用来启动 AlphaLattice 的那一行，在更新之前都停留在写入它们的版本。请对智能体说：

    ```text
    更新这个项目里的 AlphaLattice 说明。
    ```

    没有改动过的文件会全部更新。改动过的文件保持原样：回答会列出它们，并把当前版本放在 `.alphalattice/shipped/` 中，供取用。完成后，在同一文件夹中新建会话。

从 0.3.4 起，如果项目里仍是旧版本的说明，会话的第一个回答会指出这一点，并给出更新所用的命令。如果启动 AlphaLattice 的那一行由你改动过、写的仍是旧版本，设置不会替换它，回答会写明是哪个文件、应改成什么。工作台的「插件」页也会在对应的应用旁注明。

通过插件使用 Claude Code 或 Codex 时，插件自带程序副本，需单独更新：Claude Code 在 `/plugin` 中更新 AlphaLattice；Codex 重新运行 `codex plugin add alphalattice@alphalattice-tools`。更新后在同一文件夹中新建会话。

## 升级前的准备 {#before-you-upgrade}

1. 将项目中的 `.alphalattice/user/` 文件夹备份到安装目录之外。其中保存智能体的经验、更正与笔记，新版本不会覆盖该文件夹。
2. 记录工作区与数据文件夹的完整路径。相对路径在更换启动位置后可能指向其他文件夹。
3. 停止 AlphaLattice。程序会为进行中的任务预留 30 秒，并保留已完成的部分。待终端退出，或停止命令确认已释放工作区后，再安装新版本。

## 恢复每日更新 {#continue-your-daily-update}

使用已记录的工作区路径启动 AlphaLattice：

```text
alphalattice --workspace "<workspace>" serve --no-browser --detach
```

如启动时提示需要由本人操作的终端，请在该终端中运行所给出的命令，并告知智能体继续。随后打开所显示的工作台链接，在原项目中照常提出每日更新的请求：

```text
给我下一个交易日的持仓，要复核过的。
```

升级后的首次每日更新可能需要重新计算部分中间数据，仅此一次。原有的目标、报告与研究记录均保留在工作区中。

## 命令被拒绝时 {#if-a-command-refuses}

请先阅读拒绝原因，并按所给出的步骤处理。如问题仍然存在，可生成一份问题报告：

```text
alphalattice --workspace "<workspace>" problem report --output "<workspace>/output/report.json"
```

该命令仅写入本机文件。分享前请完整检查报告内容，然后[在 GitHub 提交 issue](https://github.com/xinglin-li/alphalattice/issues)，写明所用命令、预期结果与拒绝信息，并附上报告。智能体在发送任何内容之前均会征得同意。报告包含的内容见[问题报告说明（英文）](https://github.com/xinglin-li/alphalattice/blob/main/.agents/skills/alphalattice-research/references/operating.md#report-a-problem)。
