---
title: 检验策略相对早期文件的增量
description: 策略即使跑赢股票池，也要看它是否超出了早期文件已有的贡献。
---

# 检验策略相对早期文件的增量

把过去表现好的几个策略合在一起，在同一段历史上往往表现不错。增量检验要问的是：早期策略的某种固定组合，是否已经解释了这次超额收益。

## 哪些早期结果纳入比较 {#inputs}

检验使用之前已经判定过、具有相同对照口径的文件。先把早期文件和新文件的日超额收益按交易日对齐。某个早期文件在一天没有结果，就按当天贡献为零处理。常数序列没有可用的波动。其余序列按与当前超额收益的关联排序，每十个交易日最多纳入一条。

## 怎样判定 {#verdict}

先检验[相对持有原股票池的超额收益](https://alphalattice.dev/docs/zh/reference/methods/strategy-lead.md)是否越过按试验次数调整的门槛。接着检验增量是否也能越过门槛，这一步用增量标准误和整体超额标准误中较大的一个。合并策略可能省下一小笔很稳定的交易成本，用较大的标准误可以避免将这种节省误判成新的投资信号。

整体超额过线而增量没有过线时，结论是无法与早期文件区分。从未用于开发的一年，以及投入使用后的交易日，都可以提供新的证据。

## 复算一个固定组合 {#example}

构造 504 个交易日的数据。如果新序列只是两条早期序列的固定组合，那么它的增量为零。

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

这个问题源于 Huberman 和 Kandel 的《Mean-Variance Spanning》（1987）。取较大的标准误，以及按样本长度限制纳入的序列数，是 AlphaLattice 的选择。
