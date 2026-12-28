# Annualized volatility

How much do daily returns vary, expressed on an annual basis?

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `beside_index` (The index's own.)
- [analyze compare](../commands/analyze-compare.md) — `volatility_annualized`
- [analyze look](../commands/analyze-look.md) — `volatility_annualized`
- [strategy judge](../commands/strategy-judge.md) — `strategy`, `held_list`

## The calculation

Use the latest 252 trading sessions, or the full backtest period for a strategy test. Multiply the sample standard deviation of daily returns by the square root of the number of trading sessions in a year. When reported, the standard error reflects the fourth moment of returns. Extreme daily returns increase the estimate’s uncertainty.

```python
annualized_volatility(simple_returns: 'FloatArray', deviation: 'float | None' = None) -> 'float'
swings_error(swing: 'float', came: 'Array') -> 'float | None'
```

## Returns

The standard deviation of daily returns, expressed as an annual rate.

## Notes and limits

Using the estimate for the coming year assumes that the past year is representative.

The trailing-year estimate requires 252 consecutive trading sessions.

**Annualized volatility**

$$
\sigma = \sqrt{N}\, s
$$

s is the sample standard deviation of daily returns. N is the number of trading sessions in a year.

**Standard error of annualized volatility**

$$
\mathrm{se}(\sigma) = \frac{\sigma}{2} \sqrt{\frac{\kappa - 1}{n}}
$$

κ is the kurtosis of daily returns, the fourth central moment divided by the squared variance. It equals three for a normal distribution. n is the number of daily returns.

A calm year can understate subsequent volatility. For returns drawn from Student’s t distribution with six degrees of freedom, the estimated standard error was about 8% too small in simulations. Heavier tails led to larger underestimates.

Volatility over the latest month ranks high relative to earlier months.

Check the latest month’s volatility percentile alongside the annual figure.

This is the textbook measure with its large-sample standard error. No specific paper is cited.

## See also

[scipy.stats.kurtosis](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.kurtosis.html)

## Examples

The five daily returns are 1%, -2%, 1.5%, -0.5% and 0.8%.

```python docs-example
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

Daily volatility is 1.42%, or 22.5% annualized. Five days are too few to base a decision on.
