# 市场状态差异检验

信号的效果是否随市场状态变化？

## 在 AlphaLattice 中使用

- [analyze table](../commands/analyze-table.md) — `found`（检验两种市场状态时）

## 计算方法

将每日分组收益差对市场状态指示变量做回归。稳健标准误至少考虑 21 个交易日的滞后，缺失观测保留原交易日位置。临界值按全部检验次数调整。

```python
regimes(found: 'Table', sort: 'Sorted', when: 'str') -> 'Told'
```

## 返回值

两种市场状态下分组收益差的均值之差。

## 说明与限制

当日收盘时已知市场状态。

样本至少覆盖 30 个月。两种状态都要覆盖足够多的月份，且各自出现足够多次。

**t 分布临界值**

$$
c_m = F_{t_\nu}^{-1}\!\left((1 - \alpha)^{1/m}\right), \qquad \nu = \frac{n}{b} - 1
$$

m 为检验次数，n 为交易日数。区块长度 b 默认为 21 个交易日，模型预测期较长时会增加。α = 5% 表示目标误报率。F 为 t 分布函数，自由度为 ν。

某种市场状态可能只出现一两段。

查看各状态分别出现了多少段。

注明现有数据无法判断。

[Newey, West (1987). A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix. Econometrica. https://doi.org/10.2307/1913610: A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix](https://doi.org/10.2307/1913610)

## 另见

[按得分分组检验收益差](sorted-groups.md) · [多重检验的临界值（Šidák 校正）](bar-for-tries.md) · [statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html)
