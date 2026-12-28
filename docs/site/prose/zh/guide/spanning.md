---
title: 检验策略相对早期文件的增量
description: 策略即使跑赢股票池，也要看它是否超出了早期文件已有的贡献。
---

# 检验策略相对早期文件的增量

从回测中挑出表现最好的策略再组合，往往能在同一段历史上取得领先。此前策略组成的组合能否解释新策略的超额收益？组合的权重由最小二乘法在同一批交易日上拟合。增量检验回答这个问题。

## 哪些策略纳入比较 {#inputs}

只考虑此前在同一名单上检验过的策略。按交易日对齐各策略的日超额收益。此前的策略缺少某日数据时，当日超额收益按零计。

只剔除没有波动的序列。按与新策略日超额收益的相关系数绝对值从高到低选取；近乎相同的序列不会剔除，它们排在最前，占用一个名额。每十个交易日最多纳入一条序列。

## 怎样判定增量是否显著 {#verdict}

先检验[相对持有原股票池的超额收益](https://alphalattice.dev/docs/zh/reference/methods/strategy-lead.md)是否显著。临界值随检验次数调整。通过后，再用同一临界值检验增量。

检验增量时，取增量和整体超额收益两者中较大的标准误。组合策略可能节省少量交易成本。如果每天节省的金额很稳定，只用增量自身的标准误，容易将这部分节省误判为新信号。

如果整体超额收益通过检验，但增量未通过，现有证据还不足以区分新策略与此前的策略。可以用开发时留出的一年或策略启用后的交易日继续检验。

## 复算固定权重组合的增量 {#example}

用 504 个交易日的模拟数据，将两条已有序列按固定权重组合。新序列完全由这两条序列构成，日均增量为零。

```python docs-example
import numpy as np
from alphalattice.capabilities.validation.spanning import added

day = np.arange(504)
earlier = np.column_stack((np.sin(day / 5) / 100, np.cos(day / 9) / 100))
result = added(earlier @ np.array([0.6, 0.4]), earlier)
assert result.against == 2
assert result.mean == 0.0
print(result.against, result.mean)
```

```text
2 0.0
```

这一问题见 Huberman 和 Kandel 的《Mean-Variance Spanning》（1987）。取较大的标准误和按样本长度限制序列数，都是 AlphaLattice 的实现选择。
