# One-day return range from historical returns

How far might the price move by the next close?

This gives a range for tomorrow's return that should hold four days in five. It takes how much the stock moves now, and how its own past moves were spread around that.

Take a stock with a volatility of 1.5% a day at present. One past day in ten fell by more than 1.2 times the volatility of its time, and one in ten rose by more than 1.3 times.

Let $\hat\sigma$ be the volatility now and $\hat Q$ the two past multiples, negative for a fall. Each end of the range is:

$$
B = \exp(\hat\sigma\, \hat Q) - 1 \qquad e^{1.5\% \times (-1.2)} - 1 = -1.8\% \qquad e^{1.5\% \times 1.3} - 1 = 2.0\%
$$

## How to read the result

One day in five should fall outside, so a miss is no failure. The range says nothing about direction. It does not know the calendar: on the day a company reports, the real range is wider.

## The calculation

Past moves are divided by the volatility expected at the time. Their 10% and 90% quantiles are then multiplied by the volatility of today.

**Ends of the range**

$\ell_t$ is the log return on day $t$ and $\hat\sigma_t$ the volatility expected for that day from the days before. $\hat Q(u)$ is the quantile of the last 252 values of $x_t$. $B(u)$, taken at $u$ = 10% and 90%, gives the two ends for the next day as simple returns, with the volatility $\hat\sigma_{n+1}$ expected for it. Source: [Barone-Adesi, Giannopoulos, Vosper (1999)](https://doi.org/10.1002/(sici)1096-9934(199908)19:5<583::aid-fut5>3.0.co;2-s).

$$
x_t = \frac{\ell_t}{\hat\sigma_t}, \qquad B(u) = \exp\left( \hat\sigma_{n+1}\, \hat Q(u) \right) - 1
$$

### Methods it uses

- [Exponentially weighted volatility (EWMA)](ewma-volatility.md): What is the current estimate of daily volatility?

## Notes and limits

The distribution of volatility-adjusted daily returns is stable over the year.

The volatility estimate starts with 63 daily returns. The bounds use 252 subsequent returns.

Scheduled events such as quarterly earnings announcements can affect the range. The result notes that the estimate does not account for scheduled events. Check the earnings calendar alongside the range.

The published method simulates entire paths. AlphaLattice uses the two quantiles of the daily distribution.

## In AlphaLattice

- [analyze foretell](../commands/analyze-foretell.md) — `low`, `high`, `low_price`, `high_price` (For the next session.)

### Returns

An estimated range for the next session’s return.

## Sources

- [Barone-Adesi, Giannopoulos, Vosper (1999). VaR without correlations for portfolios of derivative securities. Journal of Futures Markets.](https://doi.org/10.1002/(sici)1096-9934(199908)19:5<583::aid-fut5>3.0.co;2-s)
