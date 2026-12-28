# Effective number of independent holdings

How many independent holdings would give the same diversification?

Owning a hundred stocks does not spread the risk a hundred ways if they all move together. This number says how many unrelated holdings of equal risk would spread it as well.

Take two stocks with half the money in each. Both have a volatility of 20%, and their correlation is 0.5. The portfolio's volatility is then 17.3%.

Let $w_i$ and $\sigma_i$ be the weight and volatility of each stock, and $\sigma_p$ the volatility of the portfolio. The effective number of holdings is:

$$
N_{\mathrm{eff}} = \left( \frac{\sum_i |w_i|\, \sigma_i}{\sigma_p} \right)^2 \qquad N_{\mathrm{eff}} = \left( \frac{20\%}{17.3\%} \right)^2 = 1.33
$$

Two stocks spread the risk only as well as 1.33 unrelated ones. If they moved in step, the number would be 1.

## How to read the result

A number far below the count of holdings means that most of them move for the same reasons. Adding similar stocks hardly raises it. In a crash, correlations rise and the number falls just when it matters.

## In the English example

In the example workspace, the portfolio holds 114 companies. They spread the risk as well as 5.2 unrelated ones.

## The calculation

The volatilities of the holdings, weighted and added up, are set against the volatility of the portfolio as a whole.

**Effective number of holdings**

$w_i$ is the weight of holding $i$ and $\sigma_i$ its volatility. $\Sigma$ is the covariance matrix of the holdings' returns and $\sigma_p$ the volatility of the portfolio. $N_{\mathrm{eff}}$ is the number of equally risky, uncorrelated holdings that would diversify as much. Choueifaty and Coignard (2008) define the ratio inside the brackets. Source: [Choueifaty, Coignard (2008)](https://doi.org/10.3905/jpm.2008.35.1.40).

$$
\sigma_p^2 = w^{\top} \Sigma\, w, \qquad N_{\mathrm{eff}} = \left( \frac{\sum_i |w_i|\, \sigma_i}{\sigma_p} \right)^2
$$

### Methods it uses

- [Sector factor risk model](sector-factor-risk.md): How volatile is the portfolio expected to be, and which holdings contribute most?

## Notes and limits

The risk model estimates correlations accurately.

The underlying risk model determines the data requirements.

Correlations can rise sharply in a market crash. Check whether holdings moved together more closely during historical stress periods. Compare the estimate with historical decline scenarios.

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `as_many_as`

### Returns

The number of independent holdings that would provide the same degree of risk diversification.

## In Python

Two holdings each have a weight of 50% and annualized volatility of 20%. Their correlation is 0.5.

```python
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

## Sources

- [Choueifaty, Coignard (2008). Toward Maximum Diversification. The Journal of Portfolio Management.](https://doi.org/10.3905/jpm.2008.35.1.40)
