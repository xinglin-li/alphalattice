# Historical percentile of a daily return

How unusual was today’s return?

Is a fall of 3% in a day unusual? It depends on the stock. This says what part of its own past days were worse.

Take a stock that fell 3% today. Of its last eight days, today included, one was worse.

Let $n$ be the number of days. Days with a lower return count in full, and today counts as half:

$$
\pi = \frac{\#\{ t : r_t < r_n \} + \frac{1}{2}}{n} \qquad \pi = \frac{1 + 0.5}{8} = 19\%
$$

## How to read the result

Near 0% the day was among its worst, near 100% among its best, and around 50% nothing special. It says how rare the day was, and nothing about its cause. A stock listed lately has few days to compare with.

## The calculation

The last day's return is placed among all the daily returns on record.

**Place of the last day**

$r_t$ is the simple return on day $t$ and $r_n$ that of the last day. $\pi$ is the share of the $n$ days with a lower return, equal ones, the last day itself included, counting half.

$$
\pi = \frac{1}{n} \sum_{t=1}^{n} \left( \mathbf{1}\{r_t < r_n\} + \tfrac{1}{2}\, \mathbf{1}\{r_t = r_n\} \right)
$$

## Notes and limits

Returns across the sample are comparable.

Prices must be available for the last two trading sessions.

A recently listed stock has little history for comparison. Check the number of trading days behind the percentile. Compare the stock’s return with its sector’s return that day.

This is a rank statistic. No specific paper is cited.

## In AlphaLattice

- [analyze look](../commands/analyze-look.md) — `last_day_stands`

### Returns

The share of daily returns below today’s return plus half the share equal to it.

## See also

[scipy.stats.percentileofscore](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.percentileofscore.html)

## In Python

A stock fell 3% today. Compare its return with the last eight trading days, including today.

```python
from scipy.stats import percentileofscore

days = [1, -1, 0.5, -4, 2, -0.5, 1.5, -3]
print(percentileofscore(days, -3, "mean"))
```

```text
18.75
```

The return ranks at 18.75 out of 100. One day had a lower return, and today counts as half a day.
