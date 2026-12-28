# 持仓相关性分组（平均连接法）

哪些持仓经常同步涨跌？

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `groups`（已有持仓价格时）

## 计算方法

先将每只股票单独分组。用最近 252 个交易日的数据，计算任意两组之间所有跨组股票对的平均相关系数。每次合并平均相关系数最高的两组，直到最高值低于 0.4。

```python
groups(known: 'NDArray[np.intp]', tie: 'Array', held: 'Held', shares: 'Array') -> 'list[dict[str, Any]]'
```

## 返回值

按日收益率联动程度划分的持仓组。

## 说明与限制

假定过去一年的相关性在下个月仍有代表性。

需要超过 21 个交易日的记录。价格不全的持仓不参与分组。

持仓之间的联动可能只持续一段时间。

组内平均相关系数接近合并界限。

延长区间，复核组内股票之间的相关性。

文献按相关性对股票分层。平均连接法和合并界限由 AlphaLattice 选定。

[Mantegna (1999). Hierarchical structure in financial markets. The European Physical Journal B. https://doi.org/10.1007/s100510050929: Hierarchical structure in financial markets](https://doi.org/10.1007/s100510050929)

## 另见

[日收益率相关系数](daily-correlation.md) · [scipy.cluster.hierarchy.linkage](https://docs.scipy.org/doc/scipy/reference/generated/scipy.cluster.hierarchy.linkage.html)
