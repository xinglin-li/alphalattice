# Exponentially weighted volatility (EWMA)

What is the current estimate of daily volatility?

## In AlphaLattice

- [analyze foretell](../commands/analyze-foretell.md) — `volatility_over_the_span`

## The calculation

Update the variance by exponentially weighting squared daily log returns with decay 0.94. Start with the sample variance of the first 63 sessions. Take the square root to obtain volatility.

```python
exponential_average(values: 'FloatArray', *, start: 'float', decay: 'float') -> 'FloatArray'
_ewma_clock(returns: 'FloatArray', *, decay: 'float', initialization_sessions: 'int', variance_floor: 'float') -> 'tuple[FloatArray, FloatArray]'
```

## Returns

An estimate of current daily volatility.

## Notes and limits

Volatility clusters over time and the mean daily return is close to zero.

Initialization requires 63 trading sessions.

**Next-session variance**

$$
\sigma_{t+1}^2 = \lambda \sigma_t^2 + (1 - \lambda) r_t^2
$$

λ = 0.94 is the decay factor and rₜ is the log return on day t.

The first sharp move after a long calm period can catch the estimate too low.

Closing prices fall outside the forecast range for several consecutive sessions.

Check the historical coverage of forecast ranges.

[J.P. Morgan and Reuters (1996). RiskMetrics Technical Document, fourth edition. https://www.msci.com/research-and-insights/paper/1996-riskmetrics-technical-document: RiskMetrics Technical Document, fourth edition](https://www.msci.com/research-and-insights/paper/1996-riskmetrics-technical-document)

## Examples

Daily volatility starts at 1.00%. The next session’s log return is −4%.

```python docs-example
import math

decay, before, fall = 0.94, 0.0100, -0.04
variance = decay * before**2 + (1 - decay) * fall**2
print(f"{math.sqrt(variance):.2%}")
```

```text
1.38%
```

The updated daily volatility is 1.38%.
