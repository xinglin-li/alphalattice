# 日收益率相关系数

两组日收益率的走势有多一致？

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `closest`, `groups`（已有持仓价格时）
- [analyze relate](../commands/analyze-relate.md) — `correlation`

## 计算方法

取两组数据共有的交易日，用对应的日收益率计算皮尔逊相关系数。

```python
_related(asked: 'Course', others: 'Sequence[Course]', every: 'Together', days: 'Together', lacks: 'list[Lack]') -> 'list[Subject]'
_ties(worth: 'Array') -> 'tuple[NDArray[np.intp], Array]'
```

## 返回值

日收益率的相关程度，取值范围为 -1 至 1。

## 说明与限制

两组收益率近似线性相关。

两组收益率至少要有 60 个共同交易日。

个别交易日的极端收益可能左右估计结果。

剔除该日后，相关系数明显变化。

延长样本期后重新计算。

采用通用统计量，未引用特定论文。

## 另见

[numpy.corrcoef](https://numpy.org/doc/stable/reference/generated/numpy.corrcoef.html)

## 示例

在五个交易日中，第二只股票的涨跌幅约为第一只的一半，个别交易日略有偏离。

```python docs-example
import numpy as np

first = np.array([1.0, -2.0, 1.5, -0.5, 0.8])
second = first / 2 + np.array([0.2, 0.1, -0.2, 0.1, -0.2])
print(f"{np.corrcoef(first, second)[0, 1]:.2f}")
```

```text
0.97
```

相关系数为 0.97，说明走势接近。仅凭相关系数看不出第二只股票的涨跌幅约为第一只的一半。
