# Test for a difference in conditional returns

Do subsequent returns differ when the condition holds?

Do stocks do better after some event, such as a new high? To answer, they must be compared with other stocks on the same days, since the whole market may have risen.

Take a condition tested over five years. Stocks that met it returned 1.4% over the month that followed, and the others 0.9%. The standard error of the difference is 0.3 points.

Let $\bar d$ be the mean difference and $\widehat{\mathrm{se}}(\bar d)$ its standard error. The t value is:

$$
T = \frac{\bar d}{\widehat{\mathrm{se}}(\bar d)} \qquad T = \frac{1.4 - 0.9}{0.3} = 1.67
$$

The threshold is 2.00, so the difference may be chance. The test would reliably find only a difference of 0.9 points or more.

## How to read the result

Not significant does not mean no effect; look at the smallest difference the test could have found. A significant one may come from another trait of the stocks that met the condition, such as their size.

## The calculation

On each day, the return that followed is compared between the stocks that met a condition and the others.

**Difference on each day**

$\bar y_{1,t}$ is the mean return that followed for the stocks that met the condition on day $t$, and $\bar y_{0,t}$ that of the others. $d_t$ is the difference and $\bar d$ its mean over $n$ days. For a single stock, its days with the condition are set against its other days.

$$
d_t = \bar y_{1,t} - \bar y_{0,t}, \qquad \bar d = \frac{1}{n} \sum_{t=1}^{n} d_t \tag{1}
$$

**Hypotheses**

The null hypothesis $H_0$ says that the condition makes no difference to the expected return. The alternative $H_1$ allows a difference either way.

$$
H_0:\ \mathbb{E}[d_t] = 0, \qquad H_1:\ \mathbb{E}[d_t] \ne 0 \tag{2}
$$

**Rule of rejection**

$T$ is the test statistic and $\widehat{\mathrm{se}}(\bar d)$ the block standard error. Reject $H_0$ when $|T|$ exceeds the threshold $c_{2m}$ for $m$ tests, each read in both directions.

$$
T = \frac{\bar d}{\widehat{\mathrm{se}}(\bar d)}, \qquad |T| > c_{2m} \tag{3}
$$

**Smallest difference it could see**

$\delta_{\min}$ is the true difference that this test would find four times in five. $\Phi^{-1}$ is the standard normal quantile function. When nothing is found, effects smaller than this remain possible.

$$
\delta_{\min} = \left( c_{2m} + \Phi^{-1}(4/5) \right) \widehat{\mathrm{se}}(\bar d) \tag{4}
$$

### Methods it uses

- [Block standard error of the mean](block-error.md): How much sampling uncertainty is there in the daily mean?
- [Threshold for multiple tests (Šidák)](bar-for-tries.md): After several tries, is the best result still statistically significant?

## Notes and limits

The two groups differ only in whether they meet the condition.

A verdict requires at least 630 sessions.

Few sessions may meet the condition. The minimum detectable difference exceeds a plausible effect. Report the result as inconclusive.

The calculation compares two means and preserves trading-day order.

## In AlphaLattice

- [analyze table](../commands/analyze-table.md) — `found` (In a test of a condition.)

### Returns

The difference in mean forward returns between the two groups and its significance.

## In Python

```python
test(found: Table, when: str, outcome: str) -> Told
apart(some: Panel, others: Panel, spans: int) -> Mean | None
```
