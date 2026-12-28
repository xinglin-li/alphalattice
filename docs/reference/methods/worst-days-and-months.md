# Worst days and months

How frequent were large daily losses, and how severe were the worst months?

## In AlphaLattice

- [analyze look](../commands/analyze-look.md) — `falls_of_5pct`, `share_of_falls_of_5pct`, `worst_month`, `mean_of_worst_months`

## The calculation

Count daily returns at or below -5%. Rank complete months by return. Report the lowest monthly return and the average of the worst months, taking one in 20 and rounding the count up.

```python
_moves(one: 'Course') -> 'tuple[dict[str, Figure], list[Lack]]'
```

## Returns

The frequency of large daily losses and the returns in the worst months.

## Notes and limits

Future declines resemble those in the sample.

The monthly figures require at least 20 complete months.

Even ten years of data contain few extreme months.

Check how many months enter the average.

Review the portfolio’s historical decline scenarios in the risk analysis.

These figures describe observed losses. They do not predict losses beyond a threshold.
