# Newey–West test of a mean with overlapping returns

Is the mean significant when return windows overlap?

If each day's figure looks a month ahead, today's and tomorrow's share almost the same month. A hundred such days hold far less than a hundred separate pieces of evidence. This test allows for that, and then asks whether the mean differs from zero.

Take a daily figure with a mean of 0.02. Counting the days as unrelated, its standard error is 0.01. Because the months overlap, the variance of the mean is really 4 times as large.

Let $\bar x$ be the mean and $\widehat{\mathrm{se}}(\bar x)$ its standard error, overlap included. The t value is:

$$
T = \frac{\bar x}{\widehat{\mathrm{se}}(\bar x)} \qquad T = \frac{0.02}{0.01 \times \sqrt{4}} = 1.0
$$

Without the correction, the t value would be 2.0, and the result would look significant.

## How to read the result

The further the t value is from zero, the harder the mean is to put down to chance. The longer the returns look ahead, the fewer separate periods the sample holds, and with few of them the test still passes too often.

## In the English example

In the example workspace, the strongest of 53 factors for the next month's return had a t value of 2.71, against a threshold of 3.71.

## The calculation

The mean divided by a standard error that allows for returns whose days overlap.

**Newey–West standard error**

$x_t$ is the daily figure tested, such as a rank correlation, and $\bar x$ its mean over $n$ days. $\hat\gamma_j$ is the covariance of values $j$ days apart, up to $q$ days. $\widehat{\mathrm{se}}(\bar x)$ is the standard error of the mean; the weights fall in a straight line, so that the variance cannot be negative. Source: [Newey, West (1987)](https://doi.org/10.2307/1913610).

$$
\hat\gamma_j = \frac{1}{n} \sum_{t=j+1}^{n} (x_t - \bar x)(x_{t-j} - \bar x), \qquad \widehat{\mathrm{se}}(\bar x) = \sqrt{\frac{1}{n} \Big( \hat\gamma_0 + 2 \sum_{j=1}^{q} \big( 1 - \tfrac{j}{q+1} \big) \hat\gamma_j \Big)} \tag{1}
$$

**Lag**

$h$ is the number of days each return covers. Neighboring returns share days, so the lag $q$ is at least $h - 1$. $q_n$ is the rule of Newey and West (1994) for a sample of $n$ days. Source: [Newey, West (1994)](https://doi.org/10.2307/2297912).

$$
q = \min\left\{ n - 1,\ \max\{ h - 1,\ q_n \} \right\}, \qquad q_n = \left\lfloor 4 \left( \tfrac{n}{100} \right)^{2/9} \right\rfloor \tag{2}
$$

**Hypotheses**

The null hypothesis $H_0$ says that the expected value of $x_t$ is zero, and the alternative $H_1$ that it is not.

$$
H_0:\ \mathbb{E}[x_t] = 0, \qquad H_1:\ \mathbb{E}[x_t] \ne 0 \tag{3}
$$

**Statistic and p-value**

$T$ is the test statistic, with the standard error of (1). Under $H_0$ it is close to a standard normal in a large sample, with distribution function $\Phi$. $p$ is the probability of a value at least as far from zero.

$$
T = \frac{\bar x}{\widehat{\mathrm{se}}(\bar x)}, \qquad p = 2\, \big( 1 - \Phi(|T|) \big) \tag{4}
$$

## Notes and limits

The sample contains many trading days.

Use the observations in the walk-forward test.

With long holding periods, 12 of 100 samples with no effect still produced false positives. Check whether the holding period extends beyond a few sessions. Use a higher critical value or a block standard error.

## In AlphaLattice

- `study summary` — `result`
- `study verify` — `result`
- `trial run` — `comparison`
- `trial show` — `comparison`

### Returns

Whether the average rank correlation or the average return spread between the top and bottom groups differs significantly from zero.

## See also

[statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html)

## In Python

```python
newey_west_mean_test(values: FloatArray, *, minimum_lag: int = 0) -> NeweyWestResult
```

## Sources

- [Newey, West (1987). A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix. Econometrica.](https://doi.org/10.2307/1913610)
- [Newey, West (1994). Automatic Lag Selection in Covariance Matrix Estimation. The Review of Economic Studies.](https://doi.org/10.2307/2297912)
