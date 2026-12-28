# Rank information coefficient (rank IC)

Do higher scores tend to precede higher returns?

## In AlphaLattice

- `study summary` — `result`
- `study verify` — `result`
- `trial run` — `comparison`
- `trial show` — `comparison`
- [strategy judge](../commands/strategy-judge.md) — `ranking`, `lately`, `months` (For a model, in place of a strategy's lead.)
- [analyze table](../commands/analyze-table.md) — `found` (In a sort of a whole list.)

## The calculation

On each trading day, rank stocks by score and separately by subsequent return. Assign tied values their average rank. Compute the correlation between the two rankings, then average the daily correlations.

```python
spearman_rank_correlation(left: 'FloatArray', right: 'FloatArray') -> 'float | None'
```

## Returns

The strength and direction of the association between scores and subsequent returns.

## Notes and limits

The ordering of returns is what matters.

The factor test requires at least 100 stocks per session.

The signal may work only at one end of the ranking.

Average returns do not increase consistently from one group to the next.

Compare returns across groups sorted by score.

[Spearman (1904). The Proof and Measurement of Association between Two Things. The American Journal of Psychology. https://doi.org/10.2307/1412159: The Proof and Measurement of Association between Two Things](https://doi.org/10.2307/1412159)

## See also

[scipy.stats.spearmanr](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.spearmanr.html) · [Spearman correlation coefficient](https://docs.scipy.org/doc/scipy/tutorial/stats/hypothesis_spearmanr.html#spearman-correlation-coefficient)

## Examples

Compare five stocks’ scores with their subsequent returns.

```python docs-example
from scipy.stats import spearmanr

score = [5, 4, 3, 2, 1]
earned = [0.02, 0.30, 0.01, -0.02, -0.01]
print(f"{spearmanr(score, earned).statistic:.1f}")
```

```text
0.8
```

The rank correlation is 0.8. The extreme return of 0.30 counts only as the highest rank.
