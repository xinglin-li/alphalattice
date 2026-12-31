# 文档索引

[English](README.md)

## 指南 {#guides}

在所用的智能体应用中打开一个空文件夹，按对应步骤安装，然后在对话中用一句话提出你的第一个研究问题。可使用 Claude Code、Codex、OpenCode、DeepSeek Harness、Cursor、VS Code，或在 Orca 的终端中运行智能体。参见[安装与启动](https://alphalattice.dev/docs/zh/guide/handbook/install/)及[开始使用](https://alphalattice.dev/docs/zh/guide/handbook/getting-started/)。

AlphaLattice 在本机计算股票研究，并记录其证据。研究报告记录的是历史研究；启用的已安装策略可以发布带日期的前向研究持仓。[研究流程](https://alphalattice.dev/docs/zh/guide/handbook/research-flows/)说明这些结论及其限制。AlphaLattice 不执行任何交易，也不承诺未来收益。

先看[功能总览](https://alphalattice.dev/docs/zh/guide/what-it-does/)：能做什么，做到什么程度。再按你想做的事选择指南：

## 开始 {#start}

- [安装并启动](https://alphalattice.dev/docs/zh/guide/handbook/install/)：安装方式，以及各版本的启动命令。
- [开始使用](https://alphalattice.dev/docs/zh/guide/handbook/getting-started/)：首次使用，实测的容量。在新文件夹里可以直接提问。

## 做研究 {#research}

- [和研究智能体协作](https://alphalattice.dev/docs/zh/guide/handbook/agents/)：专家、目标和团队。
- [研究流程](https://alphalattice.dev/docs/zh/guide/handbook/research-flows/)：研究、持仓、前向研究和复核。
- [研究与检验方法](https://alphalattice.dev/docs/zh/guide/handbook/methods/)：每类结果如何检验。
- [时间口径](https://alphalattice.dev/docs/zh/guide/handbook/temporal-statements/)：日期、成分、行业和价格。核对结果时先查这里。
- [公式因子](https://alphalattice.dev/docs/zh/guide/handbook/formula-factors/)：公式、配方、试验和复核。

## 每天使用 {#daily-use}

- [CLI](https://alphalattice.dev/docs/zh/guide/handbook/cli/)：回答、文件、续办和拒绝。
- [隐私和用量](https://alphalattice.dev/docs/zh/guide/handbook/privacy/)：用量的读取与控制，以及数据去向。

## 管理数据 {#manage-data}

- [数据与维护](https://alphalattice.dev/docs/zh/guide/handbook/data-and-care/)：更新、问题、备份和存储。
- [升级工作区](https://alphalattice.dev/docs/zh/guide/handbook/upgrading/)：升级到新版本，沿用原来的工作区和数据。
- [外部数据](https://alphalattice.dev/docs/zh/guide/handbook/third-party-and-data/)：模型、数据来源和条款。

## 扩展 {#extend}

- [扩展](https://alphalattice.dev/docs/zh/guide/handbook/extending/)：扩展方式的选择和试验。
- [修改去向](https://alphalattice.dev/docs/zh/guide/handbook/where-a-change-goes/)：每类修改的位置、示例和检查。
- [插件](https://alphalattice.dev/docs/zh/guide/handbook/plugins/)：编写并检验工作区插件。
- [智能体应用](https://alphalattice.dev/docs/zh/guide/handbook/agent-apps/)：用一个文件接入你的智能体应用。

## 了解设计 {#design}

- [遥测约定](https://alphalattice.dev/docs/zh/reference/telemetry/)：span、事件和属性的名称。
- [发布记录](https://alphalattice.dev/docs/zh/guide/handbook/release-notes/)：功能和平台情况。
- [参考索引](../index.md)：生成的 API 文档。

## 判断证据能支持什么结论 {#evidence}

从研究结果可以追溯到当时的输入和任务记录。若用仍在股票池中的公司回填历史成分，已退出的公司可能被漏掉，造成幸存者偏差。数据覆盖不足、资料过期或检验未运行时，结论中应注明这些限制。策略持仓和委员会讨论仅供研究参考，后续行动由使用者决定。

## 在结果的适用范围内阅读 {#read-results-within-their-scope}

阅读每项结果时，先看它的状态、输入、方法、覆盖范围和时间口径。成分股、行业回填、幸存者偏差和价格基准都会限制结论的适用范围。命令执行成功或结果已发布，都不代表科学上的背书。
