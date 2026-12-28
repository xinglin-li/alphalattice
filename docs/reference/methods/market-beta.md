# Portfolio beta relative to the index

How sensitive is the portfolio to index movements?

Beta tells you how much a portfolio usually moves when the index moves by 1%. At 1 it moves with the index, below 1 it moves less, and above 1 it moves more.

Take a portfolio with half its money in cash. On four days the index moved 1%, -2%, 1.5% and -0.5%, and the portfolio 0.6%, -1.1%, 0.8% and -0.2%:

<svg viewBox="0 0 360 168" aria-hidden="true"><path class="axis" d="M8 84H352M180.0 10V158"/><path class="mark" d="M8.0 147.1L352.0 18.4"/><circle cx="251.7" cy="54.6" r="4.5"/><circle cx="36.7" cy="138.0" r="4.5"/><circle cx="287.5" cy="44.8" r="4.5"/><circle cx="144.2" cy="93.8" r="4.5"/><path class="two" d="M180.0 82.8H251.7"/><path class="one" d="M251.7 82.8V56.0"/></svg>**<ul><li class="one">The portfolio&#x27;s move along the line: 0.55%</li><li class="two">The index&#x27;s move: 1%</li><li class="mark">Line fitted to the four days, each a dot</li></ul>**
Let $\one{S_{pm}}$ be the sum of the products of both returns, each less its mean, and $\two{S_{mm}}$ the same sum for the index alone. Beta is the slope of the line:

$$
\hat\beta = \frac{\one{S_{pm}}}{\two{S_{mm}}} \qquad \hat\beta = \frac{\one{4.1}}{\two{7.5}} = 0.55
$$

Four days are too few to rely on. AlphaLattice uses the last year.

## How to read the result

A high beta means that market falls hit harder. A low beta does not mean low risk: a portfolio can swing for reasons of its own. It misleads when the holdings have changed a great deal within the year.

## In the English example

In the example workspace, the portfolio's beta to the S&P 500 is 0.97.

## The calculation

The slope of the line that best fits the portfolio's daily returns against the index's, over the last 252 trading days.

**Sample covariance and variance**

$r_{p,t}$ and $r_{m,t}$ are the simple returns of the portfolio and of the index on day $t$, and $\bar r_p$ and $\bar r_m$ their means. $n$ counts the days of the last 252 on which the portfolio has a price. $s_{pm}$ is the sample covariance, and $s_m$ the index's sample standard deviation.

$$
s_{pm} = \frac{1}{n - 1} \sum_{t=1}^{n} (r_{p,t} - \bar r_p)(r_{m,t} - \bar r_m), \qquad s_m^2 = \frac{1}{n - 1} \sum_{t=1}^{n} (r_{m,t} - \bar r_m)^2 \tag{1}
$$

**Beta**

$\hat\beta$ is the least-squares slope of the portfolio's return on the index's. It is the estimate of beta in the capital asset pricing model of Sharpe (1964), with raw returns in place of returns above cash. Source: [Sharpe (1964)](https://doi.org/10.1111/j.1540-6261.1964.tb02865.x).

$$
\hat\beta = \frac{s_{pm}}{s_m^2} \tag{2}
$$

## Notes and limits

The calculation applies today’s holdings to the past year.

More than 21 trading sessions with prices are required.

A recent change in investment style can limit the comparison. Check for large shifts in sector weights. Check sector contributions in the risk model.

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `beside_index` (Where the holdings' prices are held.)

### Returns

The estimated change in portfolio return for a one percentage point change in index return.

## In Python

Compare four days of index returns with returns on a portfolio that holds half its value in cash.

```python
import numpy as np

index = np.array([1.0, -2.0, 1.5, -0.5])
book = np.array([0.6, -1.1, 0.8, -0.2])
both = np.cov(book, index)
print(f"{both[0, 1] / both[1, 1]:.2f}")
```

```text
0.55
```

```python
beside_index(prices: PriceHistory, ours: Array) -> dict[str, object]
beta(returns: FloatArray, benchmark: FloatArray) -> float | None
```

The estimated beta is 0.55. A 1% move in the index corresponds to a move of about 0.55% in the portfolio.

## Sources

- [Sharpe (1964). Capital Asset Prices: A Theory of Market Equilibrium under Conditions of Risk. The Journal of Finance.](https://doi.org/10.1111/j.1540-6261.1964.tb02865.x)
