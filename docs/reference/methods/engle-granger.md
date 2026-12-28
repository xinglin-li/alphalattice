# Engle–Granger price gap

Does the gap between two prices close again?

Two companies in the same business often keep a steady ratio between their prices. This asks whether the gap that opens between them tends to close again, or whether each simply goes its own way.

Take two stocks whose prices have drifted 8% away from their usual ratio. If 95% of the gap is left after each day, it closes like this:

<svg viewBox="0 0 360 128" aria-hidden="true"><path class="mark" d="M30 108H356"/><path class="two" d="M30 66.0H103.4V108"/><polyline class="one" points="30.0,24.0 35.4,28.2 40.9,32.2 46.3,36.0 51.7,39.6 57.2,43.0 62.6,46.3 68.0,49.3 73.5,52.3 78.9,55.1 84.3,57.7 89.8,60.2 95.2,62.6 100.6,64.9 106.1,67.0 111.5,69.1 116.9,71.0 122.4,72.9 127.8,74.6 133.2,76.3 138.7,77.9 144.1,79.4 149.5,80.8 155.0,82.2 160.4,83.5 165.8,84.7 171.3,85.9 176.7,87.0 182.1,88.0 187.6,89.0 193.0,90.0 198.4,90.9 203.9,91.7 209.3,92.5 214.7,93.3 220.2,94.0 225.6,94.7 231.0,95.4 236.5,96.0 241.9,96.6 247.3,97.2 252.8,97.7 258.2,98.3 263.6,98.7 269.1,99.2 274.5,99.6 279.9,100.1 285.4,100.5 290.8,100.8 296.2,101.2 301.7,101.5 307.1,101.9 312.5,102.2 318.0,102.5 323.4,102.7 328.8,103.0 334.3,103.2 339.7,103.5 345.1,103.7 350.6,103.9 356.0,104.1"/><text x="13" y="28.0">8%</text><text x="13" y="70.0">4%</text><text x="103.4" y="124">14</text></svg>**<ul><li class="one">Gap between the two prices, day by day</li><li class="two">Half-time: 13.5 trading days</li><li class="mark">No gap</li></ul>**
Let $\hat\theta$ be the part of the gap left after a day. The time in which it halves is:

$$
\two{h} = \frac{\ln(1/2)}{\ln \hat\theta} \qquad \two{h} = \frac{\ln 0.5}{\ln 0.95} = \two{13.5}
$$

After twenty days, 2.9% of the 8% would be left.

## How to read the result

Read the verdict first: only when all three tests agree that the gap returns does the half-time mean anything. Then see whether the ratio held in the second half. Test enough pairs and some will seem to return by chance, so choose the two before looking at their prices.

## In the English example

In the [example workspace](../../ask/price-gap.md), the ratio between Coca-Cola and Pepsi was fitted on the first five years and broke in the next. The gap was wide on 636 of the 1,258 trading days that followed.

## The calculation

The ratio between two prices is fitted on the first half of the days, and the gap around it is tested. The ratio is then held fixed and followed through the second half.

**Price ratio and gap**

