# Ridge and elastic net regression

Can a weighted sum of factors rank the stocks?

## The calculation

The weights are chosen so that the scores come close to the returns that followed, while a penalty keeps them small. Ridge shrinks every weight. The elastic net also sets the weights of weak factors to zero.

**Ridge weights and score**

$x_{i,j}$ is factor $j$ of row $i$, one stock on one day, and $y_i$ the return that followed it. $\bar x_j$ and $d_j$ are the mean and the spread of factor $j$ over the rows learned from, and $Z$ is the table of the $z_{i,j}$. $\lambda$ is the penalty, $I$ the identity matrix, $\hat\beta_j$ the weight of factor $j$ and $\hat y_i$ the score. Source: [Hoerl, Kennard (1970)](https://doi.org/10.1080/00401706.1970.10488634).

$$
\hat\beta = (Z^\top Z + \lambda I)^{-1} Z^\top (y - \bar y), \qquad \hat y_i = \bar y + \sum_{j} \hat\beta_j z_{i,j}, \qquad z_{i,j} = \frac{x_{i,j} - \bar x_j}{d_j} \tag{1}
$$

**Elastic net weights**

$N$ is the number of rows and $g_j$ what factor $j$ still explains beside the others. Where it stays under $\theta \lambda$, the weight is zero. $\theta$ splits the penalty between dropping factors and shrinking them. $\kappa$ sets its strength as a share of the penalty that would drop every factor. The weights are worked out in turn until they settle. $\operatorname{sign}$ is $1$ above zero and $-1$ below it. Source: [Zou, Hastie (2005)](https://doi.org/10.1111/j.1467-9868.2005.00503.x).

$$
\hat\beta_j = \frac{\operatorname{sign}(g_j) \max(|g_j| - \theta \lambda,\, 0)}{\frac{1}{N} \sum_{i} z_{i,j}^2 + (1 - \theta) \lambda}, \qquad g_j = \frac{1}{N} \sum_{i=1}^{N} z_{i,j} \Big( y_i - \bar y - \sum_{k \ne j} \hat\beta_k z_{i,k} \Big), \qquad \lambda = \frac{\kappa}{\theta} \max_{j} \Big| \frac{1}{N} \sum_{i=1}^{N} z_{i,j} (y_i - \bar y) \Big| \tag{2}
$$

### Examples

Two factors are nearly the same. The return follows the first with a weight of 1, plus noise. There are 60 rows.

Without a penalty the weights are -10.7 and 11.6, which nearly cancel. Ridge gives 0.4 and 0.5, close to the true total of 1.

## Notes and limits

A higher factor value adds the same amount to the score everywhere along its range.

A model file learns this way with scikit-learn. A study can fit it too. The days it learns from must hold many more rows than factors.

The effect turns round: the middle does best, or a factor matters only beside another. The ranking stays near zero although a sort by groups shows a difference. Try a model of trees, or write the turned factor as a column of its own.

On made-up panels of 400 stocks where three of 12 factors led by a straight line, both found a planted correlation of 0.03 in at least 90% of the runs. Where the effect was curved, or came only from two factors together, they found nothing, however strong it was.

## In AlphaLattice

- [strategy judge](../commands/strategy-judge.md) — `ranking` (Where a model file learns this way.)

### Returns

One weight for each factor, and a score for each stock: the sum of its factor values times those weights.

## See also

[sklearn.linear_model.Ridge](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.Ridge.html) · [sklearn.linear_model.ElasticNet](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.ElasticNet.html)

## In Python

```python
import numpy as np

rng = np.random.default_rng(7)
first = rng.normal(size=60)
both = np.column_stack((first, first + rng.normal(0, 0.01, 60)))
earned = first + rng.normal(size=60)
both -= both.mean(axis=0)
for penalty in (0, 1):
    held = both.T @ both + penalty * np.eye(2)
    print(np.linalg.solve(held, both.T @ earned).round(1))
```

```text
[-10.7  11.6]
[0.4 0.5]
```

```python
fit_regularized_linear(*, parameters: RegularizedLinearParameters, training_features: FloatArray, training_targets: FloatArray, prediction_features: FloatArray) -> RegularizedLinearFit
```

## Sources

- [Hoerl, Kennard (1970). Ridge Regression: Biased Estimation for Nonorthogonal Problems. Technometrics.](https://doi.org/10.1080/00401706.1970.10488634)
- [Zou, Hastie (2005). Regularization and Variable Selection Via the Elastic Net. Journal of the Royal Statistical Society: Series B.](https://doi.org/10.1111/j.1467-9868.2005.00503.x)
