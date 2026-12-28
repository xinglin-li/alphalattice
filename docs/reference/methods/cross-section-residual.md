# Cross-sectional residuals

How much of the score remains after accounting for industry?

A bank and a chip maker differ in many ways before any signal speaks. This takes out what a stock owes to its industry, its size or any other trait you name, and keeps what is its own.

Take a stock with a score of 1.8. Judging by its industry and size, a stock like it would score 1.5 on that day.

Let $y$ be the score and $\hat y$ the score expected from the traits. The residual is:

$$
\hat e = y - \hat y \qquad \hat e = 1.8 - 1.5 = 0.3
$$

## How to read the result

Above zero, the stock scores higher than others like it. Use the residual in place of the score to compare stocks fairly across industries. With only a few stocks in a group, the expected score is rough, and so is the residual.

## The calculation

Each day, the values of all stocks are regressed on the groups and numbers you name. The residuals are kept.

**Residuals of one day**

On day $t$, $y_t$ holds the values of all stocks and $X_t$ the columns to take out: a constant, each number less its mean, and one column for each group but the first. $\hat e_t$ is what they leave.

$$
\hat e_t = y_t - X_t \left( X_t^{\top} X_t \right)^{-1} X_t^{\top} y_t
$$

## Notes and limits

The specified effects enter linearly within each day.

Each session needs at least twice as many stocks as columns in the regression design matrix.

Some groups contain few stocks. Some dates have no residuals. Try sorting stocks within each industry.

AlphaLattice fits one regression per day without testing significance. No specific paper is cited.

## In AlphaLattice

- [analyze table](../commands/analyze-table.md) — `table`, `first_rows` (Where a step takes an industry or a measure out.)

### Returns

The part of each score that the specified variables do not explain.

## See also

[numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html)

## In Python

```python
left(found: Table, column: str, of: Sequence[str], name: str) -> Table
```
