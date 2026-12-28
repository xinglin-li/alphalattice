# Historical coverage of forecast ranges

How often did returns fall within the forecast range?

## In AlphaLattice

- [analyze foretell](../commands/analyze-foretell.md) — `held_before`, `held_since` (Once earlier ranges have ended.)

## The calculation

The backtest uses up to 2,520 trading sessions. At the start of each nonoverlapping period, estimate the range from earlier data and compare it with the realized return. Separately, check each previously issued range as it matures.

```python
_looked_back(one: 'Course', sessions: 'int', known: 'NDArray[np.bool_]') -> 'tuple[int, list[bool]]'
_marked(said: 'Forecast', one: 'Course', rows: 'NDArray[np.intp]', days: 'NDArray[np.datetime64]', session_after: 'Callable[[date, int], date]') -> 'dict[str, Any]'
```

## Returns

The proportion of ranges that contained the realized return.

## Notes and limits

The backtest years are representative of future conditions.

The backtest requires at least 10 eligible periods.

With few monthly observations, one outcome can move coverage by several percentage points.

Check the sample size and standard error.

Compare coverage for one-day ranges.

This is an observed frequency. It carries no statistical verdict.
