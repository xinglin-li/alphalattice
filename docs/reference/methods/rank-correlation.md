# Rank information coefficient (rank IC)

Do higher scores tend to precede higher returns?

Rank correlation tells you how well one ordering matches another, here the order by score and the order by the return that followed. It runs from -1 to 1, and zero means no relation.

Take five stocks ranked 1, 2, 3, 4 and 5 by score. By the return that followed, they ranked 2, 1, 3, 5 and 4. The ranks differ by 1, 1, 0, 1 and 1.

Let $D_i$ be the difference in rank of stock $i$ and $N$ the number of stocks. Without equal values, the correlation is:

$$
\rho = 1 - \frac{6 \sum_i D_i^2}{N (N^2 - 1)} \qquad \rho = 1 - \frac{6 \times 4}{120} = 0.8
$$

Real scores are far weaker. A mean of a few hundredths, kept up over many days, is already useful.

## How to read the result

Judge the mean over many days together with its t value, never a single day. A high figure misleads if the relation holds only at one end of the ranking, or among stocks too small to trade.

## In the English example

In the example workspace, the strongest factor for the next month's return had a mean rank correlation of 0.020.

## The calculation

The stocks are ranked by score and by the return that follows, and the two rankings are correlated. This is done each day, and the days are averaged.

**Rank correlation on one day**

On day $t$, $u_{i,t}$ is the rank of stock $i$ by score and $v_{i,t}$ its rank by the return that follows. Equal values share their mean rank. $\bar u_t$ and $\bar v_t$ are the mean ranks of the day, and $\rho_t$ is the correlation of the two rankings. Source: [Spearman (1904)](https://doi.org/10.2307/1412159).

$$
\rho_t = \frac{\sum_{i} (u_{i,t} - \bar u_t)(v_{i,t} - \bar v_t)}{\sqrt{\sum_{i} (u_{i,t} - \bar u_t)^2 \sum_{i} (v_{i,t} - \bar v_t)^2}} \tag{1}
$$

**Mean over days**

$\mathrm{IC}$, the information coefficient, is the mean of $\rho_t$ over $n$ days.

$$
\mathrm{IC} = \frac{1}{n} \sum_{t=1}^{n} \rho_t \tag{2}
$$

## Notes and limits

The ordering of returns is what matters.

The factor test requires at least 100 stocks per session.

The signal may work only at one end of the ranking. Average returns do not increase consistently from one group to the next. Compare returns across groups sorted by score.

## In AlphaLattice

- `study summary` — `result`
- `study verify` — `result`
- `trial run` — `comparison`
- `trial show` — `comparison`
- [strategy judge](../commands/strategy-judge.md) — `ranking`, `lately`, `months` (For a model, in place of a strategy's lead.)
- [analyze table](../commands/analyze-table.md) — `found` (In a sort of a whole list.)

### Returns

The strength and direction of the association between scores and subsequent returns.

## See also

[scipy.stats.spearmanr](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.spearmanr.html) · [Spearman correlation coefficient](https://docs.scipy.org/doc/scipy/tutorial/stats/hypothesis_spearmanr.html#spearman-correlation-coefficient)

## In Python

Compare five stocks’ scores with their subsequent returns.

```python
from scipy.stats import spearmanr

score = [5, 4, 3, 2, 1]
earned = [0.02, 0.30, 0.01, -0.02, -0.01]
print(f"{spearmanr(score, earned).statistic:.1f}")
```

```text
0.8
```

```python
spearman_rank_correlation(left: FloatArray, right: FloatArray) -> float | None
```

The rank correlation is 0.8. The extreme return of 0.30 counts only as the highest rank.

## Sources

- [Spearman (1904). The Proof and Measurement of Association between Two Things. The American Journal of Psychology.](https://doi.org/10.2307/1412159)
