# Sharpe ratio

How much return did the strategy earn per unit of volatility?

The Sharpe ratio is the return earned for each unit of volatility. It lets you compare a calm strategy with a restless one: a higher return is worth more only if it does not come with proportionally larger swings.

Take a strategy that earns 0.05% a day on average, with a daily standard deviation of 1%. Over a year, that comes to:

<svg viewBox="0 0 360 74" aria-hidden="true"><rect class="one" x="1" y="4" width="230.2" height="26" rx="3"/><text class="end" x="239.2" y="22">12.6%</text><rect class="two" x="1" y="40" width="290.0" height="26" rx="3"/><text class="end" x="299.0" y="58">15.9%</text></svg>**<ul><li class="one">Mean return over a year</li><li class="two">Volatility over a year</li></ul>**
Let $\one{A\bar r}$ be the mean return over a year and $\two{\sqrt{A}\,s}$ the volatility over a year. The Sharpe ratio is:

$$
\hat S = \frac{\one{A\bar r}}{\two{\sqrt{A}\,s}} \qquad \hat S = \frac{\one{12.6\%}}{\two{15.9\%}} = 0.79
$$

Each point of volatility was paid with 0.79 points of return.

## How to read the result

Compare it with the index or the list over the same dates. Below zero, the strategy lost money. A high value misleads when large losses are rare and none has happened yet, or when the best of many versions is shown.

## In the English example

In the [first study](../../examples/momentum-trials.md), the best version had a Sharpe ratio of 0.91, against 0.87 for its list. It still failed its test.

## The calculation

The mean daily return divided by the standard deviation of daily returns, scaled to a year.

**Mean and standard deviation**

$r_t$ is the simple return on day $t$ after trading costs and $n$ the number of returns. $\bar r$ is their mean and $s$ their sample standard deviation.

$$
\bar r = \frac{1}{n} \sum_{t=1}^{n} r_t, \qquad s^2 = \frac{1}{n - 1} \sum_{t=1}^{n} (r_t - \bar r)^2 \tag{1}
$$

**Annualized Sharpe ratio**

$\hat S$ is the annualized Sharpe ratio and $A$ = 252 the trading days in a year. Sharpe (1994) uses the return above a benchmark, usually cash. Here cash is taken to earn nothing, so $r_t$ stands for that excess return. Source: [Sharpe (1994)](https://doi.org/10.3905/jpm.1994.409501).

$$
\hat S = \frac{A\, \bar r}{\sqrt{A}\, s} = \sqrt{A}\, \frac{\bar r}{s} \tag{2}
$$

## Notes and limits

Gains and losses of the same size count equally toward volatility.

At least two daily returns with some variation.

A strategy exposed to rare, severe losses may have a high ratio until a loss occurs. Check whether the maximum drawdown is large relative to volatility. Check the lead over the same list and its standard error.

## In AlphaLattice

- [strategy judge](../commands/strategy-judge.md) — `strategy`, `held_list`

### Returns

Annualized return per unit of volatility.

## In Python

The strategy’s mean daily return is 0.05% and its daily volatility is 1%. Assume 252 trading sessions per year.

```python
import math

mean, spread = 0.0005, 0.01
print(f"{mean / spread * math.sqrt(252):.2f}")
```

```text
0.79
```

```python
sharpe_ratio(simple_returns: FloatArray, deviation: float | None = None) -> float | None
```

The annualized Sharpe ratio is 0.79.

## Sources

- [Sharpe (1994). The Sharpe Ratio. The Journal of Portfolio Management.](https://doi.org/10.3905/jpm.1994.409501)
