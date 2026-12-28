# Historical percentile of a daily return

How unusual was today’s return?

## In AlphaLattice

- [analyze look](../commands/analyze-look.md) — `last_day_stands`

## The calculation

Count the days with a lower return and add half the days with the same return. Divide by the number of days with a return.

```python
_moves(one: 'Course') -> 'tuple[dict[str, Figure], list[Lack]]'
```

## Returns

The share of daily returns below today’s return plus half the share equal to it.

## Notes and limits

Returns across the sample are comparable.

Prices must be available for the last two trading sessions.

A recently listed stock has little history for comparison.

Check the number of trading days behind the percentile.

Compare the stock’s return with its sector’s return that day.

This is a rank statistic. No specific paper is cited.

## See also

[scipy.stats.percentileofscore](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.percentileofscore.html)

## Examples

A stock fell 3% today. Compare its return with the last eight trading days, including today.

```python docs-example
from scipy.stats import percentileofscore

days = [1, -1, 0.5, -4, 2, -0.5, 1.5, -3]
print(percentileofscore(days, -3, "mean"))
```

```text
18.75
```

The return ranks at 18.75 out of 100. One day had a lower return, and today counts as half a day.
