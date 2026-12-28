# 重叠收益的均值检验（Newey–West）

收益区间重叠时，均值是否显著偏离零？

## 在 AlphaLattice 中使用

- `study summary` — `result`
- `study verify` — `result`
- `trial run` — `comparison`
- `trial show` — `comparison`

## 计算方法

将样本均值除以 Newey–West 稳健标准误。滞后阶数取持有期减一与 Newey–West 规则给出值中的较大者，上限为样本量减一。按标准正态分布计算双侧 p 值。

```python
newey_west_mean_test(values: 'FloatArray', *, minimum_lag: 'int' = 0) -> 'NeweyWestResult'
```

## 返回值

平均秩相关系数或首尾两组的平均收益差是否显著偏离零。

## 说明与限制

样本包含足够多的交易日。

使用滚动样本外检验的样本。

持有期较长时，100 组无效应数据中仍有 12 组误报。

检查持有期是否超过数个交易日。

提高临界值，或改用区块标准误。

[Newey, West (1987). A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix. Econometrica. https://doi.org/10.2307/1913610: A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix](https://doi.org/10.2307/1913610)

[Newey, West (1994). Automatic Lag Selection in Covariance Matrix Estimation. The Review of Economic Studies. https://doi.org/10.2307/2297912: Automatic Lag Selection in Covariance Matrix Estimation](https://doi.org/10.2307/2297912)

## 另见

[statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html)
