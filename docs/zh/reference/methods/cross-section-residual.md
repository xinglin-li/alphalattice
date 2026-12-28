# 截面中性化

剔除行业影响后，得分还剩多少？

## 在 AlphaLattice 中使用

- [analyze table](../commands/analyze-table.md) — `table`, `first_rows`（步骤要求剔除行业或指标时）

## 计算方法

每天在股票截面上单独做最小二乘回归。用指定的分组和数值变量解释得分，保留残差。

```python
left(found: 'Table', column: 'str', of: 'Sequence[str]', name: 'str') -> 'Table'
```

## 返回值

各项得分中无法由指定变量解释的部分。

## 说明与限制

假定当日得分与各解释变量之间为线性关系。

每个交易日的有效股票数至少为回归设计矩阵列数的两倍。

部分分组的股票较少。

部分交易日没有残差结果。

改在各行业内分别对股票分组。

逐日回归，不做显著性检验，未引用特定论文。

## 另见

[numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html)
