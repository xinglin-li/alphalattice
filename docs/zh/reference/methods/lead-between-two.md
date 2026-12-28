# 收益率差异检验

哪一方的收益率更高？差异是否显著？

## 在 AlphaLattice 中使用

- [analyze compare](../commands/analyze-compare.md) — `lead_a_year`, `lead_over_the_days`, `lead_needed`, `more_years`, `verdict`（第一个以外的每个对象）

## 计算方法

先将日收益率之差的均值年化。用区块标准误做双侧检验，临界值按本次成对比较的总次数调整。若差异不显著，再根据同一组数据估计还需多少年才能区分两者。

```python
_beside(name: 'str', days: 'Together', at: 'int', against: 'int', lacks: 'list[Lack]') -> 'tuple[dict[str, Figure], str]'
```

## 返回值

收益率较高的一方，以及差异能否用偶然因素解释。

## 说明与限制

选择比较对象时，没有按此前涨幅筛选。

比较至少需要 60 个共同交易日。达到 252 个交易日才报告年化结果，达到 504 个交易日才给出判定。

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

根据已发生的上涨选择股票，会引入选择偏差。

核对选入这只股票的原因是否为过去表现好。

从选定这只股票之后的交易日开始比较。

结合区块标准误与多重检验校正。

## 另见

[区块标准误](block-error.md) · [多重检验的临界值（Šidák 校正）](bar-for-tries.md)
