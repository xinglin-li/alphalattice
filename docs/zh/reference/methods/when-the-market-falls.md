# 大盘表现最差时的日均收益率

大盘跌幅最大时，研究对象表现如何？

## 在 AlphaLattice 中使用

- [analyze relate](../commands/analyze-relate.md) — `on_its_worst_days`, `its_worst_days`（与 SPY 对照时）

## 计算方法

按大盘收益率从低到高选取交易日。每 20 日取一日，向上取整，至少取 5 日。分别计算研究对象和大盘在这些交易日的平均收益率。

```python
_worst(own: 'Array', market: 'Array', days: 'Together') -> 'dict[str, Figure]'
```

## 返回值

大盘收益率最低的一组交易日内，研究对象的平均收益率。

## 说明与限制

假定未来的大跌与样本中的大跌相近。

两组收益率至少要有 60 个共同交易日。

样本期内大跌的交易日可能很少。

核对样本天数和标准误。

将起始日期前移后重新计算。

对选定交易日取均值，未引用特定论文。
