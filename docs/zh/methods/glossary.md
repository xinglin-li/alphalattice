# 词汇表

工作台和报告中的用词，每个词用一句话说明，并链接到计算方法。

工作台、报告和智能体的回答使用同一套词，每个词只有一个含义。点击一个词，可以查看它怎样计算，或者用在哪里。

```text
“无法判断”是什么意思？
```

## 收益


| 词 | 含义 | 出现在 |
| --- | --- | --- |
| [超额](../reference/methods/strategy-lead.md) | 同一时期内，策略收益率减去基准收益率。 | 策略、<br>回测 |
| [年化超额](../reference/methods/strategy-lead.md) | 每日超额收益的平均值，按全年 252 个交易日折算，已扣除交易成本。 | 回测、<br>研究记录 |
| [基准](../guide/strategy-lead.md) | 用来对照的收益。检验策略时，是等权持有同一股票池；日常运行时，还会列出标普 500。 | 策略、<br>回测 |
| [等权基准](../reference/methods/strategy-lead.md) | 在股票池的每家公司投入相同金额。如果策略赢不了它，说明选股没有带来好处。 | 回测 |
| [夏普](../reference/methods/sharpe-ratio.md) | 一年中每承担一单位波动所获得的收益。数值越高，同样的波动换来的收益越多。 | 回测 |
| [年换手率](../research/mistakes.md) | 一年中换掉的持仓相当于整个组合的几倍。等于 1 表示全部更换一次。 | 回测 |
| [交易成本](../research/mistakes.md) | 每次买卖从收益中扣除的费用。检验时按成交金额的 0.05% 计算。 | 持仓 |


## 检验


| 词 | 含义 | 出现在 |
| --- | --- | --- |
| [回测](../research/strategy.md) | 把策略规则放到历史行情中逐日运行，每天只使用当时已知的数据。 | 回测 |
| [版本](../research/versions.md) | 策略的一种确定写法。改动任何一处都是新版本，检验过的每个版本都会计数。 | 回测 |
| [t 值](../guide/strategy-lead.md) | 结果除以它的标准误。离零越远，越难用偶然解释。 | 回测、<br>因子检验 |
| [标准误](../reference/methods/block-error.md) | 样本有限时，平均值与真实值之间通常相差多少。 |  |
| [临界值](../reference/methods/bar-for-tries.md) | 结果要通过检验，t 值必须超过的数。检验的版本或因子越多，临界值越高。 | 回测、<br>因子检验 |
| [通过](../guide/strategy-lead.md) | 结果超过临界值，其他检验也没有否定它。 | 回测、<br>因子检验 |
| [未通过](../guide/strategy-lead.md) | 证据不足以排除偶然，但不等于证明想法无效。 | 回测、<br>因子检验 |
| [无法判断](../guide/strategy-lead.md) | 数值足够高，但数据不足以支持结论，例如用今天的成分股回测历史。 | 回测、<br>因子检验 |
| [样本不足](../guide/strategy-lead.md) | 参与检验的交易日太少，无法给出结论。策略至少需要 504 个，不含开头和最近的各一年。 | 回测、<br>模型 |
| [样本外](../positions/own-strategy.md) | 策略文件最后一次改动之后的交易日。改动时这段行情还没有发生，因此不可能迎合它。 | 回测 |
| [事前置信度](../reference/methods/chance-score.md) | 检验之前预计的成功概率。记录后不能修改。 | 研究记录 |
| [幸存者偏差](../research/mistakes.md) | 只检验留存至今的公司，漏掉已经退出的公司，使历史结果偏高。 | 回测 |
| [前视偏差](../research/mistakes.md) | 检验时用到了当时尚未公布的数据，得到的结果在当时无法实现。 |  |


## 因子与模型


| 词 | 含义 | 出现在 |
| --- | --- | --- |
| [因子](../research/factors.md) | 每天为每只股票算出的一个数，例如过去一年的涨幅。 | 因子检验 |
| [IC](../reference/methods/rank-correlation.md) | 得分排名与之后收益排名的相关程度，在 -1 到 1 之间。有用的因子通常也只有百分之几。 | 因子检验、<br>模型 |
| [分组收益](../reference/methods/sorted-groups.md) | 按得分把股票分成十组，分别列出各组之后的平均收益。 | 模型 |
| [动量](../examples/momentum-trials.md) | 过去一年涨幅较大的股票，随后几个月往往继续表现较好的倾向。 | 因子检验 |
| [股票池](../research/lists.md) | 研究可以选择的公司名单：某个指数、行业或自选名单。 | 研究记录、<br>持仓 |


## 风险


| 词 | 含义 | 出现在 |
| --- | --- | --- |
| [波动率](../reference/methods/annualized-volatility.md) | 日收益率围绕均值波动的幅度，按年折算。 | 回测、<br>风险提示 |
| [回撤](../reference/methods/maximum-drawdown.md) | 当前净值比此前最高点低多少。 | 策略、<br>回测 |
| [最大回撤](../reference/methods/maximum-drawdown.md) | 从某个高点到之后低点的最大跌幅。 | 策略、<br>回测 |
| [贝塔](../reference/methods/market-beta.md) | 指数变动 1% 时，组合平均变动多少。 | 风险提示 |
| [风险价值（VaR）](../reference/methods/value-at-risk.md) | 大约每二十天有一天会超过的单日亏损。 | 风险提示 |
| [预期尾部损失（ES）](../reference/methods/expected-shortfall.md) | 最差的二十分之一交易日的平均亏损。 | 风险提示 |
| [等效独立持仓数](../reference/methods/diversification-ratio.md) | 相当于持有多少只互不相关的股票。五十家同涨同跌的公司，可能只相当于几只。 | 风险提示 |
| [有效方向数](../reference/methods/principal-directions.md) | 风险分散在几个独立的来源上。接近 1 时，几乎全部来自大盘。 | 风险提示 |


## 持仓与复核


| 词 | 含义 | 出现在 |
| --- | --- | --- |
| [调仓](../positions/daily-update.md) | 通过买卖，使持仓符合策略当天的要求。 | 调仓 |
| [委员会](../positions/review.md) | 多位智能体从不同角度质疑持仓，并给出一份意见。它不改变持仓。 | 报告、<br>团队 |
| [依据](../record/log.md) | 某项说法所依据的公告、数字或检验，都可以打开查看。 | 研究记录、<br>报告 |
| [经验](../record/lessons.md) | 一项研究得出的结论，注明依据哪些检验。下一项相近的研究会先读到它。 | 经验 |


没有列出的指标，可以按名称在[方法列表](../guide/handbook/methods.md)中查找。公式中的符号见[符号约定](notation.md)。
