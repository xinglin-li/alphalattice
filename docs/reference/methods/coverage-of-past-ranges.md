# Historical coverage of forecast ranges

How often did returns fall within the forecast range?

A range that claims to hold eight times in ten can be checked: go back, work it out with what was known then, and count how often it held.

Take a stock with 50 past weeks. The range was meant to hold in 80% of them, and the price ended inside it in 41.

Let $K$ be the number of periods. The share that held is:

$$
\hat p = \frac{\text{held}}{K} \qquad \hat p = \frac{41}{50} = 82\%
$$

About 40 were due, so the method did well for this stock.

## How to read the result

A share far below the aim means that the ranges were too narrow. Far above it, they were too wide to be of use. With few periods, such as months, a single one moves the share by several points.

## In the English example

In the [example workspace](../../ask/range.md), Apple's weekly ranges held in 345 of 439 past weeks, or 79%.

## The calculation

The range is worked out as it would have been at the start of each past period, over at most 2,520 trading days, and compared with what came. Ranges you were really given are checked separately as they fall due.

**Share of ranges that held**

The past is cut into $K$ spans that do not overlap. $B_k^{-}$ and $B_k^{+}$ are the ends of the range worked out before span $k$ began, from earlier days alone, and $R_k$ is the return that came. $\hat p$ is the share of spans whose return lay inside.

$$
\hat p = \frac{1}{K} \sum_{k=1}^{K} \mathbf{1}\{ B_k^{-} \le R_k \le B_k^{+} \}
$$

## Notes and limits

The backtest years are representative of future conditions.

The backtest requires at least 10 eligible periods.

With few monthly observations, one outcome can move coverage by several percentage points. Check the sample size and standard error. Compare coverage for one-day ranges.

This is an observed frequency. It carries no statistical verdict.

## In AlphaLattice

- [analyze foretell](../commands/analyze-foretell.md) — `held_before`, `held_since` (Once earlier ranges have ended.)

### Returns

The proportion of ranges that contained the realized return.
