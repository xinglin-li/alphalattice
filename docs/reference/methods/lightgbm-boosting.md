# LightGBM with strong penalties

Which boosted trees does a study fit for a large list?

## The calculation

Trees are added one after another as in gradient boosting. A group moves the score only when what it leaves unexplained passes a threshold, and the more stocks it holds, the more of that it may add. Each tree sees a random part of the factors. Training stops after at most 500 trees.

**Score after each tree**

$y_l$ is the return that followed row $l$, one stock on one day. $L_k(i)$ holds the rows that tree $k$ puts into one group with row $i$, and $|L_k(i)|$ counts them. $R$ is what the trees before left unexplained in that group. $\lambda_1$ is the threshold, $\lambda_2$ the divisor's penalty and $\eta$ the step. $\hat y_i^{(0)}$ is the mean return, and $\hat y_i^{(k)}$ the score after $k$ trees. Where each tree also sees a random part of the rows, the sums run over that part. $\operatorname{sign}$ is $1$ above zero and $-1$ below it. Source: [Ke, Meng, Finley, Wang, Chen, Ma, Ye, Liu (2017)](https://proceedings.neurips.cc/paper/2017/hash/6449f44a102fde848669bdd9eb6b76fa-Abstract.html).

$$
\hat y_i^{(k)} = \hat y_i^{(k-1)} + \eta\, \frac{\operatorname{sign}(R) \max(|R| - \lambda_1,\, 0)}{|L_k(i)| + \lambda_2}, \qquad R = \sum_{l \in L_k(i)} \left( y_l - \hat y_l^{(k-1)} \right)
$$

### Examples

A group of 100 stocks leaves a total of 30 points unexplained. The threshold is 10, the penalty in the divisor 100 and the step 0.05.

Without penalties the group would call for 0.30 points a stock. The penalties leave 0.10, of which this tree adds 0.005.

## Notes and limits

The shape found in the past holds on in the years that follow.

A study fits it. A model file of one's own cannot open this library; histogram gradient boosting is the nearest there.

The effect is weak and straight. Ridge regression ranks the same days as well or better. Keep the linear model.

The penalties are far above the library's own, since returns are mostly noise. On made-up panels of 400 stocks it found two factors that matter only together in 45% of the runs at a planted correlation of 0.03, against 32% for histogram boosting. A straight effect of that size it found in 52%, against 90% for ridge regression.

## In AlphaLattice

- `study summary` — `result` (In a study whose model uses it.)
- `study verify` — `result` (In a study whose model uses it.)

### Returns

A score for each stock from boosted trees whose small groups are held back twice, by a threshold and by a divisor.

## In Python

```python
total, stocks = 30.0, 100
soft, extra, step = 10, 100, 0.05
leaf = max(total - soft, 0) / (stocks + extra)
print(f"{total / stocks:.2f}")
print(f"{leaf:.2f}")
print(f"{step * leaf:.3f}")
```

```text
0.30
0.10
0.005
```

```python
DynamicPanelLightGBMAdapter()
```

## Sources

- [Ke, Meng, Finley, Wang, Chen, Ma, Ye, Liu (2017). LightGBM: A Highly Efficient Gradient Boosting Decision Tree. Advances in Neural Information Processing Systems.](https://proceedings.neurips.cc/paper/2017/hash/6449f44a102fde848669bdd9eb6b76fa-Abstract.html)
