# Lead–lag test

Does one stock tend to move before another?

Does one stock move first and another follow the day after? This tests every pair, in both orders, after allowing for what the second stock and the market did on the first day.

Take 3 stocks, which make 6 ordered pairs. In one of them, a move of 1% in the first is followed by 0.06% in the second, with a standard error of 0.025.

Let $\hat\beta$ be the slope and $\widehat{\mathrm{se}}(\hat\beta)$ its standard error. The t value is:

$$
T = \frac{\hat\beta}{\widehat{\mathrm{se}}(\hat\beta)} \qquad T = \frac{0.06}{0.025} = 2.4
$$

For a single pair the threshold is about 1.96, and this would pass. For all 6 it is about 2.63, and it does not.

## How to read the result

Even a significant lead is usually too small to pay for trading on it. A stock that trades seldom can seem to follow only because its last price of the day is old.

## The calculation

For every ordered pair, the second stock's return on the next day is regressed on the first stock's return today.

**Next day on today**

$r_{i,t}$ and $r_{j,t}$ are the simple returns of the two stocks on day $t$, and $r_{m,t}$ that of the market. The slope $\beta$ says how much stock $j$ moves the day after stock $i$ does. $\gamma$ and $\theta$ allow for what stock $j$ and the market did on day $t$, $a$ is the intercept and $e_{t+1}$ the error.

$$
r_{j,t+1} = a + \beta\, r_{i,t} + \gamma\, r_{j,t} + \theta\, r_{m,t} + e_{t+1} \tag{1}
$$

**Robust variance**

$X$ has the rows $x_t = (1, r_{i,t}, r_{j,t}, r_{m,t})$ and $\hat e_{t+1}$ is the residual of (1). $\hat C$ is the covariance matrix of the coefficients. White (1980) shows that it holds when some days are more volatile than others. Source: [White (1980)](https://doi.org/10.2307/1912934).

$$
\hat C = (X^{\top} X)^{-1} \Big( \sum_{t} \hat e_{t+1}^2\, x_t x_t^{\top} \Big) (X^{\top} X)^{-1} \tag{2}
$$

**Hypotheses**

The null hypothesis $H_0$ says that stock $i$ tells nothing of the next day of stock $j$, so that the slope $\beta$ is zero.

$$
H_0:\ \beta = 0, \qquad H_1:\ \beta \ne 0 \tag{3}
$$

**Rule of rejection**

$\widehat{\mathrm{se}}(\hat\beta)$, the standard error, is the root of the entry of $\hat C$ for $\beta$. Reject $H_0$ when the test statistic $T$ is further from zero than the threshold $c_{2m}$. $m$ counts every ordered pair and every other test, each in both directions.

$$
T = \frac{\hat\beta}{\widehat{\mathrm{se}}(\hat\beta)}, \qquad |T| > c_{2m} \tag{4}
$$

### Methods it uses

- [Threshold for multiple tests (Šidák)](bar-for-tries.md): After several tries, is the best result still statistically significant?

## Notes and limits

Both stocks close at the same time.

At least 630 common sessions are required.

Infrequent trading can create an apparent lag. The same stock appears to lag every other stock. Exclude that stock and rerun the test.

## In AlphaLattice

- [analyze table](../commands/analyze-table.md) — `found` (In a test of which moves first.)

### Returns

Whether one stock’s daily return helps explain the other stock’s next-day return.

## In Python

```python
moves_first(found: Table, column: str, market: Panel) -> Told
```

## Sources

- [White (1980). A Heteroskedasticity-Consistent Covariance Matrix Estimator and a Direct Test for Heteroskedasticity. Econometrica.](https://doi.org/10.2307/1912934)
