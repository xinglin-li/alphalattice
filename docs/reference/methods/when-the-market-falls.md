# Average return on the market’s worst days

How did the asset perform on the market’s worst days?

A stock can look calm for years and still fall hard on the days that matter. This takes only the days on which the market did worst, and shows what the stock did on them.

Take the five worst days of the market in a sample of a hundred. On them a stock moved -3%, -1%, -2%, 0.5% and -1.5%.

Let $r_{(j)}$ be the stock's return on the $j$-th worst day of the market and $K$ the number of days. The mean is:

$$
\bar r_K = \frac{1}{K} \sum_{j=1}^{K} r_{(j)} \qquad \bar r_K = \frac{-3 - 1 - 2 + 0.5 - 1.5}{5}\% = -1.4\%
$$

The standard error is 0.6 points, so five days give only a rough idea.

## How to read the result

Compare it with the market's own mean on the same days. A stock that falls less gives some protection. A calm sample has mild worst days, and says little about a crash.

## In the English example

In the [example workspace](../../ask/moves-with.md), ExxonMobil returned 0.1% on average on the 13 worst days of the S&P 500, which itself lost 2.3%.

## The calculation

The asset's return is averaged over the days on which the market did worst, one day in 20.

**Mean on the market's worst days**

The $n$ days are put in order by the return of the market, the worst first, and $r_{(j)}$ is the return of the asset on day $j$ of that order. $K$ is the number of days taken: the share $u$, one in 20, rounded up, and at least $K_0$ = 5. $s_K$ is the sample standard deviation over those days and $\widehat{\mathrm{se}}(\bar r_K)$ the standard error of the mean.

$$
K = \max\left\{ \lceil u\, n \rceil,\ K_0 \right\}, \qquad \bar r_K = \frac{1}{K} \sum_{j=1}^{K} r_{(j)}, \qquad \widehat{\mathrm{se}}(\bar r_K) = \frac{s_K}{\sqrt{K}}
$$

## Notes and limits

Future declines resemble the declines in this sample.

Both series need returns for at least 60 common sessions.

The sample may contain few large declines. Check the number of sessions and the standard error. Repeat the calculation with an earlier start date.

This is an average over selected sessions. No specific paper is cited.

## In AlphaLattice

- [analyze relate](../commands/analyze-relate.md) — `on_its_worst_days`, `its_worst_days` (Beside SPY.)

### Returns

The asset’s average return on the days with the lowest market returns.