$P_{1,t}$ and $P_{2,t}$ are the adjusted prices of the two on day $t$. Over the first half of the days, least squares gives the ratio $\hat\beta$ between their logarithms and the intercept $\hat a$. $\hat z_t$ is the gap that is left, in logarithms. Source: [Engle, Granger (1987)](https://doi.org/10.2307/1913236).

$$
\log P_{1,t} = a + \beta \log P_{2,t} + z_t, \qquad \hat z_t = \log P_{1,t} - \hat a - \hat\beta \log P_{2,t} \tag{1}
$$

**Hypotheses**

Under the null hypothesis $H_0$, the coefficient $\phi$ of (3) is zero and the gap wanders without a center. Under the alternative $H_1$, it is drawn back.

$$
H_0:\ \phi = 0, \qquad H_1:\ \phi < 0 \tag{2}
$$

**Engle–Granger statistic**

$\Delta$ marks the change from the day before. The terms $\psi_j$ take up the dependence between nearby days; the Akaike criterion chooses their number $k$. $u_t$ is the error, $T$ the test statistic and $\widehat{\mathrm{se}}(\hat\phi)$ the standard error. $T$ is held to the critical values for residuals of a fitted ratio, which are stricter than Student's. An ADF and a KPSS test of the same gap must agree at 5%. Source: [Engle, Granger (1987)](https://doi.org/10.2307/1913236).

$$
\Delta \hat z_t = \phi\, \hat z_{t-1} + \sum_{j=1}^{k} \psi_j\, \Delta \hat z_{t-j} + u_t, \qquad T = \frac{\hat\phi}{\widehat{\mathrm{se}}(\hat\phi)} \tag{3}
$$

**Half-time**

$\theta$ is the part of a gap that is still there a day later, $\mu$ the intercept and $v_t$ the error. $h$ is the number of days in which a gap halves, given when $\hat\theta$ lies between $0$ and $1$.

$$
\hat z_t = \mu + \theta\, \hat z_{t-1} + v_t, \qquad h = \frac{\ln(1/2)}{\ln \hat\theta} \tag{4}
$$

**Wide gaps in the second half**

With $\hat a$ and $\hat\beta$ kept as fitted in (1), $D_t$ is the gap of the second half in units of $s_z$, the sample standard deviation of the first. A gap is wide beyond 2 of them. The ratio is taken as broken when a gap stays on one side for 3 half-times, or 63 days where none is known.

$$
D_t = \frac{\hat z_t}{s_z}, \qquad |D_t| > 2 \tag{5}
$$

## Notes and limits

Adjusted prices, a stable ratio and two names chosen before viewing the data.

756 common sessions with usable prices.

The ratio shifts, or many pairs are selected after viewing prices. A previously returning gap widens and fails to close under the original ratio, or several pairs were checked. Read the later figures and the number of pairs before relying on the first-half tests.

The ratio and its usual swings stay fixed for the later check. A goal counts distinct pairs it asks about. In a fixed-seed replay of independent Gaussian walks, 21 of 512 pairs were classified as returning (4.10%).

## In AlphaLattice

- `analyze gap` — `ratio`, `gap_now`, `wide_days`, `closed_within`, `engle_granger_statistic`, `engle_granger_p_value`, `adf_statistic`, `adf_p_value`, `kpss_statistic`, `kpss_p_value`

### Returns

Whether the gap returns, its half-time and the later record at the fixed ratio.

## See also

[statsmodels.tsa.stattools.coint](https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.coint.html) · [statsmodels.tsa.stattools.adfuller](https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.adfuller.html) · [statsmodels.tsa.stattools.kpss](https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.kpss.html) · [statsmodels.regression.linear_model.OLS](https://www.statsmodels.org/stable/generated/statsmodels.regression.linear_model.OLS.html)

## In Python

A fitted half of 378 sessions, using seed 104. The first log price is 1.4 times the second plus a stationary disturbance.

```python
from numpy import column_stack, ones
from numpy.random import default_rng
from statsmodels.regression.linear_model import OLS
from statsmodels.tsa.stattools import coint

rng = default_rng(104)
other = rng.normal(size=378).cumsum()
own = 1.4 * other + rng.normal(size=len(other))
ratio = OLS(own, column_stack((ones(len(other)), other))).fit().params[1]
_, p_value, _ = coint(own, other, trend="c", return_results=False)
print(f"{ratio:.2f} {p_value:.3f}")
```

```text
1.40 0.000
```

```python
fit(log_prices: FloatArray, places: Places) -> Fit
replay(model: Fit, log_prices: FloatArray, places: Places) -> Replay
```

The fitted ratio is near 1.4 and Engle–Granger rejects no cointegration. The full answer also checks the gap with ADF and KPSS.

## Sources

- [Engle, Granger (1987). Co-Integration and Error Correction: Representation, Estimation, and Testing. Econometrica.](https://doi.org/10.2307/1913236)
