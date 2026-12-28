# What a signal adds beyond known factors

Does the score contain information beyond the factors already in the analysis?

A new signal may only repeat what is known, such as past returns or company size in other words. This takes away what known factors already say and shows how much of the signal's link to returns is left.

Take a signal whose rank correlation with later returns is 0.05. The part of it that known factors explain accounts for 0.04.

Let $\rho$ be the correlation of the signal and $\rho_{\mathrm{known}}$ the part that known factors explain. What remains is:

$$
\rho^{\perp} = \rho - \rho_{\mathrm{known}} \qquad \rho^{\perp} = 0.05 - 0.04 = 0.01
$$

Four fifths of what this signal knew was known before.

## How to read the result

If little is left, the signal adds nothing to factors you already have, however good it looks alone. If much is left, test it as a strategy. The mix of factors is linear, so a signal that only bends a known factor can still seem new.

## The calculation

On one day a month, the part of a score's ranking that known factors explain is taken out. What is left is compared with the ranking of the returns that follow.

**Part that known factors explain**

On day $t$, $\tilde u_t$ holds the ranks of $N_t$ stocks by score and $\tilde Z_t$ their ranks on each known factor, both less their means. $\hat u_t$ is the part of the score that a linear mix of the factors gives. $I$ is the identity matrix, and $\lambda$, a millionth, keeps the fit stable when factors are nearly alike.

$$
\hat u_t = \tilde Z_t \left( \tilde Z_t^{\top} \tilde Z_t + \lambda N_t I \right)^{-1} \tilde Z_t^{\top} \tilde u_t \tag{1}
$$

**Rank correlation that remains**

$\tilde v_t$ holds the ranks by the return that follows, less their mean. $\rho_t^{\perp}$ is the part of the score's rank correlation that is left once (1) is taken away. Its mean over the months is tested with the block standard error.

$$
\rho_t^{\perp} = \frac{(\tilde u_t - \hat u_t)^{\top} \tilde v_t}{\lVert \tilde u_t \rVert\, \lVert \tilde v_t \rVert} \tag{2}
$$

### Methods it uses

- [Rank information coefficient (rank IC)](rank-correlation.md): Do higher scores tend to precede higher returns?
- [Block standard error of the mean](block-error.md): How much sampling uncertainty is there in the daily mean?
- [Threshold for multiple tests (Šidák)](bar-for-tries.md): After several tries, is the best result still statistically significant?

## Notes and limits

The model uses a linear combination of known factor ranks to explain the score’s rank.

The test requires at least 30 months of data. On each date used, the number of stocks must be at least twice the number of factors.

Known factors explain nearly all the variation in the score’s rank. The result reports the share explained by those factors and gives no verdict. Identify which known factor the score duplicates.

This measures the part of the score’s rank correlation with subsequent returns that known factors do not explain. A small ridge penalty stabilizes the fit when factors are nearly identical.

## In AlphaLattice

- [analyze table](../commands/analyze-table.md) — `found` (In a sort that asks what our factors leave.)

### Returns

An indication of whether the score adds information or repeats a known factor.

## In Python

```python
beyond(signal: Panel, came: Panel, found: Table, factors: Iterable[FactorDay], spans: int) -> Told
```
