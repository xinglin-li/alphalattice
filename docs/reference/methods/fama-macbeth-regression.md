# Daily cross-sectional regression (Fama–MacBeth)

Does the signal still explain forward returns with size, beta or industry held fixed?

Two things often go together, such as past return and company size. This method asks what one of them says about later returns while the other is held fixed. It fits one regression a day and averages the slopes.

Take three days on which the slope on the signal, with size held fixed, was 0.10, -0.02 and 0.07.

Let $\hat\beta_t$ be the slope of day $t$ and $n$ the number of days. The result is their mean:

$$
\bar\beta = \frac{1}{n} \sum_{t=1}^{n} \hat\beta_t \qquad \bar\beta = \frac{0.10 - 0.02 + 0.07}{3} = 0.05
$$

A stock one standard deviation higher on the signal then returned 0.05 standard deviations more, compared with stocks of the same size.

## How to read the result

Compare the slope with and without the controls. If it shrinks to nothing, the controls explain the signal. If it hardly changes, the signal says something of its own. A control that is almost the same as the signal makes both slopes unreliable.

## The calculation

Each day, use rows with every input present. Center and scale numeric columns by their daily means and population standard deviations. Fit by least squares, with word controls encoded as group indicators. Average the signal slopes with equal weight per usable session. The slope gives the change in daily forward-return standard deviations for a one-standard-deviation increase in the signal at fixed controls. Each group effect is relative to the displayed reference, over days with both groups. Refit the signal alone on the same rows and days for the unadjusted slope. The signed ratio can exceed one or be negative and is unstable when the unadjusted slope is close to zero.

**Regression on each day, and the mean slope**

For stock $i$ on day $t$, $y_{i,t}$ is the return that follows, $x_{i,t}$ the signal and $Z_{i,t}$ the controls. $z(\cdot)$ takes away the day's mean and divides by its standard deviation. $a_t$ is the intercept, $\beta_t$ the slope on the signal, $\gamma_t$ the slopes on the controls and $e_{i,t}$ the residual. $\bar\beta$ is the mean of the slopes over the $n$ days fitted. Fama and MacBeth (1973) average slopes in this way; the daily scaling is AlphaLattice's. Source: [Fama, MacBeth (1973)](https://doi.org/10.1086/260061).

$$
z(y_{i,t}) = a_t + \beta_t\, z(x_{i,t}) + \gamma_t^{\top} Z_{i,t} + e_{i,t}, \qquad \bar\beta = \frac{1}{n} \sum_{t=1}^{n} \hat\beta_t
$$

## Notes and limits

The conditional relationship is approximately linear within each session. Predictor values and row selection are known by the close. Today's industry labels can misclassify historical observations.

Each day needs at least 30 complete names and twice as many names as design columns, including the intercept and group indicators.

A predictor varies little after controlling for the others or the fit rests on few usable sessions. The refusal names predictors with a median daily R² of at least 0.99. The answer counts skipped days, and withholds the verdict when the remaining series cannot support it. Remove redundant controls and check the coverage of every input.

## In AlphaLattice

- [analyze table](../commands/analyze-table.md) — `found` (In a regression of a forward return on a signal and controls.)

### Returns

The adjusted signal slope, the unadjusted slope on the same rows and days, and the ratio of the two. Only the adjusted signal is judged. Control slopes and their errors are descriptive.

## See also

[numpy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html)

## In Python

Thirty-two names on three sessions. The signal mixes two components and the return depends on both, with a larger weight on size.

```python
import numpy as np

from alphalattice.tools.table.blocks import regress
from alphalattice.tools.table.frame import Column, table

days = np.array(['2024-01-02', '2024-01-03', '2024-01-04'], dtype='datetime64[D]')
one = np.tile([-1, -1, 1, 1], 8)
size = np.tile([-1, 1, -1, 1], 8)
panel = table({
    'day': Column(np.repeat(days, 32)),
    'symbol': Column(np.tile([f'S{i:02d}' for i in range(32)], 3)),
    'size': Column(np.tile(size, 3)),
    'score': Column(np.tile(one + size, 3)),
    'ahead': Column(np.tile(one + 2 * size, 3), spans=1),
}, days)
answer = regress(panel, 'score', ['size'], 'ahead')(1)
print(f"{answer['slope'].value:.3f} {answer['unadjusted']['value']:.3f} {answer['share_left']:.3f}")
```

```text
0.632 0.949 0.667
```

```python
regress(found: Table, signal: str, controls: Sequence[str], outcome: str) -> Told
judged(figure: NDArray[np.float64], spans: int, *, days: int | None = None, names: NDArray[np.int64] | None = None) -> Mean
```

The adjusted slope is 0.632 compared with 0.949 without size. Two thirds of the unadjusted slope remains. Three days are too few for an inference.

## Sources

- [Fama, MacBeth (1973). Risk, Return, and Equilibrium: Empirical Tests. Journal of Political Economy.](https://doi.org/10.1086/260061)
- [Newey, West (1987). A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix. Econometrica.](https://doi.org/10.2307/1913610)
