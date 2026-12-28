# What a signal adds beyond known factors

Does the score contain information beyond the factors already in the analysis?

## In AlphaLattice

- [analyze table](../commands/analyze-table.md) — `found` (In a sort that asks what our factors leave.)

## The calculation

On one trading day each month, center the ranks across stocks. Fit score ranks to factor ranks with a small ridge penalty. Take the dot product of the residuals and forward return ranks, then divide by the product of the original centered score and return rank norms.

```python
beyond(signal: 'Panel', came: 'Panel', found: 'Table', factors: 'Iterable[FactorDay]', spans: 'int') -> 'Told'
```

## Returns

An indication of whether the score adds information or repeats a known factor.

## Notes and limits

The model uses a linear combination of known factor ranks to explain the score’s rank.

The test requires at least 30 months of data. On each date used, the number of stocks must be at least twice the number of factors.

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

Known factors explain nearly all the variation in the score’s rank.

The result reports the share explained by those factors and gives no verdict.

Identify which known factor the score duplicates.

This measures the part of the score’s rank correlation with subsequent returns that known factors do not explain. A small ridge penalty stabilizes the fit when factors are nearly identical.

## See also

[Rank information coefficient (rank IC)](rank-correlation.md) · [Block standard error of the mean](block-error.md) · [Šidák cutoff for multiple tries](bar-for-tries.md)
