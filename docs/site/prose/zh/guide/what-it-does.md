---
title: 功能总览
description: AlphaLattice 能做什么，做到什么程度。
---

# 功能总览

在 Claude Code、Codex 等应用里提出要求，智能体完成研究，结果显示在对话旁的工作台里。点开名称，可以看到怎样提问、怎样看结果。

想先看看，可以对智能体说“带我试用五分钟”。

![工作台总览页：策略与标普 500 对照，以及当天完成的工作。](../assets/overview-dark.webp){ .shot data-light="../assets/overview-light.webp" }

## 适合谁用 {#who}

- **个人投资者：** 用自己的话提问即可，不需要会编程，代码由智能体编写。
- **专业人士：** 每条规则、每个数字和每一步都可以打开核对，也可以加入自己的策略、因子和模型。

每个工作区归一个人在一台电脑上使用，没有供团队共用的账号。公司也可以使用，见[公司可以使用吗](https://alphalattice.dev/docs/zh/guide/handbook/third-party-and-data.md#commercial-use)。

## 提问 {#ask}

| 功能 | 说明 | 版本 |
| --- | --- | --- |
| [历史表现](../ask/performance.md){#ask-performance} | 收益、波动和回撤 | 0.3.1 |
| [比较表现](../ask/compare.md){#ask-compare} | 在相同日期比较，并检验差异 | 0.3.1 |
| [同步涨跌](../ask/moves-with.md){#ask-relate} | 跟随大盘还是行业，近期是否改变 | 0.3.1 |
| [波动范围](../ask/range.md){#ask-range} | 未来一个月内的价格区间 | 0.3.1 |
| [价差收敛](../ask/price-gap.md){#ask-gap} | 两只股票的价格比例是否稳定 | 0.3.3 |
| [财务数据](../ask/company-figures.md){#ask-figures} | 20 项，以当时已公开的为准 | 0.3.2 |
| [公告检索](../ask/filings.md){#ask-filings} | 检索公告全文，逐家引用原句 | 0.3.0 |
| [SQL](../ask/sql.md){#ask-sql} | 查询和导出本机保存的数据 | 0.3.1 |

## 检验想法 {#research}

| 功能 | 说明 | 版本 |
| --- | --- | --- |
| [信号](../research/signal.md){#research-table} | 某种信号之后，收益是否不同 | 0.3.2 |
| [策略](../research/strategy.md){#research-strategy} | [多个版本](../research/versions.md)和[股票池](../research/lists.md)的回测 | 0.3.0 |
| [看到的策略](../research/outside.md){#research-outside} | 检验文章、代码、持仓表或收益曲线 | 0.3.4 |
| [因子模型](../research/factors.md){#research-factors} | 哪些指标能预测收益 | 0.1.0 |
| [脚本](../research/scripts.md){#research-script} | 用 Python 处理其他问题 | 0.3.2 |

## 每日持仓 {#daily}

| 功能 | 说明 | 版本 |
| --- | --- | --- |
| [第一份持仓](../positions/first.md){#daily-first} | 从准备数据到复核报告 | 0.1.0 |
| [自动更新](../positions/daily-update.md){#daily-update} | 更新行情和持仓，列出变动 | 0.2.0 |
| [公告审查](../positions/review.md){#daily-review} | 阅读公告，由投委会给出结论 | 0.2.0 |
| [自己的策略](../positions/own-strategy.md){#daily-own} | 让检验过的策略每天运行 | 0.3.1 |

## 风险与上限 {#risk}

| 功能 | 说明 | 版本 |
| --- | --- | --- |
| [风险分析](../risk/analysis.md){#risk-analysis} | 风险来源和大跌时的损失 | 0.3.1 |
| [持仓上限](../risk/limits.md){#risk-limits} | 限制权重、换手和回撤 | 0.3.3 |

## 记录与经验 {#record}

| 功能 | 说明 | 版本 |
| --- | --- | --- |
| [研究记录](../record/log.md){#record-log} | 每项研究的结论、证据和步骤 | 0.3.0 |
| [运行统计](../record/counts.md){#record-counts} | 完成、中断和被拒绝的次数 | 0.3.4 |
| [审阅](../record/evaluation.md){#record-evaluation} | 审阅完成的研究，留下意见 | 0.3.3 |
| [经验和要求](../record/lessons.md){#record-lessons} | 下一项相近的研究会先读到 | 0.3.1 |
| [跨应用继续](../record/go-on.md){#record-handover} | 在新对话里接着做之前的研究 | 0.3.2 |
| [分工](../record/team.md){#record-team} | 谁参与研究，依据哪一版指令 | 0.3.2 |

## 加入自己的内容 {#extend}

| 内容 | 说明 | 版本 |
| --- | --- | --- |
| [策略](../extend/strategy.md){#extend-strategy} | 一个 Python 文件，可以每天运行 | 0.3.0 |
| [因子](../extend/factor.md){#extend-factor} | 用价格和成交量写成的公式 | 0.1.0 |
| [模型](../extend/model.md){#extend-model} | 每天给股票评分的文件 | 0.3.1 |
| [数据源](../extend/data-source.md){#extend-data} | 其他来源的行情或经济数据 | 0.3.2 |

## 现在做不到的 {#not-yet}

- 不接券商，不下单，结果不构成投资建议。
- 不承诺跑赢市场。见[会比买指数基金更好吗](index-fund.md)。
- 研究使用美国市场的日频数据。策略只能做多，可持有美国公司，也可使用[已准备好的港股名单](../reference/extending-workspace.md#hong-kong-names)。其他市场[可以查询报价](../ask/performance.md#markets)，其中的股票[可以比较](../ask/compare.md#markets)。
- 接入的数据源还不能用于因子与模型研究，但可以保存成表，供策略文件读取。自己的评分文件可以[用来检验](../extend/data-source.md#scores)。
- 因子与模型研究还不能在纳斯达克 100 上运行，但可以在全部股票之间排序检验因子。
- 超过 20 MB 的公告不会读取，报告会写明是哪家公司。
- 只支持中文和英文。见[使用哪种语言](#languages)。

## Linux、Mac 和 Windows 都能用吗？ {#apps}

AlphaLattice 支持 Linux、Mac 和 Windows。已测试 Linux 和 macOS 的安装及离线首次运行。Mac 需要 Apple 芯片和 macOS 14 或更新版本，Intel 芯片的 Mac 无法安装。AlphaLattice 免费，模型费用由智能体应用按你的账号收取。

| 应用 | 验证程度 |
| --- | --- |
| Claude Code、Codex | 每次发布前用真实模型测试 |
| Orca | 用真实模型测试过一次 |
| DeepSeek Harness、OpenCode | 用脚本代替模型测试 |
| VS Code、Cursor | 可以配置，尚未完整测试 |

在 DeepSeek Harness 中，设置程序无法接入 AlphaLattice 的工具，智能体通过命令完成工作。见[智能体应用](https://alphalattice.dev/docs/zh/guide/handbook/agent-apps.md#what-we-saw-in-each-app)。

## 使用哪种语言 {#languages}

AlphaLattice 支持中文和英文。对话中，你用哪种语言提问，智能体就用哪种语言回答。保存的报告使用你提问时的语言，其中较长的公告说明可能仍是英文。

工作台打开时是英文，在**设置**中选择中文后，各页面随之切换。你和智能体写下的内容保持原文。服务重启后，可能需要重新选择。

## 用时和费用 {#measured}

| 实测一次 | 版本 | 用时 | 费用 |
| --- | --- | ---: | ---: |
| 首次使用，Claude Code 与 Haiku | 0.3.4 | 13.4 分钟 | $0.35 |
| 首次使用，Codex 与 GPT-6 Luna | 0.3.4 | 18.4 分钟 | $0.11 |
| 次日更新，Claude Code 与 Haiku | 0.3.3 | 2.7 分钟 | $0.26 |
| 次日更新，Codex 与 GPT-6 Luna | 0.3.3 | 5.9 分钟 | $0.07 |

股票池为纳斯达克 100。测量前两项时，其他工作占用了约 95% 的处理器。

## 数据留在哪里 {#data}

工作区、行情、研究记录和备份都在你的电脑上。你的问题和智能体读到的文字会发给该应用的模型。提问时只读取所点名称的公开数据；准备股票池、首次使用和每日更新会先问你，联网随时可以关闭。详见[管理数据与工作区](https://alphalattice.dev/docs/zh/guide/handbook/data-and-care.md)和[隐私](https://alphalattice.dev/docs/zh/guide/handbook/privacy.md)。
