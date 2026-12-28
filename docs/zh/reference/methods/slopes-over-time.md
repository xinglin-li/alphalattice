# 采用 Newey–West 稳健标准误的收益率回归

哪些收益率与研究对象联动？联动幅度有多大？

股票的涨跌一部分来自大盘，一部分来自行业，其余来自自身。这种方法把日波动分解到各个来源，并说明每一部分的估计有多可靠。

假设某只股票对大盘的斜率为 1.2，对行业的斜率为 0.6。某一天大盘上涨 1%，行业上涨 2%。

记两个斜率为 $\hat\beta_1$ 和 $\hat\beta_2$，大盘和行业的涨幅为 $x_1$ 和 $x_2$。这只股票的预期涨幅为：

$$
\hat r = \hat\beta_1 x_1 + \hat\beta_2 x_2 \qquad \hat r = 1.2 \times 1\% + 0.6 \times 2\% = 2.4\%
$$

超出的部分来自它自身。

## 结果怎样判读

解释比例说明日波动中有多少来自大盘和行业。斜率明显大于标准误的两倍时，才值得解读。大盘与行业常常同步变动，因此两者的斜率可能此消彼长。

## 中文示例中的结果

在[示例工作区](../../ask/moves-with.md)中，标普 500 解释了埃克森美孚日波动的 4.5%，能源行业再增加 66.8%。

## 计算方法

用日收益率依次对大盘、不含该股的行业和其他指定标的作回归。另对最近 63 个交易日和此前 252 个交易日分别估计斜率，以检验其变化。

**最小二乘拟合**

$r_t$ 为第 $t$ 日被解释的收益率，$x_t$ 包含大盘、行业及其他指定标的的收益率。$\tilde X$ 和 $\tilde r$ 为减去均值后的数据。$\hat\beta$ 为各斜率，$a$ 为截距，$\hat e_t$ 为残差。$R^2$ 为日波动中得到解释的比例。

$$
r_t = a + x_t^{\top} \beta + e_t, \qquad \hat\beta = \left( \tilde X^{\top} \tilde X \right)^{-1} \tilde X^{\top} \tilde r, \qquad R^2 = 1 - \frac{\sum_t \hat e_t^2}{\sum_t (r_t - \bar r)^2} \tag{1}
$$

**Newey–West 方差**

$G$ 的各行为 $n$ 个交易日的 $g_t = (1, x_t^{\top})$，共 $k$ 列。$\hat\Omega$ 累加相隔 $j$ 日的残差乘积，最多取到 $q$ 日，$q$ 按 Newey 和 West (1994) 的规则确定。$\hat C$ 为系数的协方差矩阵，对角线元素的平方根为标准误。出处：[Newey, West (1987)](https://doi.org/10.2307/1913610)。

$$
\hat\Omega = \sum_{j=-q}^{q} \Big( 1 - \tfrac{|j|}{q+1} \Big) \sum_t \hat e_t\, \hat e_{t-j}\, g_t g_{t-j}^{\top}, \qquad \hat C = \frac{n}{n-k}\, (G^{\top} G)^{-1}\, \hat\Omega\, (G^{\top} G)^{-1} \tag{2}
$$

## 说明与限制

上涨日和下跌日适用同一线性关系。

至少需要 60 个共同交易日。比较斜率变化时，需要最近 63 个交易日和此前 252 个交易日。

下跌时的联动可能强于上涨时。大盘表现最差时，实际平均收益率明显偏离回归估计值。单独查看大盘大跌日的表现。

## 在 AlphaLattice 中使用

- [analyze relate](../commands/analyze-relate.md) — `explained`, `adds`, `slope_alone`, `slope`, `slope_before`, `slope_lately`, `slope_change`

### 返回值

各项回归系数及模型可解释的收益率波动比例。

## 另见

[statsmodels.regression.linear_model.OLS](https://www.statsmodels.org/stable/generated/statsmodels.regression.linear_model.OLS.html) · [statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html)

## 用 Python 计算

```python
slopes_over_time(values: FloatArray, beside: FloatArray) -> SlopesOverTime
newey_west_lag(count: int) -> int
```

## 出处

- [Newey, West (1987). A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix. Econometrica.](https://doi.org/10.2307/1913610)
- [Newey, West (1994). Automatic Lag Selection in Covariance Matrix Estimation. The Review of Economic Studies.](https://doi.org/10.2307/2297912)
