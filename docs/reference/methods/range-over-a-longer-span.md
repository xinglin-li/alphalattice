# Return ranges over longer horizons

How far might the price move over a week or a month?

## In AlphaLattice

- [analyze foretell](../commands/analyze-foretell.md) — `low`, `high`, `low_price`, `high_price` (For a span of several sessions.)

## The calculation

Scale volatility by the square root of the number of sessions. Weight each historical quantile by the reciprocal of that square root and assign the remaining weight to the corresponding normal quantile.

```python
_ends(moves: 'Array', sessions: 'int') -> 'Array'
```

## Returns

An estimated return range for a week or a month.

## Notes and limits

Daily returns are approximately independent after adjusting for volatility.

The data requirements match those for the one-day range.

**Range endpoint over h sessions**

$$
q_h = \frac{1}{\sqrt{h}}\, q_{\mathrm{own}} + \left(1 - \frac{1}{\sqrt{h}}\right) q_{\mathrm{normal}}
$$

Each q is a quantile in units of volatility, drawn from historical returns or the normal distribution.

A trend or decline can persist for weeks.

Observed coverage falls well below the target.

Use a one-day range and update it daily.

Sums of daily returns tend toward a normal distribution. AlphaLattice specifies the weighting rule.

## See also

[One-day return range from historical returns](own-past-range.md) · [scipy.stats.norm](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.norm.html)
