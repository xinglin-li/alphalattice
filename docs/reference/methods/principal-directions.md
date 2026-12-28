# Effective risk directions (principal component analysis)

How many distinct directions account for the portfolio’s risk?

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `directions` (Once every holding has prices on enough sessions together.)

## The calculation

Apply principal component analysis to at most 2,520 sessions of daily holding returns. Compute each component’s share of portfolio variance using current weights. Combine components whose eigenvalues reach at least 99% of the largest in their group. The effective count is the reciprocal of the sum of squared group shares. Report each half of the history separately when enough data are available.

```python
directions(prices: 'PriceHistory', weights: 'Array', names: 'Sequence[str]') -> 'dict[str, Any]'
_direction_shares(daily: 'Array', weights: 'Array') -> 'dict[str, float | int] | None'
```

## Returns

The effective number of independent risk directions in the portfolio.

## Notes and limits

Correlations between holdings are stable over the sample.

The number of sessions with returns for every holding must be at least 252 and at least twice the number of holdings.

**Effective number of risk directions**

$$
N = \frac{1}{\sum_k p_k^2}, \qquad p_k = \frac{\lambda_k (v_k^{\top} w)^2}{w^{\top} S w}
$$

S is the covariance matrix of daily holding returns. Its eigenvalues are λₖ and its eigenvectors are vₖ. The weights are w, and pₖ is the share of portfolio variance in direction k. Add the shares of components whose eigenvalues are at least 99% of the largest in their group.

Correlations can rise sharply during market declines.

The estimates for the two halves of the sample differ substantially.

Check the estimate for the more recent half.

AlphaLattice uses the inverse sum of squared shares. Later studies use entropy instead.

[Pearson (1901). On lines and planes of closest fit to systems of points in space. The London, Edinburgh, and Dublin Philosophical Magazine. https://doi.org/10.1080/14786440109462720: On lines and planes of closest fit to systems of points in space](https://doi.org/10.1080/14786440109462720)

## See also

[sklearn.decomposition.PCA](https://scikit-learn.org/stable/modules/generated/sklearn.decomposition.PCA.html) · [Exact PCA and probabilistic interpretation](https://scikit-learn.org/stable/modules/decomposition.html#exact-pca-and-probabilistic-interpretation)

## Examples

Four holdings each have a weight of 25%. Three move together perfectly and the fourth moves independently.

```python docs-example
import numpy as np

alike = np.array([[1, 1, 1, 0], [1, 1, 1, 0], [1, 1, 1, 0], [0, 0, 0, 1.0]])
weights = np.full(4, 0.25)
roots, ways = np.linalg.eigh(alike)
part = roots * (ways.T @ weights) ** 2
part /= part.sum()
print(f"{part.max():.0%}")
print(f"{1 / (part @ part):.2f}")
```

```text
90%
1.22
```

The three correlated holdings account for 90% of portfolio variance. The four holdings represent 1.22 effective risk directions.
