# Forecast range for daily traded value

How much might trade in the next session?

## In AlphaLattice

- [analyze foretell](../commands/analyze-foretell.md) — `traded_middle`, `traded_low`, `traded_high` (For a share or SPY.)

## The calculation

Compute an exponentially weighted mean of log daily traded value with decay 0.94. For the last 252 periods, subtract the prior log estimate from the log of each period’s daily average. Add the 10% quantile, median and 90% quantile of these errors to the current log estimate and convert back to monetary units.

```python
_traded(one: 'Course', sessions: 'int') -> 'dict[str, Figure]'
```

## Returns

An estimated range for average daily traded value over the forecast period.

## Notes and limits

The distribution of traded value is stable after adjusting for changes in its level.

The data requirements match those for the one-day range.

Earnings announcements, index changes and holidays can affect volume.

Actual traded value falls well outside the range.

Check the event calendar for the same dates.

A method like the return range’s is applied to the log of traded value.
