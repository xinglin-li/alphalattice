# Return spreads by score group

How did high-scoring stocks perform relative to low-scoring stocks?

Sort the stocks by a score, split them into groups, and see what each group earned afterwards. If the score says something about returns, the highest group should differ from the lowest.

Take a score tested over five years. The highest group earned 1.1% in the month that followed and the lowest 0.6%, with a standard error of 0.2 points for the difference.

Let $\bar d$ be the mean spread and $\widehat{\mathrm{se}}(\bar d)$ its standard error. The t value is:

$$
T = \frac{\bar d}{\widehat{\mathrm{se}}(\bar d)} \qquad T = \frac{1.1 - 0.6}{0.2} = 2.5
$$

As the only test, it would have to pass 2.00 and does. Every further test raises the threshold.

## How to read the result

A steady rise from the lowest group to the highest is more convincing than a gap between the two ends. Check which industries fill the highest group, since the spread may come from them and not from the score. Trading costs are not included.

## The calculation

Each day the stocks are split by score into groups of equal size, and the return that follows is compared between the highest and the lowest group. For a single stock, each day is grouped by where its score stood among its own past values.

**Spread between the groups**

On day $t$ the stocks are split by score into $G$ groups of equal size. $\bar y_{g,t}$ is the mean return that followed in group $g$, where group $1$ has the lowest scores. $d_t$ is the spread and $\bar d$ its mean over $n$ days.

$$
d_t = \bar y_{G,t} - \bar y_{1,t}, \qquad \bar d = \frac{1}{n} \sum_{t=1}^{n} d_t \tag{1}
$$

**Hypotheses**

The null hypothesis $H_0$ says that the expected spread is zero. The alternative $H_1$ allows either group to lead.

$$
H_0:\ \mathbb{E}[d_t] = 0, \qquad H_1:\ \mathbb{E}[d_t] \ne 0 \tag{2}
$$

**Rule of rejection**

$T$ is the test statistic and $\widehat{\mathrm{se}}(\bar d)$ the block standard error. Reject $H_0$ when $|T|$ exceeds the threshold $c_{2m}$ for $m$ tests, each read in both directions.

$$
T = \frac{\bar d}{\widehat{\mathrm{se}}(\bar d)}, \qquad |T| > c_{2m} \tag{3}
$$

### Methods it uses

- [Block standard error of the mean](block-error.md): How much sampling uncertainty is there in the daily mean?
- [Threshold for multiple tests (Šidák)](bar-for-tries.md): After several tries, is the best result still statistically significant?

## Notes and limits

The groups are comparable apart from their scores.

For a list, each group needs at least 5 stocks per session. A verdict requires at least 630 sessions.

The highest group may concentrate in one industry. The result identifies the industry with the largest share. Remove industry effects before sorting.

Sorting by score is standard practice. AlphaLattice adjusts the threshold for the number of tests.

## In AlphaLattice

- [analyze table](../commands/analyze-table.md) — `found` (In a sort.)

### Returns

The difference in mean forward returns between the highest and lowest score groups.

## In Python

```python
sort(found: Table, by: Sequence[str], outcome: str, *, groups: int) -> Sorted
judged(figure: NDArray[np.float64], spans: int, *, days: int | None = None, names: NDArray[np.int64] | None = None) -> Mean
```
