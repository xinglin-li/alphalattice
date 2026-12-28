# 条件收益差检验

条件成立与不成立时，后续收益率有差异吗？

## 在 AlphaLattice 中使用

- [analyze table](../commands/analyze-table.md) — `found`（检验某一条件时）

## 计算方法

在同一交易日，用满足条件的股票与其余股票比较后续平均收益率。若只有一只股票，就比较条件成立和不成立的交易日。用区块标准误和按全部检验次数调整的临界值检验均值差。能估计最小可识别差异时，同时报告该值。

```python
test(found: 'Table', when: 'str', outcome: 'str') -> 'Told'
apart(some: 'Panel', others: 'Panel', spans: 'int') -> 'Mean | None'
```

## 返回值

两组后续平均收益率之差及其显著性。

## 说明与限制

两组的差别仅在于是否满足该条件。

至少需要 630 个交易日才给出判定。

**均值的标准误**

$$
\mathrm{se} = \sqrt{\frac{b}{n} \cdot \frac{1}{n} \sum_{i=1}^{n} \left(\bar{x}_{i,b} - \bar{x}\right)^2}
$$

x̄ 为 n 个交易日的均值。x̄ᵢ,ᵦ 为从第 i 日起连续 b 个交易日的均值，超过样本末尾时接回首日。

**t 分布临界值**

$$
c_m = F_{t_\nu}^{-1}\!\left((1 - \alpha)^{1/m}\right), \qquad \nu = \frac{n}{b} - 1
$$

m 为检验次数，n 为交易日数。区块长度 b 默认为 21 个交易日，模型预测期较长时会增加。α = 5% 表示目标误报率。F 为 t 分布函数，自由度为 ν。

满足条件的交易日可能很少。

最小可识别差异已超出合理的效应范围。

注明现有数据无法判断。

按实际交易日顺序计算两组均值之差。

## 另见

[区块标准误](block-error.md) · [多重检验的临界值（Šidák 校正）](bar-for-tries.md)
