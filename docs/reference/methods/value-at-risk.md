# One-day value at risk (95%)

What loss does the model expect the portfolio to exceed one day in twenty?

Value at risk is the loss you should expect to exceed on one day in twenty. It says where the bad days begin, and nothing about how bad they get.

Take a portfolio that moves by about 1.2% a day. If its returns follow the normal curve, the worst 5% of days lie to the left of the dashed line:

<svg viewBox="0 0 360 128" aria-hidden="true"><polygon class="two" points="5.1,112 5.1,111.7 7.0,111.7 8.9,111.7 10.8,111.6 12.7,111.6 14.5,111.5 16.4,111.4 18.3,111.4 20.2,111.3 22.1,111.2 23.9,111.1 25.8,111.0 27.7,110.9 29.6,110.8 31.5,110.6 33.4,110.5 35.2,110.3 37.1,110.1 39.0,109.9 40.9,109.7 42.8,109.5 44.6,109.2 46.5,109.0 48.4,108.7 50.3,108.3 52.2,108.0 54.0,107.6 55.9,107.2 57.8,106.8 59.7,106.3 61.6,105.8 63.4,105.3 65.3,104.7 67.2,104.1 69.1,103.4 71.0,102.7 72.8,102.0 74.7,101.2 76.6,100.3 78.5,99.5 80.4,98.5 82.2,97.5 84.1,96.5 86.0,95.4 87.9,94.3 89.8,93.1 91.6,91.9 93.5,90.6 95.4,89.3 95.4,112"/><polyline class="plain" points="5.1,111.7 12.4,111.6 19.7,111.3 27.0,110.9 34.3,110.4 41.6,109.6 48.9,108.6 56.1,107.2 63.4,105.3 70.7,102.8 78.0,99.7 85.3,95.9 92.6,91.3 99.9,85.9 107.1,79.7 114.4,73.0 121.7,65.7 129.0,58.2 136.3,50.7 143.6,43.5 150.9,37.1 158.1,31.6 165.4,27.5 172.7,24.9 180.0,24.0 187.3,24.9 194.6,27.5 201.9,31.6 209.1,37.1 216.4,43.5 223.7,50.7 231.0,58.2 238.3,65.7 245.6,73.0 252.9,79.7 260.1,85.9 267.4,91.3 274.7,95.9 282.0,99.7 289.3,102.8 296.6,105.3 303.9,107.2 311.1,108.6 318.4,109.6 325.7,110.4 333.0,110.9 340.3,111.3 347.6,111.6 354.9,111.7"/><path class="axis" d="M1 112H359"/><path class="mark" d="M95.4 34V112"/><path class="one" d="M128.6 121H180.0"/><text x="95.4" y="26">-2.0%</text></svg>**<ul><li class="one">Daily volatility: 1.2%</li><li class="two">Worst 5% of days</li><li class="mark">Value at risk: a loss of 2.0%</li></ul>**
Let $\one{\sigma_p}$ be the daily volatility and $\two{\alpha}$ = 5% the share of worst days. Value at risk is the volatility times a quantile of the normal distribution:

$$
\mathrm{VaR} = \Phi^{-1}(1 - \two{\alpha})\, \one{\sigma_p} \qquad \mathrm{VaR} = 1.645 \times \one{1.2\%} = 2.0\%
$$

In a year of 252 trading days, about 13 should lose more than 2.0%.

## How to read the result

Compare it with a loss you could accept on an ordinary bad day. It understates the risk of a crash, because real returns have more extreme days than the normal curve. For those days, look at [expected shortfall](expected-shortfall.md) and at [past market falls](past-falls.md).

## In the English example

In the example workspace, the portfolio's daily volatility is 1.28%, so its value at risk is 2.10%. Over the past year, the same holdings would have lost more than 1.35% on one day in twenty.

## The calculation

The daily volatility from the risk model, times 1.6449, the normal quantile for one day in twenty.

**Value at risk on one day**

The portfolio's return on day $t$, $r_{p,t}$, falls below $-\mathrm{VaR}$ with probability $\alpha$, on one day in 20. If returns are normal with mean zero, $\mathrm{VaR}$ is $z$ times the daily volatility $\sigma_p$. $\Phi^{-1}$ is the standard normal quantile function. Source: [J.P. Morgan and Reuters (1996)](https://www.msci.com/research-and-insights/paper/1996-riskmetrics-technical-document).

$$
\Pr(r_{p,t} < -\mathrm{VaR}) = \alpha, \qquad \mathrm{VaR} = z\, \sigma_p, \qquad z = \Phi^{-1}(1 - \alpha)
$$

### Methods it uses

- [Sector factor risk model](sector-factor-risk.md): How volatile is the portfolio expected to be, and which holdings contribute most?

## Notes and limits

Daily returns are normally distributed around zero.

The underlying risk model determines the data requirements.

Actual losses can far exceed this threshold in a market crash. Losses exceed the threshold much more often than one day in twenty. Check the historical decline scenarios on the same page.

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `loss_one_day_in_twenty`

### Returns

The daily loss threshold with a one-in-twenty probability of exceedance under the model.

## In Python

The portfolio’s estimated daily volatility is 1.3244%.

```python
from scipy.special import ndtri

volatility = 0.013244
quantile = ndtri(0.95)
print(f"{quantile:.4f}")
print(f"{quantile * volatility:.2%}")
```

```text
1.6449
2.18%
```

One-day 95% value at risk is 2.18% of portfolio value, or 1.6449 times daily volatility.

## Sources

- [J.P. Morgan and Reuters (1996). RiskMetrics Technical Document, fourth edition.](https://www.msci.com/research-and-insights/paper/1996-riskmetrics-technical-document)
