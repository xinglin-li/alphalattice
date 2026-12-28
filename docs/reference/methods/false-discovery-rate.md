# False discovery rate control (Benjamini–Yekutieli)

Which factors remain significant after testing many together?

Test fifty factors that predict nothing, and two or three will look good by chance. This rule tightens the limit on each p-value, so that among the factors that pass, only a small share is expected to be false.

Take four factors with p-values of 0.001, 0.020, 0.030 and 0.500. Tested alone, the first three would pass at 5%.

Let $m$ be the number of factors, $h_m$ the sum of $1/i$ up to $m$, and $\alpha$ = 5%. The factor of rank $k$ is held to the limit:

$$
\frac{k\, \alpha}{m\, h_m} \qquad \frac{1 \times 0.05}{4 \times 2.08} = 0.006 \qquad \frac{2 \times 0.05}{4 \times 2.08} = 0.012
$$

The first p-value, 0.001, is within its limit and passes. The second, 0.020, is not, and neither are the others.

## How to read the result

The adjusted p-value of a factor is what to compare with 5%. A factor that fails may still have a weak effect, since the rule is strict. It works only if every factor you tested is counted.

## In the English example

In the example workspace, 53 factors were tested against the next month's return and 0 passed. The strongest had an adjusted p-value of 1.00.

## The calculation

The p-values of all factors tested are put in order, and each is held to a limit that depends on its rank. The rule holds whatever the dependence between the tests. The group return spread is left out of it.

**How many factors pass**

$p_{(k)}$ is the $k$-th smallest $p$-value among $m$ tests, one for each factor, and $\alpha$ = 5% the level of false findings allowed. $h_m$, the sum of $1/i$, allows for any dependence between the tests. The factors ranked first to $k^{*}$ pass. If no $k$ satisfies the condition, none does. Source: [Benjamini, Yekutieli (2001)](https://doi.org/10.1214/aos/1013699998).

$$
k^{*} = \max\left\{ k : p_{(k)} \le \frac{k\, \alpha}{m\, h_m} \right\}, \qquad h_m = \sum_{i=1}^{m} \frac{1}{i} \tag{1}
$$

**Adjusted p-value**

$\tilde p_{(k)}$ is the smallest level at which the factor of rank $k$ would pass, taken over all ranks $j \ge k$, with $p_{(j)}$, $m$ and $h_m$ from (1). A factor passes when it is $\alpha$ or less.

$$
\tilde p_{(k)} = \min\left\{ 1,\ \min_{j \ge k} \frac{m\, h_m\, p_{(j)}}{j} \right\} \tag{2}
$$

## Notes and limits

The calculation includes every factor tested in the study.

At least one factor.

The conservative threshold can exclude weak but genuine signals. A factor can have a positive rank correlation and still fail the test. Specify a smaller set of factors before examining results.

## In AlphaLattice

- `study summary` — `result`
- `study verify` — `result`
- `trial run` — `comparison`
- `trial show` — `comparison`

### Returns

The factors that pass after adjusting for multiple tests.

## See also

[statsmodels.stats.multitest.multipletests](https://www.statsmodels.org/stable/generated/statsmodels.stats.multitest.multipletests.html) · [Multiple Tests and Multiple Comparison Procedures](https://www.statsmodels.org/stable/stats.html#multiple-tests-and-multiple-comparison-procedures)

## In Python

The four factors have p-values of 0.001, 0.020, 0.030 and 0.500.

```python
from statsmodels.stats.multitest import multipletests

alpha = 0.05
passed, adjusted, *_ = multipletests([0.001, 0.020, 0.030, 0.500], alpha, "fdr_by")
print(passed.tolist())
print([round(float(one), 3) for one in adjusted])
```

```text
[True, False, False, False]
[0.008, 0.083, 0.083, 1.0]
```

```python
benjamini_yekutieli(p_values: tuple[tuple[str, float], ...]) -> dict[str, float]
```

Only the first factor passes, with an adjusted p-value of 0.008. The factor with a p-value of 0.020 would pass alone. Its adjusted p-value rises to 0.083 when all four are tested together.

## Sources

- [Benjamini, Yekutieli (2001). The Control of the False Discovery Rate in Multiple Testing Under Dependency. The Annals of Statistics.](https://doi.org/10.1214/aos/1013699998)
