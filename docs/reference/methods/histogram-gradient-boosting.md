# Histogram gradient boosting

Does a factor work in a curve, or only beside another factor?

## The calculation

The model begins with the mean return. Each tree then splits the rows by their factor values and adds a small part of what the trees before it left unexplained. Factor values are first put into bins, which makes the search for a split quick.

**Score after each tree**

$y_i$ is the return that followed row $i$, one stock on one day, and $\bar y$ the mean over the rows learned from. $L_k(i)$ holds the rows that tree $k$ puts into one group with row $i$, and $|L_k(i)|$ counts them. $\hat y_i^{(k)}$ is the score after $k$ trees. $\eta$ is the step, how much of each tree is taken, and $\lambda$ holds small groups back.

$$
\hat y_i^{(0)} = \bar y, \qquad \hat y_i^{(k)} = \hat y_i^{(k-1)} + \eta\, \frac{\sum_{l \in L_k(i)} \left( y_l - \hat y_l^{(k-1)} \right)}{|L_k(i)| + \lambda}
$$

### Examples

A third of the stocks, at both ends of a factor, earn 3 points, and the middle nothing, so the mean is 1. A line sees no difference between low and high. Each tree takes 0.1 of what is left.

For the ends the score is 1.20 after the first tree and 2.92 after 30 trees.

## Notes and limits

The shape found in the past holds on, and there are enough rows in each group to see it.

A model file learns this way with scikit-learn. A study can fit it too. The days it learns from must hold many more rows than factors.

The effect is weak and straight, or the list and the years are short. It fits the years it learned from far better than the ones that follow. Hold it against ridge regression on the same days, and keep the simpler one unless this one leads.

The trees are those of scikit-learn. On made-up panels of 400 stocks, a curved effect with a planted correlation of 0.06 was found in every run, where the linear models saw nothing. A straight one of 0.03 was found in 82% of the runs, against 90% for ridge regression.

## In AlphaLattice

- [strategy judge](../commands/strategy-judge.md) — `ranking` (Where a model file learns this way.)

### Returns

A score for each stock, the sum of many small trees that each sort stocks into groups by their factors.

## See also

[sklearn.ensemble.HistGradientBoostingRegressor](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.HistGradientBoostingRegressor.html)

## In Python

```python
mean, ends, step = 1, 3, 0.1
score = mean
for tree in range(1, 31):
    score += step * (ends - score)
    if tree in (1, 30):
        print(f"{score:.2f}")
```

```text
1.20
2.92
```

```python
HistGradientBoostingAdapter()
```
