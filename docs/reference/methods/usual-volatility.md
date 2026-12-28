# Recent volatility relative to its history

Is recent volatility higher than usual?

## In AlphaLattice

- [analyze look](../commands/analyze-look.md) — `volatility_21_sessions`, `usual_volatility_21_sessions`, `volatility_21_sessions_q25`, `volatility_21_sessions_q75`, `volatility_21_sessions_ratio`, `volatility_21_sessions_percentile`

## The calculation

Compare volatility over the latest 21 sessions with earlier nonoverlapping blocks of 21 sessions. Report the historical median and quartiles, and the ratio of recent volatility to the median when the median is positive. Report a percentile only if enough blocks fall on either side of the recent value.

```python
_relative_volatility(came: 'Array', days: 'NDArray[np.datetime64]') -> 'tuple[dict[str, Figure], dict[str, Any]]'
```

## Returns

Recent volatility relative to the stock’s historical range.

## Notes and limits

Earlier months represent typical volatility.

The comparison requires at least 20 earlier blocks with prices for every session.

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

A change in the company’s business or a short history can make earlier months less informative.

Check how many complete blocks the comparison uses.

Compare the stock’s volatility with its sector’s.

Each block is compared with the stock’s own history.

## See also

[Annualized volatility](annualized-volatility.md) · [scipy.stats.percentileofscore](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.percentileofscore.html)
