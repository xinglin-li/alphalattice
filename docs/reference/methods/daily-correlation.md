# Correlation of daily returns

How closely do the two daily return series move together?

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `closest`, `groups` (Where the holdings' prices are held.)
- [analyze relate](../commands/analyze-relate.md) — `correlation`

## The calculation

Compute the Pearson correlation using daily returns for sessions shared by both series.

```python
_related(asked: 'Course', others: 'Sequence[Course]', every: 'Together', days: 'Together', lacks: 'list[Lack]') -> 'list[Subject]'
_ties(worth: 'Array') -> 'tuple[NDArray[np.intp], Array]'
```

## Returns

A correlation from -1 to 1 that measures how closely the returns move together.

## Notes and limits

The relationship is approximately linear.

Both series need returns for at least 60 common sessions.

A single extreme return can dominate the estimate.

Check whether removing that day changes the correlation materially.

Recalculate over a longer period.

This is a standard statistic. No specific paper is cited.

## See also

[numpy.corrcoef](https://numpy.org/doc/stable/reference/generated/numpy.corrcoef.html)

## Examples

Over five sessions, the second stock moves roughly half as much as the first, with small deviations.

```python docs-example
import numpy as np

first = np.array([1.0, -2.0, 1.5, -0.5, 0.8])
second = first / 2 + np.array([0.2, 0.1, -0.2, 0.1, -0.2])
print(f"{np.corrcoef(first, second)[0, 1]:.2f}")
```

```text
0.97
```

A correlation of 0.97 indicates close co-movement. It does not tell you that the second stock moved about half as much.
