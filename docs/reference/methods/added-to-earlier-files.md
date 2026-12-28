# Incremental lead (spanning test)

Can a fixed mix of earlier strategies explain the new strategy’s lead?

## In AlphaLattice

- [strategy judge](../commands/strategy-judge.md) — `before_it` (Where other files were judged before it on the same list.)

## The calculation

Use daily leads on the same list. Include at most one earlier strategy per 10 sessions, starting with the strongest correlations in absolute value. Center each series and fit the weights by least squares. Apply those weights to the original daily leads and subtract the result from the new strategy’s lead. The mean difference is the daily contribution. A difference that is constant within rounding error counts as zero contribution. The adjustment to the block standard error grows with the number of strategies included.

```python
added(days: 'FloatArray', before: 'FloatArray', *, together: 'int' = 21) -> 'Added'
```

## Returns

The part of the strategy’s lead that a fixed mix of earlier strategies cannot explain.

## Notes and limits

The weights of the earlier strategies stay fixed throughout the sample.

The comparison requires at least one earlier strategy tested on the same list and 10 sessions per strategy included.

**Average daily contribution**

$$
a = \begin{cases} \bar{d} - \sum_j \beta_j \bar{d}_j & \lVert e - \bar{e} \rVert > \varepsilon \lVert d - \bar{d} \rVert \\ 0 & \lVert e - \bar{e} \rVert \le \varepsilon \lVert d - \bar{d} \rVert \end{cases} \qquad \mathrm{se}(a) = \mathrm{se}_b(e) \sqrt{\frac{n}{n - k}}
$$

d is the new strategy’s daily lead and dⱼ is the daily lead of earlier strategy j. The fit uses n sessions and k earlier strategies. β gives the least-squares weights. Subtracting the weighted sum of earlier leads from d gives the difference e. The formula uses its block standard error. If the variation in e is at most ε = 1e-09 times the variation in d, the test treats it as rounding error. The two series then differ by at most a constant, and both the contribution and its standard error are zero.

**Standard error of the mean**

$$
\mathrm{se} = \sqrt{\frac{b}{n} \cdot \frac{1}{n} \sum_{i=1}^{n} \left(\bar{x}_{i,b} - \bar{x}\right)^2}
$$

x̄ is the mean over n sessions. The block mean x̄ᵢ,ᵦ covers b sessions starting on day i, wrapping from the last day back to the first.

The comparison excludes strategies tested elsewhere that have no record here.

The figures alone cannot reveal which strategies are missing.

Test the strategy on data collected after you chose it.

AlphaLattice estimates the standard error in blocks of trading days. If an earlier strategy has no data for a day, its lead for that day counts as zero.

[Huberman, Kandel (1987). Mean-Variance Spanning. The Journal of Finance. https://doi.org/10.1111/j.1540-6261.1987.tb03917.x: Mean-Variance Spanning](https://doi.org/10.1111/j.1540-6261.1987.tb03917.x)

[Harvey, Liu (2021). Lucky factors. Journal of Financial Economics. https://doi.org/10.1016/j.jfineco.2021.04.014: Lucky factors](https://doi.org/10.1016/j.jfineco.2021.04.014)

## See also

[Block standard error of the mean](block-error.md) · [numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html)

## Examples

The new strategy’s daily lead equals half the daily lead of an earlier strategy plus a small additional amount.

```python docs-example
import numpy as np

earlier = np.array([0.4, -0.2, 0.6, -0.4, 0.1])
file = 0.5 * earlier + np.array([0.03, 0.01, 0.02, 0.02, 0.02])
slope = np.polyfit(earlier, file, 1)[0]
print(f"{slope:.2f}", f"{file.mean():.2f}", f"{file.mean() - slope * earlier.mean():.2f}")
```

```text
0.51 0.07 0.02
```

The new strategy led by 0.07 percentage points per day on average. After accounting for the earlier strategy, 0.02 percentage points remained.
