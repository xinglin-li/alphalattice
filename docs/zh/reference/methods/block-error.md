# 区块标准误

日均值的抽样误差有多大？

## 在 AlphaLattice 中使用

- [strategy judge](../commands/strategy-judge.md) — `ranking`, `first_names`（仅用于模型，代替策略的超额收益）

## 计算方法

从每个交易日开始取连续 21 个交易日，到样本末尾后接回首日。用样本天数除以区块长度，得到样本相当于多少个区块。将区块均值的标准差除以该数的平方根。检验后续收益时，若持有期的 4 倍更长，就用该长度划分区块。

```python
error_of(days: 'FloatArray', *, together: 'int' = 21) -> 'float | None'
kept_together(ahead: 'int') -> 'int'
```

## 返回值

日均值的估计标准误。

## 说明与限制

相隔一个区块后，交易日之间的相关性消失。

按默认区块长度，超过 21 个交易日才可估计标准误，至少需要 504 个交易日才给出判定。

**均值的标准误**

$$
\mathrm{se} = \sqrt{\frac{b}{n} \cdot \frac{1}{n} \sum_{i=1}^{n} \left(\bar{x}_{i,b} - \bar{x}\right)^2}
$$

x̄ 为 n 个交易日的均值。x̄ᵢ,ᵦ 为从第 i 日起连续 b 个交易日的均值，超过样本末尾时接回首日。

模拟使用 2,500 组样本，每组覆盖九年。策略优势每三至六个月变化一次，存在时的年化幅度为两个标准差。在这一设定下，误报率为 9% 至 13%，高于 5% 的目标水平。

查看超额收益是否集中在某一时段。

按年比较检验结果。

区块首尾相接，使每个交易日权重相同。区块长度由 AlphaLattice 设定。

[Künsch (1989). The Jackknife and the Bootstrap for General Stationary Observations. The Annals of Statistics. https://doi.org/10.1214/aos/1176347265: The Jackknife and the Bootstrap for General Stationary Observations](https://doi.org/10.1214/aos/1176347265)
