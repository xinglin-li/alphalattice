# Average daily traded value

What is the average value of shares traded each day?

This is how much money changes hands in a stock on an ordinary day. It tells you whether a position can be bought or sold without moving the price.

Take a stock that trades 2 million shares at 50 dollars on one day and 3 million at 51 on the next.

Let $Q_t$ be the money traded on day $t$, in millions of dollars. The mean over $n$ days is:

$$
\bar Q = \frac{1}{n} \sum_{t=1}^{n} Q_t \qquad \bar Q = \frac{100 + 153}{2} = 126.5
$$

## How to read the result

A position worth more than a small part of a day's trading takes several days to sell. Results and index changes bring days of heavy trading that lift the mean, so do not expect it every day.

## The calculation

The value traded each day, averaged over the last 20 trading days.

**Mean traded value**

$Q_t$ is the value traded on day $t$, the share price times the number of shares, and $\bar Q$ its mean over the last $n$ = 20 days with a volume.

$$
\bar Q = \frac{1}{n} \sum_{t=1}^{n} Q_t
$$

## Notes and limits

The past month is representative of the next month.

At least one trading session with volume data.

An earnings announcement or an index change can distort the average. Check whether one day’s traded value was several times the average. Check the traded value range in the range forecast.

This is an arithmetic mean. No specific paper is cited.

## In AlphaLattice

- [analyze look](../commands/analyze-look.md) — `traded_a_day` (For a share or SPY.)

### Returns

The average daily value of shares traded over the period.
