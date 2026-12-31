# 文档索引

## 指南 {#guides}

把一个研究意图和仓库链接交给你的 Claude Code 或 Codex 智能体，它会在你的文件夹中完成 AlphaLattice 的设置。使用 Claude Code 插件时，它在同一会话中继续；否则它会请你在该文件夹中新开一个会话。你可以在本机 Web 中查看任务、结果和复核。[开始使用](getting-started.md)介绍首次使用。[智能体指南](https://github.com/xinglin-li/alphalattice/blob/main/AGENTS.md)说明操作流程，以及哪些决定由你来做。

AlphaLattice 在本机计算股票研究，并记录其证据。研究报告记录的是历史研究；启用的已安装策略可以发布带日期的前向研究持仓。[研究流程](research-flows.md)说明这些结论及其限制。AlphaLattice 不执行任何交易，也不承诺未来收益。

先看[功能总览](../what-it-does.md)：能做什么，做到什么程度。再按你想做的事选择指南：

## 开始 {#start}

- [安装并启动](install.md)：安装方式，以及各版本的启动命令。
- [开始使用](getting-started.md)：首次使用，实测的容量。在新文件夹里可以直接提问。

## 做研究 {#research}

- [和研究智能体协作](agents.md)：专家、目标和团队。
- [研究流程](research-flows.md)：研究、持仓、前向研究和复核。
- [研究与检验方法](https://alphalattice.dev/docs/zh/guide/handbook/methods.md)：每类结果如何检验。
- [时间口径](temporal-statements.md)：日期、成分、行业和价格。核对结果时先查这里。
- [公式因子](formula-factors.md)：公式、配方、试验和复核。

## 每天使用 {#daily-use}

- [CLI](cli.md)：回答、文件、续办和拒绝。
- [隐私和用量](privacy.md)：用量的读取与控制，以及数据去向。

## 管理数据 {#manage-data}

- [数据与维护](data-and-care.md)：更新、问题、备份和存储。
- [升级工作区](upgrading.md)：升级到新版本，沿用原来的工作区和数据。
- [外部数据](third-party-and-data.md)：模型、数据来源和条款。

## 扩展 {#extend}

- [扩展](extending.md)：扩展方式的选择和试验。
- [修改去向](where-a-change-goes.md)：每类修改的位置、示例和检查。
- [插件](plugins.md)：编写并检验工作区插件。
- [智能体应用](agent-apps.md)：用一个文件接入你的智能体应用。

## 了解设计 {#design}

- [架构](architecture.md)：各负责方及其边界。
- [遥测约定](../../reference/telemetry.md)：span、事件和属性的名称。
- [发布记录](release-notes.md)：功能和平台情况。
- [参考索引](../../index.md)：生成的 API 文档。

## 判断证据能支持什么结论 {#evidence}

从研究结果可以追溯到当时的输入和任务记录。若用仍在股票池中的公司回填历史成分，已退出的公司可能被漏掉，造成幸存者偏差。数据覆盖不足、资料过期或检验未运行时，结论中应注明这些限制。策略持仓和委员会讨论仅供研究参考，后续行动由使用者决定。

## 在结果的适用范围内阅读 {#read-results-within-their-scope}

阅读每项结果时，先看它的状态、输入、方法、覆盖范围和时间口径。成分股、行业回填、幸存者偏差和价格基准都会限制结论的适用范围。命令执行成功或结果已发布，都不代表科学上的背书。
