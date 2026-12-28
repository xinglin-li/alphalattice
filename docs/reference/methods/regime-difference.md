# Test for differences across market regimes

Does the signal’s performance depend on the market regime?

A signal may work only when markets are rising, or only when they are calm. This test compares its return spread in one state of the market with the spread in the other.

Take a signal whose highest group led the lowest by 0.6% a month in rising markets and by 0.1% in falling ones. The standard error of the difference is 0.3 points.

Let $\bar d_1$ and $\bar d_0$ be the mean spreads in the two states, and $\hat\beta$ their difference. The t value is:

$$
T = \frac{\hat\beta}{\widehat{\mathrm{se}}(\hat\beta)} = \frac{\bar d_1 - \bar d_0}{\widehat{\mathrm{se}}(\hat\beta)} \qquad T = \frac{0.6 - 0.1}{0.3} = 1.67
$$

Over ten years the threshold is 1.97. The signal did better in rising markets, but the difference may be chance.

## How to read the result

A significant difference means the signal depends on the state of the market. If it is not significant, do not switch the signal on and off by the market. Rising and falling markets come in long stretches, so even ten years may hold only a few of each.

## The calculation

The daily spread between the groups is regressed on whether the regime held. The standard error allows for days that are related.

**Difference between the regimes**

$d_t$ is the return spread between the highest and the lowest group on day $t$. $S_t$ is $1$ when the regime holds at that day's close and $0$ when it does not. The slope $\hat\beta$ is the mean spread in the regime, $\bar d_1$, less the mean outside it, $\bar d_0$. $\mu$ is the intercept and $e_t$ the error.

$$
d_t = \mu + \beta S_t + e_t, \qquad \hat\beta = \bar d_1 - \bar d_0 \tag{1}
$$

**Newey–West variance**

$X$ has the rows $x_t = (1, S_t)$ of the $n$ days with a spread, and $\hat e_t$ are the residuals of (1), zero on a day without one. $\hat\Omega$ adds up products of residuals $j$ days apart, up to $q$. $q$ is at least 21, and more for long holding periods. $\hat C$ is the covariance matrix of the two coefficients. Source: [Newey, West (1987)](https://doi.org/10.2307/1913610).

$$
\hat\Omega = \sum_{j=-q}^{q} \Big( 1 - \tfrac{|j|}{q+1} \Big) \sum_t \hat e_t\, \hat e_{t-j}\, x_t x_{t-j}^{\top}, \qquad \hat C = \frac{n}{n-2}\, (X^{\top} X)^{-1}\, \hat\Omega\, (X^{\top} X)^{-1} \tag{2}
$$

**Hypotheses**

The null hypothesis $H_0$ says that the spread is the same in both regimes, so that the slope $\beta$ is zero. The alternative $H_1$ says that it differs.

$$
H_0:\ \beta = 0, \qquad H_1:\ \beta \ne 0 \tag{3}
$$

**Rule of rejection**

$\widehat{\mathrm{se}}(\hat\beta)$, the standard error, is the root of the last entry on the diagonal of $\hat C$. Reject $H_0$ when the test statistic $T$ is further from zero than the threshold $c_{2m}$ for $m$ tests, each read in both directions.

$$
T = \frac{\hat\beta}{\widehat{\mathrm{se}}(\hat\beta)}, \qquad |T| > c_{2m} \tag{4}
$$

### Methods it uses

- [Return spreads by score group](sorted-groups.md): How did high-scoring stocks perform relative to low-scoring stocks?
- [Threshold for multiple tests (Šidák)](bar-for-tries.md): After several tries, is the best result still statistically significant?

## Notes and limits

The regime was known at the close on each date.

At least 30 months are required. Both regimes must span enough months and separate periods.

A regime may occur in only one or two separate periods. Check the number of distinct periods in each regime. Report the result as inconclusive.

## In AlphaLattice

- [analyze table](../commands/analyze-table.md) — `found` (In a test of two states of the market.)

### Returns

The difference between the two regimes’ mean return spreads.

## See also

[statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html)

## In Python

```python
regimes(found: Table, sort: Sorted, when: str) -> Told
```

## Sources

- [Newey, West (1987). A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix. Econometrica.](https://doi.org/10.2307/1913610)
