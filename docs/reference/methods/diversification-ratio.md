# Effective number of independent holdings

How many independent holdings would give the same diversification?

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `as_many_as`

## The calculation

Multiply each holding’s volatility by the absolute value of its weight. Sum these products, divide by portfolio volatility and square the result.

```python
_by_the_model(book: 'BookDay', held: 'NDArray[np.intp]', whole: 'risk_desk.BookRisk') -> 'dict[str, object]'
```

## Returns

The number of independent holdings that would provide the same degree of risk diversification.

## Notes and limits

The risk model estimates correlations accurately.

The underlying risk model determines the data requirements.

**Effective number of independent holdings**

$$
N = \left( \frac{\sum_i |w_i| \sigma_i}{\sigma_p} \right)^2
$$

wᵢ is the weight of holding i, σᵢ is its volatility and σₚ is portfolio volatility.

**Covariance matrix of holding returns**

$$
\Sigma = G \left( B F B^{\top} + E \right) G
$$

G contains current stock volatilities, B records sector membership, F is the sector factor covariance matrix and E contains stock-specific variances.

Correlations can rise sharply in a market crash.

Check whether holdings moved together more closely during historical stress periods.

Compare the estimate with historical decline scenarios.

[Choueifaty, Coignard (2008). Toward Maximum Diversification. The Journal of Portfolio Management. https://doi.org/10.3905/jpm.2008.35.1.40: Toward Maximum Diversification](https://doi.org/10.3905/jpm.2008.35.1.40)

## See also

[Sector factor risk model](sector-factor-risk.md)

## Examples

Two holdings each have a weight of 50% and annualized volatility of 20%. Their correlation is 0.5.

```python docs-example
import numpy as np

weights, swings = np.array([0.5, 0.5]), np.array([0.20, 0.20])
alike = np.array([[1.0, 0.5], [0.5, 1.0]])
book = np.sqrt((weights * swings) @ alike @ (weights * swings))
print(f"{book:.1%}")
print(f"{(weights @ swings / book) ** 2:.2f}")
```

```text
17.3%
1.33
```

Portfolio volatility is 17.3%. The diversification is equivalent to 1.33 independent holdings.
