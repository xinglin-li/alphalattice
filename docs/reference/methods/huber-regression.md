# Huber regression

Can I weigh factors without a few wild returns deciding the weights?

## The calculation

A row that lies close to the fit counts by its squared error, as usual. A row that lies far off counts by the error itself, so that one extreme return cannot pull the weights far.

**What is made as small as it can be**

$y_i$ is the return that followed row $i$, one stock on one day, and $x_{i,j}$ its factor $j$. $\beta_0$ is the intercept and $\beta_j$ the weight of factor $j$. $\tau$ is the usual size of an error, found together with the weights. $\varphi$ counts an error $u$ of so many times that size: squared up to $\varepsilon$, in a straight line beyond it. $\lambda$ is a small penalty on the weights. Source: [Huber (1964)](https://doi.org/10.1214/aoms/1177703732).

$$
\begin{aligned} & \min_{\beta_0, \beta, \tau} \sum_{i=1}^{N} \left( \tau + \tau\, \varphi(u_i) \right) + \lambda \sum_{j} \beta_j^2 \\ & u_i = \frac{y_i - \beta_0 - \sum_j \beta_j x_{i,j}}{\tau} \\ & \varphi(u) = \begin{cases} u^2 & |u| < \varepsilon \\ 2 \varepsilon |u| - \varepsilon^2 & |u| \ge \varepsilon \end{cases} \end{aligned}
$$

### Examples

One row is off by 1 usual size, another by 10. The limit is 1.35 usual sizes.

The first counts 1.0 by either way. The second would count 100.0 by its square, and counts 25.2 here.

## Notes and limits

The extreme returns are noise and not the effect that is sought.

A model file learns this way with scikit-learn. A study can fit it too. The days it learns from must hold many more rows than factors.

The gain itself comes from a few extreme returns. The first names earn well above the rest while the ranking stays low. Compare it with ridge regression on the same days.

On made-up panels with one daily return in a hundred twenty times its usual size, its scores ranked later returns by 0.041 and those of ridge regression by 0.034. Without such days the two were the same.

## In AlphaLattice

- [strategy judge](../commands/strategy-judge.md) — `ranking` (Where a model file learns this way.)

### Returns

One weight for each factor, as in ridge regression, with less say for the rows that fit worst.

## See also

[sklearn.linear_model.HuberRegressor](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.HuberRegressor.html)

## In Python

```python
limit = 1.35
for error in (1, 10):
    square = error**2
    here = square if error < limit else 2 * limit * error - limit**2
    print(f"{square:.1f} {here:.1f}")
```

```text
1.0 1.0
100.0 25.2
```

```python
HuberLinearAdapter()
```

## Sources

- [Huber (1964). Robust Estimation of a Location Parameter. Annals of Mathematical Statistics.](https://doi.org/10.1214/aoms/1177703732)
