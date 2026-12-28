# Worst days and months

How frequent were large daily losses, and how severe were the worst months?

Volatility averages over all days. This page looks only at the bad ones: how often did it lose 5% or more in a day, and how bad were its worst months?

Take a stock with four years of prices. It lost 5% or more on 8 of 1000 days. Of its 48 whole months, the worst three returned -18%, -11% and -9%.

Let $N$ be the number of such days among $n$, and $\bar R$ the mean of the worst $K$ months, one in twenty rounded up. Then:

$$
\hat p = \frac{N}{n} \qquad \hat p = \frac{8}{1000} = 0.8\% \qquad \bar R = \frac{-18\% -11\% -9\%}{3} = -12.7\%
$$

The standard error of the share is 0.3 points, so a rate twice as high would be no surprise over another four years.

## How to read the result

The worst month tells you what has already happened, and is no limit to what may come. A stock with few years of prices may simply not have met a bad month yet, so check how many months were counted.

## The calculation

The days that returned -5% or less are counted. The whole months are ranked by return, and the worst of them averaged.

**Days of a large fall**

$r_t$ is the simple return on day $t$, out of $n$ days, and $N$ counts the days on which it was $-u$ = -5% or lower. $\hat p$ is their share, and $\widehat{\mathrm{se}}(\hat p)$ its standard error if the days are independent. Large falls come close together, so the true error is larger.

$$
N = \sum_{t=1}^{n} \mathbf{1}\{ r_t \le -u \}, \qquad \hat p = \frac{N}{n}, \qquad \widehat{\mathrm{se}}(\hat p) = \sqrt{\frac{\hat p\,(1 - \hat p)}{n}} \tag{1}
$$

**Mean of the worst months**

$R_{(1)} \le \dots \le R_{(M)}$ are the returns of the $M$ whole months, from the worst up. $\bar R$ is the mean of the worst $K$, one in $G$ = 20, rounded up. $R_{(1)}$ is the worst month itself.

$$
\bar R = \frac{1}{K} \sum_{j=1}^{K} R_{(j)}, \qquad K = \left\lceil \frac{M}{G} \right\rceil \tag{2}
$$

## Notes and limits

Future declines resemble those in the sample.

The monthly figures require at least 20 complete months.

Even ten years of data contain few extreme months. Check how many months enter the average. Review the portfolio’s historical decline scenarios in the risk analysis.

These figures describe observed losses. They do not predict losses beyond a threshold.

## In AlphaLattice

- [analyze look](../commands/analyze-look.md) — `falls_of_5pct`, `share_of_falls_of_5pct`, `worst_month`, `mean_of_worst_months`

### Returns

The frequency of large daily losses and the returns in the worst months.
