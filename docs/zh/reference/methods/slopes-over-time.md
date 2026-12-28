# 采用 Newey–West 稳健标准误的收益率回归

哪些收益率与研究对象联动？联动幅度有多大？

## 在 AlphaLattice 中使用

- [analyze relate](../commands/analyze-relate.md) — `explained`, `adds`, `slope_alone`, `slope`, `slope_before`, `slope_lately`, `slope_change`

## 计算方法

用最小二乘法拟合日收益率，依次纳入大盘、剔除该股后的行业和其他标的的收益率。按 Newey–West 规则确定滞后阶数，估计稳健标准误。另将最近 63 个交易日与此前 252 个交易日分开估计斜率。

```python
slopes_over_time(values: 'FloatArray', beside: 'FloatArray') -> 'SlopesOverTime'
newey_west_lag(count: 'int') -> 'int'
```

## 返回值

各项回归系数及模型可解释的收益率波动比例。

## 说明与限制

上涨日和下跌日适用同一线性关系。

至少需要 60 个共同交易日。比较斜率变化时，需要最近 63 个交易日和此前 252 个交易日。

下跌时的联动可能强于上涨时。

大盘表现最差时，实际平均收益率明显偏离回归估计值。

单独查看大盘大跌日的表现。

[Newey, West (1987). A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix. Econometrica. https://doi.org/10.2307/1913610: A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix](https://doi.org/10.2307/1913610)

[Newey, West (1994). Automatic Lag Selection in Covariance Matrix Estimation. The Review of Economic Studies. https://doi.org/10.2307/2297912: Automatic Lag Selection in Covariance Matrix Estimation](https://doi.org/10.2307/2297912)

## 另见

[statsmodels.regression.linear_model.OLS](https://www.statsmodels.org/stable/generated/statsmodels.regression.linear_model.OLS.html) · [statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html)
