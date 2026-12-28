# Clustering holdings by correlation (average linkage)

Which holdings tend to move together?

This gathers the holdings that have moved together, whatever their industry label says. A large group is one bet, even when it holds many names.

Take two groups of two stocks each. The four correlations between them are 0.5, 0.3, 0.6 and 0.4.

Let $\hat\rho_{ij}$ be the correlation of stock $i$ in one group with stock $j$ in the other. The mean between the groups is:

$$
\bar\rho = \frac{1}{|g|\,|h|} \sum_{i \in g} \sum_{j \in h} \hat\rho_{ij} \qquad \bar\rho = \frac{0.5 + 0.3 + 0.6 + 0.4}{2 \times 2} = 0.45
$$

That is above 0.4, so the two groups become one.

## How to read the result

Look at the share of risk of each group and at the industries in it. A group that crosses industries shows a link the labels hide. Groups come from the last year alone and can change.

## In the English example

In the example workspace, the largest group holds 17 companies. It has 19.4% of the money and 32.4% of the risk.

## The calculation

The two groups whose holdings move most alike over the last 252 trading days are joined, again and again, until no two are alike enough.

**Mean correlation of two groups**

$\hat\rho_{ij}$ is the correlation of the daily returns of holdings $i$ and $j$, and $|g|$ the number of holdings in group $g$. Starting from one group for each holding, the two groups $g$ and $h$ with the largest $\bar\rho_{gh}$ become one, for as long as it is 0.4 or more.

$$
\bar\rho_{gh} = \frac{1}{|g|\, |h|} \sum_{i \in g} \sum_{j \in h} \hat\rho_{ij}
$$

### Methods it uses

- [Correlation of daily returns](daily-correlation.md): How closely do the two daily return series move together?

## Notes and limits

Correlations over the last year remain representative over the next month.

The calculation requires more than 21 sessions. It excludes holdings with gaps in their price history.

Holdings may move together only briefly. The average correlation within a group is close to the threshold. Recheck pairwise correlations over a longer period.

The paper groups stocks by correlation. AlphaLattice uses average linkage and sets the threshold.

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `groups` (Where the holdings' prices are held.)

### Returns

Groups of holdings with similar daily return patterns.

## See also

[scipy.cluster.hierarchy.linkage](https://docs.scipy.org/doc/scipy/reference/generated/scipy.cluster.hierarchy.linkage.html)

## In Python

```python
groups(known: NDArray[np.intp], tie: Array, held: Held, shares: Array) -> list[dict[str, Any]]
```

## Sources

- [Mantegna (1999). Hierarchical structure in financial markets. The European Physical Journal B.](https://doi.org/10.1007/s100510050929)
