# Forecast range for daily traded value

How much might trade in the next session?

How much of this stock will change hands over the next days? The answer is a range, worked out from the level of trading now and how far past periods strayed from theirs.

Take a stock that trades about 200 million dollars a day at present. In the past, one period in ten came out 0.3 below its level or lower, and one in ten 0.4 above it or higher, in logarithms.

Let $G$ be the level now and $\hat Q$ the two past errors. Each end of the range is:

$$
B = G\, e^{\hat Q} \qquad 200 \times e^{-0.3} = 148 \qquad 200 \times e^{0.4} = 298
$$

## How to read the result

Use the lower end when you plan how fast to sell. Trading swells around company results and index changes and thins out around holidays, and the range does not know when those come.

## The calculation

The level of the traded value is a fading average of its logarithm. The range comes from how far past periods strayed from that level.

**Level and past errors**

$Q_t$ is the value traded on day $t$ and $g_t$ the level of its logarithm expected before that day, with $\lambda$ = 0.94. $e_t$ is how far the mean of $h$ days, $j$ counting them, came from that level.

$$
g_{t+1} = \lambda\, g_t + (1 - \lambda) \log Q_t, \qquad e_t = \log\Big( \frac{1}{h} \sum_{j=0}^{h-1} Q_{t+j} \Big) - g_t \tag{1}
$$

**Ends of the range**

$\hat Q_e(u)$ is the quantile of the last 252 errors of (1), $n$ the number of days seen and $g_{n+1}$ the level expected now. $B(u)$ at 10% and 90% gives the two ends, and the median the middle.

$$
B(u) = \exp\left( g_{n+1} + \hat Q_e(u) \right) \tag{2}
$$

## Notes and limits

The distribution of traded value is stable after adjusting for changes in its level.

The data requirements match those for the one-day range.

Earnings announcements, index changes and holidays can affect volume. Actual traded value falls well outside the range. Check the event calendar for the same dates.

A method like the return range’s is applied to the log of traded value.

## In AlphaLattice

- [analyze foretell](../commands/analyze-foretell.md) — `traded_middle`, `traded_low`, `traded_high` (For a share or SPY.)

### Returns

An estimated range for average daily traded value over the forecast period.
