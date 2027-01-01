# Equal-weight composite of the strongest factors

Is a fitted model better than simply averaging the best factors?

## The calculation

The factors most correlated with later returns over the years learned from are kept. One that points the wrong way is turned round. All get the same weight, and nothing else is fitted.

**Score**

$x_{i,j}$ is factor $j$ of row $i$, one stock on one day, and $y_i$ the return that followed. $\rho_j$ is their correlation over the rows learned from, with the means $\bar x_j$ and $\bar y$. $Q$ holds the $q$ factors whose $\rho_j$ is largest in size, and $\hat y_i$ is the score. $\operatorname{sign}$ is $1$ above zero and $-1$ below it.

$$
\hat y_i = \frac{1}{q} \sum_{j \in Q} \operatorname{sign}(\rho_j)\, x_{i,j}, \qquad \rho_j = \frac{\sum_i (x_{i,j} - \bar x_j)(y_i - \bar y)}{\sqrt{\sum_i (x_{i,j} - \bar x_j)^2 \sum_i (y_i - \bar y)^2}}
$$

### Examples

Four factors had correlations of 0.03, -0.05, 0.01 and 0.04 with later returns. A stock has the values 1, -2, 3 and 0.5. Three factors are kept.

Factors 1, 2 and 4 are kept, the second turned round. The stock's score is 1.17.

## Notes and limits

The factors kept matter about alike, and their direction holds on.

As many factors as it is to keep, over days whose later returns are known. A model file can do it in a few lines, and a study fits it too.

The factors kept are copies of one another, or the best of many was chosen by luck. The factors kept change from one fit to the next. Group factors that rank alike first, and take one from each group.

It is the control a fitted model has to beat, by the same reasoning as a portfolio of equal weights. On made-up panels with three factors that mattered alike, it ranked as well as ridge regression.

## In AlphaLattice

- [strategy judge](../commands/strategy-judge.md) — `ranking` (Where a model file learns this way.)

### Returns

A score for each stock: the mean of a few factors, each turned so that higher is better.

## In Python

```python
import numpy as np

correlation = np.array([0.03, -0.05, 0.01, 0.04])
factors = np.array([1.0, -2.0, 3.0, 0.5])
kept = np.argsort(-abs(correlation))[:3]
weights = np.sign(correlation[kept]) / 3
print(sorted((kept + 1).tolist()))
print(f"{weights @ factors[kept]:.2f}")
```

```text
[1, 2, 4]
1.17
```

```python
fit_rank_composite(*, parameters: RankCompositeParameters, ordered_feature_ids: tuple[str, ...], training_features: FloatArray, training_targets: FloatArray) -> RankCompositeFit
```

## Sources

- [DeMiguel, Garlappi, Uppal (2009). Optimal Versus Naive Diversification: How Inefficient is the 1/N Portfolio Strategy? Review of Financial Studies.](https://doi.org/10.1093/rfs/hhm075)
