# One-day value at risk (95%)

What loss does the model expect the portfolio to exceed one day in twenty?

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `loss_one_day_in_twenty`

## The calculation

Multiply the model’s daily portfolio volatility by 1.6449, the one-sided standard normal quantile for this tail probability.

```python
_by_the_model(book: 'BookDay', held: 'NDArray[np.intp]', whole: 'risk_desk.BookRisk') -> 'dict[str, object]'
```

## Returns

The daily loss threshold with a one-in-twenty probability of exceedance under the model.

## Notes and limits

The model assumes normally distributed daily returns.

The underlying risk model determines the data requirements.

**One-day value at risk**

$$
\mathrm{VaR} = z\, \sigma_{\mathrm{day}}
$$

z = 1.6449 and σ is daily portfolio volatility.

**Covariance matrix of holding returns**

$$
\Sigma = G \left( B F B^{\top} + E \right) G
$$

G contains current stock volatilities, B records sector membership, F is the sector factor covariance matrix and E contains stock-specific variances.

Actual losses can far exceed this threshold in a market crash.

Losses exceed the threshold much more often than one day in twenty.

Check the historical decline scenarios on the same page.

[J.P. Morgan and Reuters (1996). RiskMetrics Technical Document, fourth edition. https://www.msci.com/research-and-insights/paper/1996-riskmetrics-technical-document: RiskMetrics Technical Document, fourth edition](https://www.msci.com/research-and-insights/paper/1996-riskmetrics-technical-document)

## See also

[Sector factor risk model](sector-factor-risk.md)

## Examples

The portfolio’s estimated daily volatility is 1.3244%.

```python docs-example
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
