# Annualized volatility

How much do daily returns vary, expressed on an annual basis?

Volatility tells you how far returns move around their average. It is stated for a year, so that it can stand beside a yearly return. A higher figure means larger moves, up and down alike.

Take five days with returns of 1%, -2%, 1.5%, -0.5% and 0.8%. Most of them fall inside the band:

<svg viewBox="0 0 360 152" aria-hidden="true"><rect class="two band" x="1" y="28.5" width="358" height="74.6" rx="3"/><rect class="one" x="27.6" y="43.6" width="26.4" height="26.4" rx="3"/><text x="40.8" y="146">+1.0%</text><rect class="one" x="97.2" y="70.0" width="26.4" height="52.7" rx="3"/><text x="110.4" y="146">-2.0%</text><rect class="one" x="166.8" y="30.5" width="26.4" height="39.5" rx="3"/><text x="180.0" y="146">+1.5%</text><rect class="one" x="236.4" y="70.0" width="26.4" height="13.2" rx="3"/><text x="249.6" y="146">-0.5%</text><rect class="one" x="306.0" y="48.9" width="26.4" height="21.1" rx="3"/><text x="319.2" y="146">+0.8%</text><path class="mark" d="M1 65.8H359"/></svg>**<ul><li class="one">Daily return</li><li class="two">One standard deviation to each side: 1.42%</li><li class="mark">Mean: 0.16%</li></ul>**
Let $\two{s}$ be the standard deviation of the daily returns and $A$ = 252 the trading days in a year. The annualized volatility is:

$$
\hat\sigma = \sqrt{A}\,\two{s} \qquad \hat\sigma = \sqrt{252} \times \two{1.42\%} = 22.5\%
$$

Five days are too few to rely on. They only show how the figure is worked out.

## How to read the result

Compare it with the volatility of the index over the same days. It misleads after a calm stretch, since calm periods end, and it does not tell a steady climb with one crash from an even path. Look at the maximum drawdown as well.

## In the English example

In the [first study](../../examples/momentum-trials.md), the best version had a volatility of 27.1% a year, against 19.0% for its list.

## The calculation

The standard deviation of daily returns, scaled to a year. An answer uses the latest 252 trading days, and a strategy test uses its whole period.

**Standard deviation of daily returns**

$r_t$ is the simple return on day $t$ and $n$ the number of returns. $\bar r$ is their mean and $s$ their sample standard deviation, whose divisor $n - 1$ allows for the estimated mean.

$$
\bar r = \frac{1}{n} \sum_{t=1}^{n} r_t, \qquad s^2 = \frac{1}{n - 1} \sum_{t=1}^{n} (r_t - \bar r)^2 \tag{1}
$$

**Annualized volatility**

$\hat\sigma$ is the annualized volatility and $A$ = 252 the trading days in a year. The square root holds when the returns of different days are uncorrelated and equally variable.

$$
\hat\sigma = \sqrt{A}\, s \tag{2}
$$

**Standard error of the volatility**

$\widehat{\mathrm{se}}(\hat\sigma)$ is the large-sample standard error of the volatility, reported for the last $n$ = 252 returns. $\hat\kappa$ is their sample kurtosis, which is $3$ for a normal distribution. The more often returns are extreme, the larger $\hat\kappa$ and the less certain the volatility.

$$
\widehat{\mathrm{se}}(\hat\sigma) = \frac{\hat\sigma}{2} \sqrt{\frac{\hat\kappa - 1}{n}}, \qquad \hat\kappa = \frac{\frac{1}{n} \sum_{t=1}^{n} (r_t - \bar r)^4}{\left(\frac{1}{n} \sum_{t=1}^{n} (r_t - \bar r)^2\right)^2} \tag{3}
$$

## Notes and limits

Using the estimate for the coming year assumes that the past year is representative.

The trailing-year estimate requires 252 consecutive trading sessions.

A calm year can understate subsequent volatility. For returns drawn from Student’s t distribution with six degrees of freedom, the estimated standard error was about 8% too small in simulations. Heavier tails led to larger underestimates. Volatility over the latest month ranks high relative to earlier months. Check the latest month’s volatility percentile alongside the annual figure.

This is the textbook measure with its large-sample standard error. No specific paper is cited.

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `beside_index` (The index's own.)
- [analyze compare](../commands/analyze-compare.md) — `volatility_annualized`
- [analyze look](../commands/analyze-look.md) — `volatility_annualized`
- [strategy judge](../commands/strategy-judge.md) — `strategy`, `held_list`

### Returns

The standard deviation of daily returns, expressed as an annual rate.

## See also

[scipy.stats.kurtosis](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.kurtosis.html)

## In Python

The five daily returns are 1%, -2%, 1.5%, -0.5% and 0.8%.

```python
import numpy as np

daily = np.array([1, -2, 1.5, -0.5, 0.8]) / 100
year = 252
print(f"{daily.std(ddof=1):.2%}")
print(f"{daily.std(ddof=1) * np.sqrt(year):.1%}")
```

```text
1.42%
22.5%
```

```python
annualized_volatility(simple_returns: FloatArray, deviation: float | None = None) -> float
swings_error(swing: float, came: Array) -> float | None
```

Daily volatility is 1.42%, or 22.5% annualized. Five days are too few to base a decision on.
