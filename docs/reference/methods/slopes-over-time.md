# Return regression with Newey–West standard errors

Which returns move together, and by how much?

A stock moves with the market, with its industry and for reasons of its own. This splits its daily moves among them, and says how sure each part is.

Take a stock with a slope of 1.2 on the market and 0.6 on its industry. One day the market rises by 1% and the industry by 2%.

Let $\hat\beta_1$ and $\hat\beta_2$ be the slopes and $x_1$ and $x_2$ the two moves. The move expected of the stock is:

$$
\hat r = \hat\beta_1 x_1 + \hat\beta_2 x_2 \qquad \hat r = 1.2 \times 1\% + 0.6 \times 2\% = 2.4\%
$$

What it moves beyond that is its own.

## How to read the result

The share explained says how much of the daily movement comes from the market and the industry. A slope is worth reading only when it is well over twice its standard error. The market and an industry often move together, so their two slopes can shift between them.

## In the English example

In the [example workspace](../../ask/moves-with.md), the S&P 500 explains 4.5% of ExxonMobil's daily movement, and the energy industry a further 66.8%.

## The calculation

The daily returns are regressed on the market, then on the industry without the stock itself, then on the others named. A slope is also fitted for the last 63 trading days and for the 252 before them, so that a change can be tested.

**Least-squares fit**

$r_t$ is the return explained on day $t$ and $x_t$ holds the returns of the market, the industry and any others named. $\tilde X$ and $\tilde r$ are the same with their means taken away. $\hat\beta$ holds the slopes, $a$ is the intercept and $\hat e_t$ the residual. $R^2$ is the share of the daily variation explained.

$$
r_t = a + x_t^{\top} \beta + e_t, \qquad \hat\beta = \left( \tilde X^{\top} \tilde X \right)^{-1} \tilde X^{\top} \tilde r, \qquad R^2 = 1 - \frac{\sum_t \hat e_t^2}{\sum_t (r_t - \bar r)^2} \tag{1}
$$

**Newey–West variance**

$G$ has the rows $g_t = (1, x_t^{\top})$ of the $n$ days, with $k$ columns. $\hat\Omega$ adds up products of residuals $j$ days apart, up to $q$, the lag of Newey and West (1994). $\hat C$ is the covariance matrix of the coefficients, and the roots of its diagonal are the standard errors. Source: [Newey, West (1987)](https://doi.org/10.2307/1913610).

$$
\hat\Omega = \sum_{j=-q}^{q} \Big( 1 - \tfrac{|j|}{q+1} \Big) \sum_t \hat e_t\, \hat e_{t-j}\, g_t g_{t-j}^{\top}, \qquad \hat C = \frac{n}{n-k}\, (G^{\top} G)^{-1}\, \hat\Omega\, (G^{\top} G)^{-1} \tag{2}
$$

## Notes and limits

The same linear relationship holds on rising and falling days.

At least 60 common sessions are required. Comparing slopes requires the latest 63 sessions and the preceding 252.

Returns can track the market more closely on down days. The average return on the market’s worst days differs markedly from the regression estimate. Examine the market’s worst days separately.

## In AlphaLattice

- [analyze relate](../commands/analyze-relate.md) — `explained`, `adds`, `slope_alone`, `slope`, `slope_before`, `slope_lately`, `slope_change`

### Returns

Regression coefficients and the share of return variation the model explains.

## See also

[statsmodels.regression.linear_model.OLS](https://www.statsmodels.org/stable/generated/statsmodels.regression.linear_model.OLS.html) · [statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html)

## In Python

```python
slopes_over_time(values: FloatArray, beside: FloatArray) -> SlopesOverTime
newey_west_lag(count: int) -> int
```

## Sources

- [Newey, West (1987). A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix. Econometrica.](https://doi.org/10.2307/1913610)
- [Newey, West (1994). Automatic Lag Selection in Covariance Matrix Estimation. The Review of Economic Studies.](https://doi.org/10.2307/2297912)
