# Effective risk directions (principal component analysis)

How many distinct directions account for the portfolio’s risk?

Many holdings often move along a few common lines, such as the whole market or one industry. This counts how many separate directions the risk of a portfolio really has.

Take a portfolio with 80% of its variance along one direction and 20% along another.

Let $P_g$ be the share of direction $g$ in the variance. The effective number of directions is:

$$
N_{\mathrm{eff}} = \frac{1}{\sum_g P_g^2} \qquad N_{\mathrm{eff}} = \frac{1}{0.8^2 + 0.2^2} = 1.47
$$

Two directions of equal weight would give 2.

## How to read the result

Close to 1 means that one force, usually the market, drives nearly everything. That is normal for a portfolio of stocks alone. Compare the two halves of the history to see whether it has changed.

## In the example

In the example workspace, the portfolio of 114 companies has 1.04 effective directions. The largest accounts for 98% of its variance.

## The calculation

Principal components split the daily returns of the holdings, over at most 2,520 trading days, into directions that do not move together. Each direction is weighed by its share of the portfolio's variance. The two halves of the history are also given on their own when each is long enough.

**Effective number of directions**

$\hat\Sigma$ is the sample covariance matrix of daily holding returns, with eigenvalues $\lambda_j$ and eigenvectors $v_j$, and $w$ holds the weights. Components whose eigenvalues reach 99% of the largest in their group form one direction $g$. $P_g$ is its share of the portfolio's variance, and $N_{\mathrm{eff}}$ the number of equal directions that would be as spread out. Source: [Pearson (1901)](https://doi.org/10.1080/14786440109462720).

$$
P_g = \frac{\sum_{j \in g} \lambda_j\, (v_j^{\top} w)^2}{w^{\top} \hat\Sigma\, w}, \qquad N_{\mathrm{eff}} = \frac{1}{\sum_g P_g^2}
$$

## Notes and limits

Correlations between holdings are stable over the sample.

The number of sessions with returns for every holding must be at least 252 and at least twice the number of holdings.

Correlations can rise sharply during market declines. The estimates for the two halves of the sample differ substantially. Check the estimate for the more recent half.

AlphaLattice uses the inverse sum of squared shares. Later studies use entropy instead.

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `directions` (Once every holding has prices on enough sessions together.)

### Returns

The effective number of independent risk directions in the portfolio. For stocks it is usually close to 1, and it is not the number of unrelated holdings.

## See also

[sklearn.decomposition.PCA](https://scikit-learn.org/stable/modules/generated/sklearn.decomposition.PCA.html) · [Exact PCA and probabilistic interpretation](https://scikit-learn.org/stable/modules/decomposition.html#exact-pca-and-probabilistic-interpretation)

## In Python

Four holdings each have a weight of 25%. Three move together perfectly and the fourth moves independently.

```python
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

```python
directions(prices: PriceHistory, weights: Array, names: Sequence[str]) -> dict[str, Any]
```

The three correlated holdings account for 90% of portfolio variance. The four holdings represent 1.22 effective risk directions.

## Sources

- [Pearson (1901). On lines and planes of closest fit to systems of points in space. The London, Edinburgh, and Dublin Philosophical Magazine.](https://doi.org/10.1080/14786440109462720)
