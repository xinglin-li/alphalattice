# Average daily traded value

What is the average value of shares traded each day?

## In AlphaLattice

- [analyze look](../commands/analyze-look.md) — `traded_a_day` (For a share or SPY.)

## The calculation

Multiply the share price by the number of shares traded each day. Average the results over the last 20 trading sessions with volume data.

```python
_moves(one: 'Course') -> 'tuple[dict[str, Figure], list[Lack]]'
```

## Returns

The average daily value of shares traded over the period.

## Notes and limits

The past month is representative of the next month.

At least one trading session with volume data.

An earnings announcement or an index change can distort the average.

Check whether one day’s traded value was several times the average.

Check the traded value range in the range forecast.

This is an arithmetic mean. No specific paper is cited.
