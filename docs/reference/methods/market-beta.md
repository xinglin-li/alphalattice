# Portfolio beta relative to the index

How sensitive is the portfolio to index movements?

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `beside_index` (Where the holdings' prices are held.)

## The calculation

Over the last 252 trading sessions, divide the covariance of daily portfolio and index returns by the variance of daily index returns. Cash earns zero.

```python
beside_index(prices: 'PriceHistory', ours: 'Array') -> 'dict[str, object]'
beta(returns: 'FloatArray', benchmark: 'FloatArray') -> 'float | None'
```

## Returns

The estimated change in portfolio return for a one percentage point change in index return.

## Notes and limits

The calculation applies today’s holdings to the past year.

More than 21 trading sessions with prices are required.

**Beta**

$$
\beta = \frac{\mathrm{cov}(r_p, r_m)}{\mathrm{var}(r_m)}
$$

Over the last 252 sessions, rₚ denotes the portfolio’s daily return and rₘ denotes the index’s daily return.

A recent change in investment style can limit the comparison.

Check for large shifts in sector weights.

Check sector contributions in the risk model.

[Sharpe (1964). Capital Asset Prices: A Theory of Market Equilibrium under Conditions of Risk. The Journal of Finance. https://doi.org/10.1111/j.1540-6261.1964.tb02865.x: Capital Asset Prices: A Theory of Market Equilibrium under Conditions of Risk](https://doi.org/10.1111/j.1540-6261.1964.tb02865.x)

## Examples

Compare four days of index returns with returns on a portfolio that holds half its value in cash.

```python docs-example
import numpy as np

index = np.array([1.0, -2.0, 1.5, -0.5])
book = np.array([0.6, -1.1, 0.8, -0.2])
both = np.cov(book, index)
print(f"{both[0, 1] / both[1, 1]:.2f}")
```

```text
0.55
```

The estimated beta is 0.55. A 1% move in the index corresponds to a move of about 0.55% in the portfolio.
