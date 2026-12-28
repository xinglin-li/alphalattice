# Šidák cutoff for multiple tries

After several tries, is the best result still statistically significant?

## In AlphaLattice

- [strategy judge](../commands/strategy-judge.md) — `ranking` (For a model, in place of a strategy's lead.)

## The calculation

The cutoff measures distance above zero in standard errors. The Šidák correction targets a 5% probability of at least one false positive across all tries. It uses Student’s t distribution with one fewer degree of freedom than the number of blocks in the sample.

```python
bar(files: 'int', sessions: 'int', *, together: 'int' = 21) -> 'float'
```

## Returns

The critical t value a result must exceed for the given number of tries.

## Notes and limits

The calculation assumes that all tries are counted and independent. Positive correlation between tries makes the cutoff conservative.

The sample must span at least 504 trading sessions and contain at least 4 blocks.

**Critical t value**

$$
c_m = F_{t_\nu}^{-1}\!\left((1 - \alpha)^{1/m}\right), \qquad \nu = \frac{n}{b} - 1
$$

m is the number of tries and n is the number of trading sessions. Each block spans b = 21 sessions by default. Models with longer forecast horizons may use longer blocks. The target error rate is α = 5%. F is the cumulative distribution function of Student’s t distribution with ν degrees of freedom.

The count may omit tries from other studies or systems.

The reported figures alone cannot reveal missing tries.

Test the chosen version on fresh data from after the selection date.

[Šidák (1967). Rectangular Confidence Regions for the Means of Multivariate Normal Distributions. Journal of the American Statistical Association. https://doi.org/10.1080/01621459.1967.10482935: Rectangular Confidence Regions for the Means of Multivariate Normal Distributions](https://doi.org/10.1080/01621459.1967.10482935)

## See also

[scipy.special.stdtrit](https://docs.scipy.org/doc/scipy/reference/generated/scipy.special.stdtrit.html)

## Examples

The sample covers nine years, or 2268 trading sessions. Compare the cutoffs for one, ten and a hundred tries.

```python docs-example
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

The critical t value rises from 1.66 for one try to 2.61 for ten tries and 3.38 for a hundred.
