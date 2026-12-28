# Clustering holdings by correlation (average linkage)

Which holdings tend to move together?

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `groups` (Where the holdings' prices are held.)

## The calculation

Start with one group per stock. For each pair of groups, average the correlations between stocks in different groups over the last 252 sessions. Merge the two groups with the highest average. Repeat until that average falls below 0.4.

```python
groups(known: 'NDArray[np.intp]', tie: 'Array', held: 'Held', shares: 'Array') -> 'list[dict[str, Any]]'
```

## Returns

Groups of holdings with similar daily return patterns.

## Notes and limits

Correlations over the last year remain representative over the next month.

The calculation requires more than 21 sessions. It excludes holdings with gaps in their price history.

Holdings may move together only briefly.

The average correlation within a group is close to the cutoff.

Recheck pairwise correlations over a longer period.

The paper groups stocks by correlation. AlphaLattice uses average linkage and sets the cutoff.

[Mantegna (1999). Hierarchical structure in financial markets. The European Physical Journal B. https://doi.org/10.1007/s100510050929: Hierarchical structure in financial markets](https://doi.org/10.1007/s100510050929)

## See also

[Correlation of daily returns](daily-correlation.md) · [scipy.cluster.hierarchy.linkage](https://docs.scipy.org/doc/scipy/reference/generated/scipy.cluster.hierarchy.linkage.html)
