# Cross-sectional residuals

How much of the score remains after accounting for industry?

## In AlphaLattice

- [analyze table](../commands/analyze-table.md) — `table`, `first_rows` (Where a step takes an industry or a measure out.)

## The calculation

Fit a separate least-squares regression across stocks each day. Use the specified groups and numerical variables as predictors and keep the residuals.

```python
left(found: 'Table', column: 'str', of: 'Sequence[str]', name: 'str') -> 'Table'
```

## Returns

The part of each score that the specified variables do not explain.

## Notes and limits

The specified effects enter linearly within each day.

Each session needs at least twice as many stocks as columns in the regression design matrix.

Some groups contain few stocks.

Some dates have no residuals.

Try sorting stocks within each industry.

AlphaLattice fits one regression per day without testing significance. No specific paper is cited.

## See also

[numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html)
