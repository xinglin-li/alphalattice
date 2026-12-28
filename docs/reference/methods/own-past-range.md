# One-day return range from historical returns

How far might the price move by the next close?

## In AlphaLattice

- [analyze foretell](../commands/analyze-foretell.md) — `low`, `high`, `low_price`, `high_price` (For the next session.)

## The calculation

Divide each of the last 252 daily log returns by the volatility known at the previous close. Take the 10% and 90% quantiles, multiply each by current volatility and convert the bounds to simple returns.

```python
_range(came: 'Array', sessions: 'int') -> 'tuple[float, float, float] | None'
```

## Returns

An estimated range for the next session’s return.

## Notes and limits

The distribution of volatility-adjusted daily returns is stable over the year.

The volatility estimate starts with 63 daily returns. The bounds use 252 subsequent returns.

**Next-session variance**

$$
\sigma_{t+1}^2 = \lambda \sigma_t^2 + (1 - \lambda) r_t^2
$$

λ = 0.94 is the decay factor and rₜ is the log return on day t.

Scheduled events such as quarterly earnings announcements can affect the range.

The result notes that the estimate does not account for scheduled events.

Check the earnings calendar alongside the range.

The published method simulates entire paths. AlphaLattice uses the two quantiles of the daily distribution.

[Barone-Adesi, Giannopoulos, Vosper (1999). VaR without correlations for portfolios of derivative securities. Journal of Futures Markets. https://doi.org/10.1002/(sici)1096-9934(199908)19:5<583::aid-fut5>3.0.co;2-s: VaR without correlations for portfolios of derivative securities](https://doi.org/10.1002/(sici)1096-9934(199908)19:5<583::aid-fut5>3.0.co;2-s)

## See also

[Exponentially weighted volatility (EWMA)](ewma-volatility.md)
