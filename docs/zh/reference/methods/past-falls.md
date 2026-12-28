# 历史下跌情景

按当前持仓回看，组合在历史大跌期间表现如何？

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `past_falls`（已有持仓价格时）

## 计算方法

对指数从高点至低点收益率为 -10% 或更低的区间，按当前权重估算组合收益率。另取近一年内组合表现最差的连续 21 个交易日，用这一段替代与其重叠的指数下跌区间。

```python
past_falls(prices: 'PriceHistory', weights: 'Array', names: 'Sequence[str]') -> 'list[dict[str, object]]'
_falls(index: 'Array') -> 'list[tuple[int, int]]'
```

## 返回值

按当前持仓估算的各次历史下跌期间的组合收益率。

## 说明与限制

假定未来的下跌与历史情景相近。

价格记录须超过 21 个交易日。

持仓缺少期初或期末价格时，按其余有价格持仓的加权平均收益率计算。

结果会列出这些持仓及权重。

优先参考所有持仓都有价格的情景。

历史情景分析是通行做法，情景选择规则由 AlphaLattice 设定。
