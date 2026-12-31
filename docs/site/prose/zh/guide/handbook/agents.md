# 与研究智能体协作

如已有一组持仓需要复核，可问智能体「这组持仓有哪些异议？请出示依据。」AlphaLattice 会保存计算结果、公告发现和相关决定。初次使用请参阅[快速开始](getting-started.md)。

<a id="start"></a>
<a id="specialists-and-evidence"></a>

## 谁阅读公告？各位专家如何分工？ {#who-reads-the-filings-and-how-do-the-specialists-help}

公告分析员阅读持仓公司近期发布的公告，每项发现均附原文依据。其他专家说明数据问题、因子检验、模型结果、风险及组合构建情况。由负责研究的智能体汇总各方意见。

<a id="committee"></a>
<a id="when-the-committee-meets"></a>

## 谁可以对持仓提出异议？ {#who-can-object-to-the-holdings}

首席风险官根据公告发现复核拟议持仓。投委会成员也可提出异议，组合经理记录已处理异议的裁定。讨论结束时仍未裁定的异议会在报告中注明。

## 四种结论分别表示什么？ {#what-do-the-four-verdicts-mean}

- **通过**（`PROCEED`）：投委会没有需要列明的保留意见。
- **通过并附保留意见**（`PROCEED_WITH_NOTES`）：请阅读报告所列的保留意见。个别持仓有问题时，报告可建议避开或减持。
- **未通过**（`DECLINE`）：组合整体存在问题，例如数据有误、超出风险上限或缺少关键依据。请先查阅报告所列原因，再决定如何继续。
- **交由本人决定**（`FOR_THE_PERSON`）：请查阅组合经理列明的待决事项或原因。

持仓保留 AlphaLattice 计算的权重。是否采纳投委会意见，由你决定。

<a id="your-decisions"></a>

## 在哪里回答？ {#where-do-i-answer}

智能体提请你作出决定时，可直接在对话中回答。也可在对话中请智能体出示相关公告或说明提出异议的依据。

<a id="goals-and-team"></a>

## 在哪里查看结果及参与人员？ {#where-can-i-see-the-result-and-who-did-the-work}

打开审查报告，可查看结论、需要关注的持仓，以及各项异议与裁定。工作台的**研究记录**页列出进行中的工作及其成果；打开其中一项，可在**对话**中查看往来内容。负责研究的智能体向各位专家分派工作，**团队**页列出这些成员，以及各自的职责和参与的研究。

审查时间及适用范围见[公告审查与投委会](../../positions/review.md)。智能体遵循的步骤见[投委会操作说明](https://github.com/xinglin-li/alphalattice/blob/main/docs/agents/convene-the-committee.md)。
