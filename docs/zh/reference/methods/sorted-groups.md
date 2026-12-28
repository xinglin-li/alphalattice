# 按得分分组检验收益差

高分组和低分组的后续收益率相差多少？

## 在 AlphaLattice 中使用

- [analyze table](../commands/analyze-table.md) — `found`（分组检验时）

## 计算方法

每天按得分将股票等分，用最高分组的后续平均收益率减去最低分组的对应值。用区块标准误和按全部检验次数调整的临界值检验差异。只有一只股票时，根据截至当天的历史得分确定当日分组。

```python
sort(found: 'Table', by: 'Sequence[str]', outcome: 'str', *, groups: 'int') -> 'Sorted'
judged(figure: 'NDArray[np.float64]', spans: 'int', *, days: 'int | None' = None) -> 'Mean'
```

## 返回值

最高分组与最低分组的后续平均收益率之差。

## 说明与限制

除得分外，各组具有可比性。

按股票池分组时，每组每天至少需要 5 只股票。至少有 630 个交易日才给出判定。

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

最高分组可能集中在同一行业。

结果会列出占比最高的行业。

先剔除行业影响，再分组。

按得分分组是通行做法。按检验次数调整临界值是 AlphaLattice 的规定。

## 另见

[区块标准误](block-error.md) · [多重检验的临界值（Šidák 校正）](bar-for-tries.md)
