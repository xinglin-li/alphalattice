# 升级

本页说明如何将已有工作区升级到 0.3.3.1。首次安装见[安装与启动](install.md)。

## 升级到 0.3.3.1 {#upgrade-to-0331}

0.3.3.1 可直接打开 0.2.13 及更高版本的数据与工作区，无需迁移数据；更早版本见[更早版本的升级（英文）](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md)。已有工作区沿用原有方法，每日更新照常进行。

1. **备份并记录路径。** 备份项目中的 `.alphalattice/user/` 文件夹，并记录工作区与数据文件夹的完整路径，详见[升级前的准备](#before-you-upgrade)。也可由智能体代为完成：

    ```text
    我要升级 AlphaLattice。先备份工作区，再告诉我工作区和数据文件夹的完整路径。
    ```

2. **停止旧版本。** 在运行 `alphalattice serve` 的终端中按 Ctrl+C，或运行 `alphalattice --workspace "<workspace>" host stop`，并等待其完全停止。
3. **安装 0.3.3.1。** 使用[安装页](install.md#in-a-terminal)中对应系统的命令。旧版程序会被替换，工作区与数据不受影响。
4. **重新启动。** 在工作区所在的文件夹中运行：

    ```text
    alphalattice --workspace "<workspace>" serve
    ```

    0.2.10 及更高版本创建的工作区会记录其数据文件夹；更早的工作区需通过 `--data-root <data-folder>` 指定原数据文件夹。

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

## 退回旧版本 {#return-to-an-earlier-release}

首个工作区升级到 0.3.4 时，其名单、行情与记录会移入数据文件夹。此后，旧版本将拒绝打开该数据文件夹。以下两点保证可以退回：

- 升级在移动任何内容之前，先备份整个数据文件夹。你所确认的计划会写明该备份的位置，后续备份不会将其替换。
- 升级不删除工作区中的任何内容。原有的表格与文件仍在旧版本存放的位置；0.3.4 不再读取，由 0.3.4 制作的备份也不包含它们。升级记录会写明其行数与字节数；在我们测量过的最大工作区（共约 5 GB）中，约占 0.5 GB。

如需退回，可交由智能体完成；也可在仍安装 0.3.4 时自行运行：

```text
alphalattice --workspace "<workspace>" backup restore --data-root-backup
```

此时不会改动任何内容。该命令会指明所用的备份、备份内容截至的时间，并给出一个需要你回答的问题。你同意后，附上 `--confirm`、`--person-said` 与 `--asked` 再次运行。命令会在 AlphaLattice 运行时验证并准备备份，再停止 AlphaLattice，将当前数据文件夹移到旁边的新名称下，并把备份放回原位。如果停止后恢复失败，命令会说明重启结果，或给出重启命令。恢复期间请保留 0.3.4，不要启动其他 AlphaLattice 进程。命令确认数据文件夹已恢复后，再安装旧版本，照常启动工作区。

在 Windows 上，如果有程序打开了数据文件夹中的文件，恢复可能会中止，数据保持原样。拒绝信息会列出正在使用其中文件的程序；请关闭它们，再运行同一条命令。

如果恢复中断（例如断电或窗口被关闭），请再次运行该命令，不带 `--confirm`。命令会沿用你先前的同意继续恢复。其间，你的数据文件夹仍然完整，或在原处，或在旁边。数据文件夹移到旁边时，0.3.4 会拒绝启动该工作区。0.3.3.1 等旧版本可能会在原处创建一个空的数据文件夹。如果发生这种情况，请停止旧版本，再用 0.3.4 运行恢复命令。恢复命令会把空文件夹移到旁边，并将你的数据放回原位。

同意之前，请了解：

- 使用该数据文件夹的所有工作区会一并退回。
- 升级之后的记录只保留在移开的文件夹中。该文件夹不会被删除，不再需要时可自行清理。
- 升级之后运行的任务仍列在工作区的任务列表中，但旧版本未必能打开其结果。
- 请使用数据文件夹的备份，而不是工作区备份。升级过程中制作的工作区备份仅供 0.3.4 及更高版本使用。

以后再次升级时，会重新征求同意，并重新移动全部内容。

## 命令被拒绝时 {#if-a-command-refuses}

请先阅读拒绝原因，并按所给出的步骤处理。如问题仍然存在，可生成一份问题报告：

```text
alphalattice --workspace "<workspace>" problem report --output "<workspace>/output/report.json"
```

该命令仅写入本机文件。分享前请完整检查报告内容，然后[在 GitHub 提交 issue](https://github.com/xinglin-li/alphalattice/issues)，写明所用命令、预期结果与拒绝信息，并附上报告。智能体在发送任何内容之前均会征得同意。报告包含的内容见[问题报告说明（英文）](https://github.com/xinglin-li/alphalattice/blob/main/.agents/skills/alphalattice-research/references/operating.md#report-a-problem)。
