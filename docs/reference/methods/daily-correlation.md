# Correlation of daily returns

How closely do the two daily return series move together?

Correlation tells you how closely two things move together, from -1 to 1. At 1 they rise and fall in step, at 0 one says nothing about the other, and at -1 they move in opposite directions.

Take two stocks over four days. One moved 1%, -2%, 1.5% and -0.5%, the other 0.4%, -1.1%, 0.8% and -0.1%.

Let $S_{12}$ be the sum of the products of both returns, each less its mean, and $S_{11}$ and $S_{22}$ the same sums for each stock alone. The correlation is:

$$
\hat\rho = \frac{S_{12}}{\sqrt{S_{11} S_{22}}} \qquad \hat\rho = \frac{3.85}{\sqrt{7.50 \times 2.02}} = 0.99
$$

The second stock moved only half as much, and the correlation is still near 1. It measures how alike the moves are, not how large.

## How to read the result

Holdings with a high correlation protect each other little. It does not say that one causes the other. A single extreme day can carry the figure, and correlations rise when markets fall.

## The calculation

The Pearson correlation of the daily returns on the days both have.

**Correlation**

$r_{1,t}$ and $r_{2,t}$ are the simple returns of the two on day $t$, over the $n$ days they share, and $\bar r_1$ and $\bar r_2$ their means. $\hat\rho$ lies between $-1$ and $1$.

$$
\hat\rho = \frac{\sum_{t=1}^{n} (r_{1,t} - \bar r_1)(r_{2,t} - \bar r_2)}{\sqrt{\sum_{t=1}^{n} (r_{1,t} - \bar r_1)^2 \sum_{t=1}^{n} (r_{2,t} - \bar r_2)^2}}
$$

## Notes and limits

The relationship is approximately linear.

Both series need returns for at least 60 common sessions.

A single extreme return can dominate the estimate. Check whether removing that day changes the correlation materially. Recalculate over a longer period.

This is a standard statistic. No specific paper is cited.

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `closest`, `groups`, `together_lately` (Where the holdings' prices are held.)
- [analyze relate](../commands/analyze-relate.md) — `correlation`

### Returns

A correlation from -1 to 1 that measures how closely the returns move together.

## See also

[numpy.corrcoef](https://numpy.org/doc/stable/reference/generated/numpy.corrcoef.html)

## In Python

Over five sessions, the second stock moves roughly half as much as the first, with small deviations.

```python
import numpy as np

first = np.array([1.0, -2.0, 1.5, -0.5, 0.8])
second = first / 2 + np.array([0.2, 0.1, -0.2, 0.1, -0.2])
print(f"{np.corrcoef(first, second)[0, 1]:.2f}")
```

```text
0.97
```

A correlation of 0.97 indicates close co-movement. It does not tell you that the second stock moved about half as much.
