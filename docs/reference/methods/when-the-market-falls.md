# Average return on the market’s worst days

How did the asset perform on the market’s worst days?

## In AlphaLattice

- [analyze relate](../commands/analyze-relate.md) — `on_its_worst_days`, `its_worst_days` (Beside SPY.)

## The calculation

Rank sessions by market return from lowest to highest. Take one in 20 sessions, rounding up, with a minimum of 5. Report the average returns of the asset and the market on those same days.

```python
_worst(own: 'Array', market: 'Array', days: 'Together') -> 'dict[str, Figure]'
```

## Returns

The asset’s average return on the days with the lowest market returns.

## Notes and limits

Future declines resemble the declines in this sample.

Both series need returns for at least 60 common sessions.

The sample may contain few large declines.

Check the number of sessions and the standard error.

Repeat the calculation with an earlier start date.

This is an average over selected sessions. No specific paper is cited.
