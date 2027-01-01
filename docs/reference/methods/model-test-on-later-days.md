# Test of a model on days it never saw

How do I judge whether a model ranks stocks well?

## The calculation

The model learns only from days whose later returns were already known, and scores the next days without seeing them. It learns again as the days go on. Each day's scores are ranked against the returns that followed, and the days are averaged. The 35 highest scores are also held against the rest. The latest year stays closed until the model is put to work.

**Which days it may learn from**

$\tau$ is the day from which the model scores, and $h$ how many days ahead it looks. A score of day $t$ is held against the return from the next open over $h$ days. Day $t$ is learned from only when that return ended before $\tau$; the days between are left out.

$$
t + h + 1 < \tau \tag{1}
$$

**What the highest scores earned**

$y_{i,t}$ is the return of stock $i$ after day $t$, over the days the model looks ahead. $Q_t$ holds the $K$ = 35 stocks with the highest scores among $N_t$. $D_t$ is what they earned above the rest, before costs, averaged over the days.

$$
D_t = \frac{1}{K} \sum_{i \in Q_t} y_{i,t} - \frac{1}{N_t - K} \sum_{i \notin Q_t} y_{i,t} \tag{2}
$$

**Whether the ranking is more than luck**

$\mathrm{IC}$ is the rank correlation averaged over the days, and $T$ the test statistic. Its standard error $\widehat{\mathrm{se}}_b$ keeps blocks of $b$ days together, since the returns of neighboring days overlap: $b_0$ = 21 days, or $a$ = 4 times the days $h$ the model looks ahead, whichever is longer. $T$ has to pass a threshold that rises with every file tried.

$$
T = \frac{\mathrm{IC}}{\widehat{\mathrm{se}}_b(\mathrm{IC})}, \qquad b = \max\{ b_0,\ a h \} \tag{3}
$$

### Examples

A model's scores ranked later returns by 0.030 on average, with a standard error of 0.012, over 24 blocks of days.

The ranking is 2.5 standard errors above zero. That passes the threshold of 1.71 for the first file tried, and not the 3.09 it takes after 20 files.

### Methods it uses

- [Rank information coefficient (rank IC)](rank-correlation.md): Do higher scores tend to precede higher returns?
- [Block standard error of the mean](block-error.md): How much sampling uncertainty is there in the daily mean?
- [Threshold for multiple tests (Šidák)](bar-for-tries.md): After several tries, is the best result still statistically significant?

## Notes and limits

Each version tried is counted, also those left behind, and the list holds the companies of each day and not only today's.

At least 504 days that could be read, and more for a model that looks far ahead. A good ranking is not yet a profit, since no trading cost is taken off.

Many settings were tried by eye on the same days, or the list holds only companies that are still there. The last six months rank well below the years before, or the word is that it cannot be told. Let the model choose its settings on past days alone, and hold it against ridge regression and an equal-weight composite.

The order of learning and scoring is standard practice; the block length and the threshold are AlphaLattice's own. Of 100 made-up panels with no effect at all, each of six kinds of model was called better than luck in 3 to 6.

## In AlphaLattice

- [strategy judge](../commands/strategy-judge.md) — `ranking`, `first_names`, `lately` (For a model, in place of a strategy's lead.)

### Returns

How well the order of the scores agreed with the order of later returns, what the highest scores earned above the rest, and whether chance alone explains the order.

## In Python

```python
from scipy.stats import t

ranking, error, blocks = 0.030, 0.012, 24
luck = 0.05
print(f"{ranking / error:.1f}")
for files in (1, 20):
    print(f"{t.ppf((1 - luck) ** (1 / files), blocks - 1):.2f}")
```

```text
2.5
1.71
3.09
```

```python
hold(self, scores: FloatArray, returns: FloatArray) -> None
kept_together(ahead: int) -> int
error_of(days: FloatArray, *, together: int = 21) -> float | None
```
