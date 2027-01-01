# Threshold for multiple tests (Šidák)

After several tries, is the best result still statistically significant?

The more versions you try, the more likely one looks good by chance. The threshold is the t value a result must exceed, and it rises with every version tested.

Take a strategy with a t value of 2.20 over eight years. As the only version ever tested, it passes. As the best of 8, it does not:

<svg viewBox="0 0 360 72" aria-hidden="true"><rect class="one" x="1" y="30" width="269.7" height="26" rx="3"/><path class="mark" d="M203.6 20V66"/><path class="two" d="M311.1 20V66"/><text x="203.6" y="13">1.66</text><text x="311.1" y="13">2.54</text></svg>**<ul><li class="one">t value of the strategy: 2.20</li><li class="two">Threshold after 8 tests: 2.54</li><li class="mark">Threshold after one test: 1.66</li></ul>**
Let $m$ be the number of versions tested and $\alpha$ = 5% the probability accepted that any of them passes by chance. The threshold is a quantile of Student's $t$:

$$
\two{c_m} = F^{-1}_{t_\nu}\!\left((1 - \alpha)^{1/m}\right) \qquad \two{c_{8}} = F^{-1}_{t_\nu}(0.9936) = \two{2.54}
$$

Without the correction, 8 versions without any merit would produce a pass about 34% of the time. After 100 versions, the threshold is 3.39.

## How to read the result

A higher threshold does not make a strategy worse. It asks for more evidence, because more was tried. It misleads if some tests were left out of the count, such as versions you tried elsewhere.

## In the example

The [first study](../../examples/momentum-trials.md) tested eight versions, so its threshold is 2.54. The best of them reached 2.53.

## The calculation

The value a t statistic must exceed. It is set so that, over all tests run so far, the probability of even one false pass is 5%.

**What the threshold has to do**

$T_j$ is the test statistic of test $j$ and $m$ the number of tests. If none of the strategies leads, the largest statistic should stay at or below the threshold $c_m$ with probability $1 - \alpha$, where $\alpha$ = 5%. The product holds when the tests are independent, as Šidák (1967) shows. $F_{t_\nu}$ is the distribution function of Student's $t$. Source: [Šidák (1967)](https://doi.org/10.1080/01621459.1967.10482935).

$$
\Pr\Big(\max_{1 \le j \le m} T_j \le c_m\Big) = F_{t_\nu}(c_m)^m = 1 - \alpha \tag{1}
$$

**Threshold**

Solving (1) gives the threshold $c_m$. The degrees of freedom $\nu$ count the $n/b$ blocks of $b$ = 21 days in a sample of $n$ days as independent observations, which is AlphaLattice's own approximation. A model that forecasts further ahead uses longer blocks.

$$
c_m = F^{-1}_{t_\nu}\!\left((1 - \alpha)^{1/m}\right), \qquad \nu = \frac{n}{b} - 1 \tag{2}
$$

## Notes and limits

The calculation assumes that all tries are counted and independent. Positive correlation between tries makes the threshold conservative.

The sample must span at least 504 trading sessions and contain at least 4 blocks.

The count may omit tries from other studies or systems. The reported figures alone cannot reveal missing tries. Test the chosen version on fresh data from after the selection date.

## In AlphaLattice

- [strategy judge](../commands/strategy-judge.md) — `ranking` (For a model, in place of a strategy's lead.)
- [analyze table](../commands/analyze-table.md) — `in_words`, `found` (Where a curve of daily returns is held against luck.)

### Returns

The critical t value a result must exceed for the given number of tries.

## See also

[scipy.special.stdtrit](https://docs.scipy.org/doc/scipy/reference/generated/scipy.special.stdtrit.html)

## In Python

The sample covers nine years, or 2268 trading sessions. Compare the thresholds for one, ten and a hundred tries.

```python
from scipy.special import stdtrit

sessions, together, luck = 2268, 21, 0.05
for files in (1, 10, 100):
    print(files, f"{stdtrit(sessions / together - 1, (1 - luck) ** (1 / files)):.2f}")
```

```text
1 1.66
10 2.61
100 3.38
```

```python
bar(files: int, sessions: int, *, together: int = 21, by_luck: float = 0.05) -> float
```

The critical t value rises from 1.66 for one try to 2.61 for ten tries and 3.38 for a hundred.

## Sources

- [Šidák (1967). Rectangular Confidence Regions for the Means of Multivariate Normal Distributions. Journal of the American Statistical Association.](https://doi.org/10.1080/01621459.1967.10482935)
