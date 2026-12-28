# 组合因子偏离

与股票池相比，组合更偏向哪类公司？

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `tilts`（已有当日因子数据时）

## 计算方法

对每项指标，先在行业内给股票排名。按持仓权重计算有数据股票的平均排名，再与整个股票池的简单平均排名比较。

```python
tilts(day: 'DayRanks', listings: 'Sequence[str]', weights: 'Array') -> 'list[dict[str, Any]]'
```

## 返回值

组合与整个股票池在各因子排名上的差异。

## 说明与限制

排名足以反映偏离程度。

需要持仓在当日的因子数据。

少数排名极端的持仓可能主导组合偏离。

查看各只持仓的排名差异。

逐一核对持仓和排名。

采用排名均值，未引用特定论文。
