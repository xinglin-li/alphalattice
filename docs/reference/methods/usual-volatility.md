# Recent volatility relative to its history

Is recent volatility higher than usual?

A volatility of 45% is wild for a utility and ordinary for a young technology stock. This sets the last month against the stock's own earlier months.

Take a stock whose volatility over the last month was 45%, against a median of 30%. Of its 100 earlier months, 88 were calmer.

Let $\hat\sigma_0$ be the volatility of the last month and $K$ the number of months before it. Its place among them is:

$$
\pi = \frac{\#\{ k : \hat\sigma_k < \hat\sigma_0 \}}{K} \qquad \pi = \frac{88}{100} = 88\%
$$

It moved 1.5 times as much as in its median month, and more than in 88% of them.

## How to read the result

A high place means that something has changed lately, not in which direction the price will go. Calm months tend to follow calm ones, and wild ones wild. For a company that has changed its business, its early years are a poor guide.

## In the example

In the [example workspace](../../ask/performance.md), Nvidia's volatility over the last 21 trading days was 69.5%. That is 1.76 times its median of 39.4%, and more than in 88% of earlier periods.

## The calculation

The volatility of the last 21 trading days is set against that of every earlier stretch of the same length. The median and the quartiles of those stretches are given too.

**Place of the latest month**

The history is cut into stretches of 21 days that do not overlap. $s_k$ is the sample standard deviation of daily returns in stretch $k$, and $\hat\sigma_k$ its volatility, with $A$ = 252 trading days in a year. $k = 0$ is the latest stretch, set against the $K$ before it. $\pi$ is the share of them that were calmer, equal ones counting half.

$$
\hat\sigma_k = \sqrt{A}\, s_k, \qquad \pi = \frac{1}{K} \sum_{k=1}^{K} \left( \mathbf{1}\{\hat\sigma_k < \hat\sigma_0\} + \tfrac{1}{2}\, \mathbf{1}\{\hat\sigma_k = \hat\sigma_0\} \right)
$$

### Methods it uses

- [Annualized volatility](annualized-volatility.md): How much do daily returns vary, expressed on an annual basis?

## Notes and limits

Earlier months represent typical volatility.

The comparison requires at least 20 earlier blocks with prices for every session.

A change in the company’s business or a short history can make earlier months less informative. Check how many complete blocks the comparison uses. Compare the stock’s volatility with its sector’s.

Each block is compared with the stock’s own history.

## In AlphaLattice

- [analyze look](../commands/analyze-look.md) — `last_day_in_swings`, `volatility_21_sessions`, `usual_volatility_21_sessions`, `volatility_21_sessions_q25`, `volatility_21_sessions_q75`, `volatility_21_sessions_ratio`, `volatility_21_sessions_percentile`

### Returns

Recent volatility relative to the stock’s historical range.

## See also

[scipy.stats.percentileofscore](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.percentileofscore.html)
