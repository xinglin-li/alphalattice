# One-day expected shortfall (95%)

How much does the portfolio lose on average in the worst one day in twenty?

Expected shortfall answers what value at risk leaves open: when a bad day comes, how much does it cost on average? It is the mean loss over the worst 5% of days.

Take a portfolio that moves by about 1.2% a day. Its bad days begin at a loss of 2.0%, and on average they lose more:

<svg viewBox="0 0 360 128" aria-hidden="true"><polygon class="two" points="5.1,112 5.1,111.7 7.0,111.7 8.9,111.7 10.8,111.6 12.7,111.6 14.5,111.5 16.4,111.4 18.3,111.4 20.2,111.3 22.1,111.2 23.9,111.1 25.8,111.0 27.7,110.9 29.6,110.8 31.5,110.6 33.4,110.5 35.2,110.3 37.1,110.1 39.0,109.9 40.9,109.7 42.8,109.5 44.6,109.2 46.5,109.0 48.4,108.7 50.3,108.3 52.2,108.0 54.0,107.6 55.9,107.2 57.8,106.8 59.7,106.3 61.6,105.8 63.4,105.3 65.3,104.7 67.2,104.1 69.1,103.4 71.0,102.7 72.8,102.0 74.7,101.2 76.6,100.3 78.5,99.5 80.4,98.5 82.2,97.5 84.1,96.5 86.0,95.4 87.9,94.3 89.8,93.1 91.6,91.9 93.5,90.6 95.4,89.3 95.4,112"/><polyline class="plain" points="5.1,111.7 12.4,111.6 19.7,111.3 27.0,110.9 34.3,110.4 41.6,109.6 48.9,108.6 56.1,107.2 63.4,105.3 70.7,102.8 78.0,99.7 85.3,95.9 92.6,91.3 99.9,85.9 107.1,79.7 114.4,73.0 121.7,65.7 129.0,58.2 136.3,50.7 143.6,43.5 150.9,37.1 158.1,31.6 165.4,27.5 172.7,24.9 180.0,24.0 187.3,24.9 194.6,27.5 201.9,31.6 209.1,37.1 216.4,43.5 223.7,50.7 231.0,58.2 238.3,65.7 245.6,73.0 252.9,79.7 260.1,85.9 267.4,91.3 274.7,95.9 282.0,99.7 289.3,102.8 296.6,105.3 303.9,107.2 311.1,108.6 318.4,109.6 325.7,110.4 333.0,110.9 340.3,111.3 347.6,111.6 354.9,111.7"/><path class="axis" d="M1 112H359"/><path class="mark" d="M73.9 34V112"/><path class="one" d="M95.4 34V112"/><text class="before" x="68.9" y="44">-2.5%</text><text class="end" x="100.4" y="44">-2.0%</text></svg>**<ul><li class="one">Value at risk: 2.0%</li><li class="two">Worst 5% of days</li><li class="mark">Expected shortfall, their mean loss: 2.5%</li></ul>**
Let $\sigma_p$ be the daily volatility, $\two{\alpha}$ = 5% the share of worst days, and $\varphi(z)$ the height of the normal curve where they begin. Their mean loss is:

$$
\mathrm{ES} = \frac{\varphi(z)}{\two{\alpha}}\, \sigma_p \qquad \mathrm{ES} = \frac{0.103}{\two{0.05}} \times 1.2\% = 2.5\%
$$

## How to read the result

It is always larger than value at risk. When the figure from past returns is far above the one from the normal model, the past year held falls that the model does not expect. A calm year makes the figure from past returns too low.

## In the English example

In the example workspace, the normal model gives 2.63%. The same holdings over the past year give 1.95%.

## The calculation

Two estimates of the same quantity. One takes daily returns to be normal and needs only the volatility. The other averages the worst twentieth of the returns that today's holdings would have had over the past year.

**Normal model**

$\mathrm{ES}_{1-\alpha}$ is the expected loss on the days when the return $r_{p,t}$ falls below $-\mathrm{VaR}_{1-\alpha}$, which happens with probability $\alpha$, on one day in 20. For normal returns with mean zero it is a multiple of the daily volatility $\sigma_p$. $\varphi$ and $\Phi$ are the density and the distribution function of the standard normal, and $z$ is its quantile. Source: [Rockafellar, Uryasev (2000)](https://doi.org/10.21314/JOR.2000.038).

$$
\mathrm{ES}_{1-\alpha} = -\mathbb{E}\left[ r_{p,t} \mid r_{p,t} < -\mathrm{VaR}_{1-\alpha} \right], \qquad \mathrm{ES}_{1-\alpha} = \frac{\varphi(z)}{\alpha}\, \sigma_p, \qquad z = \Phi^{-1}(1 - \alpha) \tag{1}
$$

**Past returns**

$r_{(1)} \le \dots \le r_{(n)}$ are the last $n$ daily returns of today's holdings, from the worst up, at most 252. $k$ is the number of whole days in the worst twentieth. The next day $k+1$ counts by the part of it still needed, as in Acerbi and Tasche (2002), so that exactly $\alpha n$ days are averaged. Source: [Acerbi, Tasche (2002)](https://doi.org/10.1016/S0378-4266(02)00283-2).

$$
\widehat{\mathrm{ES}} = -\frac{1}{\alpha n} \Big( \sum_{j=1}^{k} r_{(j)} + (\alpha n - k)\, r_{(k+1)} \Big), \qquad k = \lfloor \alpha n \rfloor \tag{2}
$$

### Methods it uses

- [One-day value at risk (95%)](value-at-risk.md): What loss does the model expect the portfolio to exceed one day in twenty?

## Notes and limits

The normal model assumes normally distributed daily returns with a mean of zero. The historical estimate depends on how closely recent conditions resemble future ones.

The normal model needs daily portfolio volatility. The historical method needs usable daily returns.

A short sample, changing market conditions or gaps in price history can affect the estimate. Check the number of tail observations, holdings with missing prices and the gap between the two estimates. Review historical stress tests and compare estimates across market conditions.

Historical losses follow the skfolio cvar convention for equally weighted observations. Cash earns zero. A holding with a missing price receives the weighted average return of the priced holdings that day.

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `expected_shortfall_one_day_in_twenty`, `historical_tail_loss`

### Returns

The average loss in the worst twentieth of outcomes, estimated from a normal model and historical returns.

## See also

[scipy.stats.norm](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.norm.html)

## In Python

A portfolio has daily volatility of 1%. Its losses over twenty trading days range from 0.05% to 1.00%.

```python
from scipy.stats import norm

print(f"{0.01 * norm.pdf(norm.isf(0.05)) / 0.05:.2%}")
losses = [day / 2000 for day in range(1, 21)]
print(f"{losses[-2]:.2%}")
print(f"{losses[-1]:.2%}")
```

```text
2.06%
0.95%
1.00%
```

The normal model gives an expected shortfall of 2.06%. The historical threshold is 0.95%. Only the worst day enters the historical average, so expected shortfall is 1.00%.

## Sources

- [Rockafellar, Uryasev (2000). Optimization of Conditional Value-at-Risk. The Journal of Risk.](https://doi.org/10.21314/JOR.2000.038)
- [Acerbi, Tasche (2002). On the Coherence of Expected Shortfall. Journal of Banking & Finance.](https://doi.org/10.1016/S0378-4266(02)00283-2)
- [skfolio (2026). skfolio.measures.cvar.](https://skfolio.org/generated/skfolio.measures.cvar.html)
