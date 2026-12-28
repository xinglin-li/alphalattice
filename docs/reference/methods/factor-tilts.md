# Portfolio factor tilts

Which company characteristics are overrepresented in the portfolio?

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `tilts` (Where the day's factors are held.)

## The calculation

Rank stocks within their sectors for each measure. Compare the portfolio-weighted mean rank of holdings with available data to the unweighted mean rank across the list.

```python
tilts(day: 'DayRanks', listings: 'Sequence[str]', weights: 'Array') -> 'list[dict[str, Any]]'
```

## Returns

The portfolio’s factor rankings relative to the full list.

## Notes and limits

Ranks capture the extent of the tilt.

Factor values for the holdings on the date in question.

A few extreme holdings can drive the tilt.

Check how widely individual holdings’ ranks vary.

Inspect individual holdings and their ranks.

The calculation uses mean ranks. No specific paper is cited.
