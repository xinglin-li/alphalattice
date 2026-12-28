# Exponentially weighted volatility (EWMA)

What is the current estimate of daily volatility?

Volatility changes: wild days follow wild days, and calm ones calm. This estimate gives recent days more weight than old ones, so it reacts within days when a storm begins.

Take a stock with an estimated volatility of 1% a day. Then it falls by 4% in one day.

Let $\hat\sigma_t$ be the estimate before the day, $\ell_t$ the return of the day and $\lambda$ = 0.94 the part of the old estimate that is kept:

$$
\hat\sigma_{t+1}^2 = \lambda\, \hat\sigma_t^2 + (1 - \lambda)\, \ell_t^2 \qquad \hat\sigma_{t+1}^2 = 0.94 \times 1^2 + 0.06 \times 4^2 = 1.90
$$

The new estimate is the root of that, 1.38% a day. If calm returns, it fades back.

## How to read the result

Compare it with the volatility of the whole year. Far above it, the stock is in a rough stretch now. The first large move after a calm time always finds this estimate too low.

## The calculation

Each day the variance keeps 0.94 of its last value and takes the rest from the day's squared return. It starts from the variance of the first 63 trading days.

**Variance for the next day**

$\hat\sigma_t$ is the volatility expected for day $t$ from the days before it, and $\ell_t$ the log return on that day. $\lambda$ = 0.94 sets how slowly the past fades. A day without a return leaves the variance as it was. Source: [J.P. Morgan and Reuters (1996)](https://www.msci.com/research-and-insights/paper/1996-riskmetrics-technical-document).

$$
\hat\sigma_{t+1}^2 = \lambda\, \hat\sigma_t^2 + (1 - \lambda)\, \ell_t^2
$$

## Notes and limits

Volatility clusters over time and the mean daily return is close to zero.

Initialization requires 63 trading sessions.

The first sharp move after a long calm period can catch the estimate too low. Closing prices fall outside the forecast range for several consecutive sessions. Check the historical coverage of forecast ranges.

## In AlphaLattice

- [analyze foretell](../commands/analyze-foretell.md) — `volatility_over_the_span`

### Returns

An estimate of current daily volatility.

## In Python

Daily volatility starts at 1.00%. The next session’s log return is −4%.

```python
import math

decay, before, fall = 0.94, 0.0100, -0.04
variance = decay * before**2 + (1 - decay) * fall**2
print(f"{math.sqrt(variance):.2%}")
```

```text
1.38%
```

```python
exponential_average(values: FloatArray, *, start: float, decay: float) -> FloatArray
```

The updated daily volatility is 1.38%.

## Sources

- [J.P. Morgan and Reuters (1996). RiskMetrics Technical Document, fourth edition.](https://www.msci.com/research-and-insights/paper/1996-riskmetrics-technical-document)
