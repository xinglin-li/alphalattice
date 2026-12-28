# Top-minus-bottom decile spread

How much did the top decile earn relative to the bottom decile?

This compares the two ends of a ranking: what the highest tenth of stocks earned, less what the lowest tenth earned. It shows how much a factor is worth where it speaks most clearly.

Take twenty stocks ranked by a factor. The two highest then returned 2.0% and 1.6%, and the two lowest -0.2% and -0.6%.

Let $\bar y_{\mathrm{high}}$ and $\bar y_{\mathrm{low}}$ be the mean returns of the two ends. The spread is:

$$
d = \bar y_{\mathrm{high}} - \bar y_{\mathrm{low}} \qquad d = 1.8\% - (-0.4\%) = 2.2\%
$$

## How to read the result

Read it beside the rank correlation, which uses every stock. A large spread with a correlation near zero means that a few stocks at the ends made the difference. No costs are taken off.

## In the English example

In the example workspace, the strongest factor's spread for the next month was 0.51%.

## The calculation

Each day, the mean return of the lowest tenth by factor value is taken from that of the highest tenth.

**Spread on one day**

On day $t$, $u_{i,t}$ is the rank of stock $i$ by factor value among $N_t$ stocks and $\pi_{i,t}$ its position between $0$ and $1$. $Q_t^{+}$ holds the stocks in the highest tenth, $Q_t^{-}$ those in the lowest. $y_{i,t}$ is the simple return that follows, and $d_t$ the spread, averaged over the days.

$$
\pi_{i,t} = \frac{u_{i,t} - 1/2}{N_t}, \qquad d_t = \frac{1}{|Q_t^{+}|} \sum_{i \in Q_t^{+}} y_{i,t} - \frac{1}{|Q_t^{-}|} \sum_{i \in Q_t^{-}} y_{i,t}
$$

## Notes and limits

Stocks at both ends could trade at the recorded prices.

At least 100 stocks per trading session.

A few small companies can dominate the two extreme groups. Check for high daily turnover in the extreme groups. Check the strategy test for results after costs.

Grouping by decile is standard practice. No specific paper is cited.

## In AlphaLattice

- `study summary` — `result`
- `study verify` — `result`

### Returns

The difference in subsequent returns between the highest and lowest factor groups.

## In Python

Rank twenty stocks by factor value. Returns increase slightly with each step in rank.

```python
import numpy as np

earned = np.linspace(-0.010, 0.028, 20)
tenth = len(earned) // 10
print(f"{earned[-tenth:].mean() - earned[:tenth].mean():.2%}")
```

```text
3.60%
```

```python
decile_spread_from_ranks(ranks: FloatArray, finite_targets: FloatArray) -> float | None
```

The average return spread between the two highest and two lowest stocks is 3.60%.
