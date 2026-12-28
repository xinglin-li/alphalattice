# Sharpe ratio

How much return did the strategy earn per unit of volatility?

## In AlphaLattice

- [strategy judge](../commands/strategy-judge.md) — `strategy`, `held_list`

## The calculation

Divide the mean daily return by the sample standard deviation of daily returns. Multiply by the square root of the number of trading sessions per year. Cash earns zero, so the calculation deducts no risk-free rate.

```python
sharpe_ratio(simple_returns: 'FloatArray', deviation: 'float | None' = None) -> 'float | None'
```

## Returns

Annualized return per unit of volatility.

## Notes and limits

Gains and losses of the same size count equally toward volatility.

At least two daily returns with some variation.

**Annualized Sharpe ratio**

$$
S = \sqrt{N}\, \frac{\bar{r}}{s}
$$

r̄ is the mean daily return, s is its sample standard deviation and N is the number of sessions per year.

A strategy exposed to rare, severe losses may have a high ratio until a loss occurs.

Check whether the maximum drawdown is large relative to volatility.

Check the lead over the same list and its standard error.

[Sharpe (1994). The Sharpe Ratio. The Journal of Portfolio Management. https://doi.org/10.3905/jpm.1994.409501: The Sharpe Ratio](https://doi.org/10.3905/jpm.1994.409501)

## Examples

The strategy’s mean daily return is 0.05% and its daily volatility is 1%. Assume 252 trading sessions per year.

```python docs-example
import math

mean, spread = 0.0005, 0.01
print(f"{mean / spread * math.sqrt(252):.2f}")
```

```text
0.79
```

The annualized Sharpe ratio is 0.79.
