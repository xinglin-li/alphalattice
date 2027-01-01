# Incremental lead (spanning test)

Can a fixed mix of earlier strategies explain the new strategy’s lead?

A new strategy may lead only because it resembles one you already have. This test takes away the part that a fixed mix of earlier strategies would have earned, and asks whether what is left is real.

Take a new strategy that leads its list by 6 points a year. An earlier one leads by 8, and the new one moves with it at a weight of 0.6:

<svg viewBox="0 0 360 92" aria-hidden="true"><rect class="one" x="1" y="4" width="352.0" height="26" rx="3"/><rect class="two" x="1" y="38" width="281.6" height="26" rx="3"/><path class="mark" d="M282.6 34V84M353.0 34V84"/><text x="316.8" y="56">1.2</text></svg>**<ul><li class="one">Lead of the new strategy: 6.0 points a year</li><li class="two">Part the earlier strategy explains: 4.8</li><li class="mark">What is left: 1.2</li></ul>**
Let $\one{L}$ be the lead of the new strategy, $L_1$ that of the earlier one and $\hat\beta_1$ its weight. What the earlier strategy does not explain is:

$$
\hat a = \one{L} - \two{\hat\beta_1 L_1} \qquad \hat a = \one{6.0} - \two{0.6 \times 8.0} = 1.2
$$

With a standard error of 1.5 points, 1.2 points come to a t value of 0.8, far below the threshold of 2.54. The earlier strategy explains the lead.

## How to read the result

A large remainder with a high t value means the strategy adds something new. Near zero, it repeats what you had. The test knows only the strategies recorded here, and it cannot see one you tried elsewhere.

## In the example

Once all eight versions of the [first study](../../examples/momentum-trials.md) are counted, none exceeds the threshold, so this test was not needed. [Explained by earlier strategies](../../guide/spanning.md) shows how the verdict is reached.

## The calculation

The new strategy's daily lead is regressed on the leads of earlier strategies on the same list, over the days they were all tested on. The most correlated ones come first, at most one for every 10 trading days. The intercept is the lead they do not explain.

**What earlier strategies do not explain**

$d_t$ is the new strategy's lead over its list on day $t$, and $d_{j,t}$ the lead of earlier strategy $j$. Least squares over the $n$ days they share and $k$ earlier strategies gives the weights $\hat\beta_j$ and the intercept $\hat a$, the mean daily lead that the weights leave over. Without earlier strategies, $\hat a$ is the mean of $d_t$. Source: [Huberman, Kandel (1987)](https://doi.org/10.1111/j.1540-6261.1987.tb03917.x).

$$
(\hat a, \hat\beta) = \arg\min_{a,\, \beta} \sum_{t=1}^{n} \Big(d_t - a - \sum_{j=1}^{k} \beta_j\, d_{j,t}\Big)^2 \tag{1}
$$

**Standard error of the intercept**

$\hat e_t$ is what the weights in (1) leave of day $t$, and $\widehat{\mathrm{se}}(\bar e)$ the block standard error of its mean. The root allows for the $k$ weights fitted. If $\hat e_t$ varies by no more than $10^{-9}$ of the variation of $d_t$, that is rounding, and both $\hat a$ and its error are set to zero.

$$
\hat e_t = d_t - \sum_{j=1}^{k} \hat\beta_j\, d_{j,t}, \qquad \widehat{\mathrm{se}}(\hat a) = \widehat{\mathrm{se}}(\bar e)\, \sqrt{\frac{n}{n - k}} \tag{2}
$$

### Methods it uses

- [Block standard error of the mean](block-error.md): How much sampling uncertainty is there in the daily mean?

## Notes and limits

The weights of the earlier strategies stay fixed throughout the sample.

The comparison requires at least one earlier strategy tested on the same list and 10 sessions per strategy included.

The comparison excludes strategies tested elsewhere that have no record here. The figures alone cannot reveal which strategies are missing. Test the strategy on data collected after you chose it.

AlphaLattice estimates the standard error in blocks of trading days. An earlier strategy that would leave fewer than half of the new one's days is left out.

## In AlphaLattice

- [strategy judge](../commands/strategy-judge.md) — `before_it` (Where other files were judged before it on the same list.)

### Returns

The part of the strategy’s lead that a fixed mix of earlier strategies cannot explain.

## See also

[numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html)

## In Python

The new strategy’s daily lead equals half the daily lead of an earlier strategy plus a small additional amount.

```python
import numpy as np

earlier = np.array([0.4, -0.2, 0.6, -0.4, 0.1])
file = 0.5 * earlier + np.array([0.03, 0.01, 0.02, 0.02, 0.02])
slope = np.polyfit(earlier, file, 1)[0]
print(f"{slope:.2f}", f"{file.mean():.2f}", f"{file.mean() - slope * earlier.mean():.2f}")
```

```text
0.51 0.07 0.02
```

```python
added(days: FloatArray, before: FloatArray, *, together: int = 21) -> Added
```

The new strategy led by 0.07 percentage points per day on average. After accounting for the earlier strategy, 0.02 percentage points remained.

## Sources

- [Huberman, Kandel (1987). Mean-Variance Spanning. The Journal of Finance.](https://doi.org/10.1111/j.1540-6261.1987.tb03917.x)
- [Harvey, Liu (2021). Lucky factors. Journal of Financial Economics.](https://doi.org/10.1016/j.jfineco.2021.04.014)
