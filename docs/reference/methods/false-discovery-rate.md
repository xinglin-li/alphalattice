# False discovery rate control (Benjamini–Yekutieli)

Which factors remain significant after testing many together?

## In AlphaLattice

- `study summary` — `result`
- `study verify` — `result`
- `trial run` — `comparison`
- `trial show` — `comparison`

## The calculation

Sort all factors by the p-value of their rank correlation. Exclude the group return spread from this calculation. For rank k, multiply 5% by k divided by the number of factors, then divide by the sum of the reciprocal ranks. The rule allows arbitrary dependence among tests.

```python
benjamini_yekutieli(p_values: 'tuple[tuple[str, float], ...]') -> 'dict[str, float]'
```

## Returns

The factors that pass after adjusting for multiple tests.

## Notes and limits

The calculation includes every factor tested in the study.

At least one factor.

**Cutoff condition at rank k**

$$
p_{(k)} \le \frac{k}{m \sum_{i=1}^{m} 1/i}\, \alpha
$$

Sort the p-values in ascending order. Here m is the number of factors and α = 5%. Find the largest k that satisfies the inequality. All factors through rank k pass.

The conservative cutoff can exclude weak but genuine signals.

A factor can have a positive rank correlation and still fail the test.

Specify a smaller set of factors before examining results.

[Benjamini, Yekutieli (2001). The Control of the False Discovery Rate in Multiple Testing Under Dependency. The Annals of Statistics. https://doi.org/10.1214/aos/1013699998: The Control of the False Discovery Rate in Multiple Testing Under Dependency](https://doi.org/10.1214/aos/1013699998)

## See also

[statsmodels.stats.multitest.multipletests](https://www.statsmodels.org/stable/generated/statsmodels.stats.multitest.multipletests.html) · [Multiple Tests and Multiple Comparison Procedures](https://www.statsmodels.org/stable/stats.html#multiple-tests-and-multiple-comparison-procedures)

## Examples

The four factors have p-values of 0.001, 0.020, 0.030 and 0.500.

```python docs-example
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

Only the first factor passes, with an adjusted p-value of 0.008. The factor with a p-value of 0.020 would pass alone. Its adjusted p-value rises to 0.083 when all four are tested together.
