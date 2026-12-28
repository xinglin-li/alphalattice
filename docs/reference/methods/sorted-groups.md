# Return spreads by score group

How did high-scoring stocks perform relative to low-scoring stocks?

## In AlphaLattice

- [analyze table](../commands/analyze-table.md) — `found` (In a sort.)

## The calculation

Divide stocks into equal-sized groups by score each day. Subtract the lowest group’s mean forward return from the highest group’s. Test the difference using a block standard error and a cutoff adjusted for all tests. For one stock, group each day by its score relative to its own history up to that day.

```python
sort(found: 'Table', by: 'Sequence[str]', outcome: 'str', *, groups: 'int') -> 'Sorted'
judged(figure: 'NDArray[np.float64]', spans: 'int', *, days: 'int | None' = None) -> 'Mean'
```

## Returns

The difference in mean forward returns between the highest and lowest score groups.

## Notes and limits

The groups are comparable apart from their scores.

For a list, each group needs at least 5 stocks per session. A verdict requires at least 630 sessions.

**Standard error of the mean**

$$
\mathrm{se} = \sqrt{\frac{b}{n} \cdot \frac{1}{n} \sum_{i=1}^{n} \left(\bar{x}_{i,b} - \bar{x}\right)^2}
$$

x̄ is the mean over n sessions. The block mean x̄ᵢ,ᵦ covers b sessions starting on day i, wrapping from the last day back to the first.

**Critical t value**

$$
c_m = F_{t_\nu}^{-1}\!\left((1 - \alpha)^{1/m}\right), \qquad \nu = \frac{n}{b} - 1
$$

m is the number of tries and n is the number of trading sessions. Each block spans b = 21 sessions by default. Models with longer forecast horizons may use longer blocks. The target error rate is α = 5%. F is the cumulative distribution function of Student’s t distribution with ν degrees of freedom.

The highest group may concentrate in one industry.

The result identifies the industry with the largest share.

Remove industry effects before sorting.

Sorting by score is standard practice. AlphaLattice adjusts the cutoff for the number of tests.

## See also

[Block standard error of the mean](block-error.md) · [Šidák cutoff for multiple tries](bar-for-tries.md)
