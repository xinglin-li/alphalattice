# One-day expected shortfall (95%)

How much does the portfolio lose on average in the worst one day in twenty?

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `expected_shortfall_one_day_in_twenty`, `historical_tail_loss`

## The calculation

The normal model multiplies daily volatility by 2.063. The historical estimate applies the weights on the report date to a window of up to 252 trading sessions. Average the losses in the worst twentieth of returns between consecutive sessions. Include only the fraction of the boundary observation needed to reach that share.

```python
_by_the_model(book: 'BookDay', held: 'NDArray[np.intp]', whole: 'risk_desk.BookRisk') -> 'dict[str, object]'
_historical_tail(daily: 'Array', complete: 'NDArray[np.bool_]', weights: 'Array', names: 'Sequence[str]') -> 'dict[str, object]'
```

## Returns

The average loss in the worst twentieth of outcomes, estimated from a normal model and historical returns.

## Notes and limits

The normal model assumes normally distributed daily returns with a mean of zero. The historical estimate depends on how closely recent conditions resemble future ones.

The normal model needs daily portfolio volatility. The historical method needs usable daily returns.

**Expected shortfall under the normal model**

$$
\mathrm{ES}=\sigma\,\phi(z)/a
$$

σ is daily portfolio volatility and φ is the standard normal density. The probability above the standard normal quantile z is a, equal to one twentieth.

**One-day value at risk**

$$
\mathrm{VaR} = z\, \sigma_{\mathrm{day}}
$$

z = 1.6449 and σ is daily portfolio volatility.

A short sample, changing market conditions or gaps in price history can affect the estimate.

Check the number of tail observations, holdings with missing prices and the gap between the two estimates.

Review historical stress tests and compare estimates across market conditions.

Historical losses follow the skfolio cvar convention for equally weighted observations. Cash earns zero. A holding with a missing price receives the weighted average return of the priced holdings that day.

[Rockafellar, Uryasev (2000). Optimization of Conditional Value-at-Risk. The Journal of Risk. https://doi.org/10.21314/JOR.2000.038: Optimization of Conditional Value-at-Risk](https://doi.org/10.21314/JOR.2000.038)

[Acerbi, Tasche (2002). On the Coherence of Expected Shortfall. Journal of Banking & Finance. https://doi.org/10.1016/S0378-4266(02)00283-2: On the Coherence of Expected Shortfall](https://doi.org/10.1016/S0378-4266(02)00283-2)

[skfolio (2026). skfolio.measures.cvar. https://skfolio.org/generated/skfolio.measures.cvar.html: skfolio.measures.cvar](https://skfolio.org/generated/skfolio.measures.cvar.html)

## See also

[One-day value at risk (95%)](value-at-risk.md) · [scipy.stats.norm](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.norm.html)

## Examples

A portfolio has daily volatility of 1%. Its losses over twenty trading days range from 0.05% to 1.00%.

```python docs-example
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
