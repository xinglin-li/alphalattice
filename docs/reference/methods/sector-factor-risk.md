# Sector factor risk model

How volatile is the portfolio expected to be, and which holdings contribute most?

The risk of a portfolio is not the average risk of its stocks. It depends on how large each one is, how much it moves, and which ones move together. This model estimates all three, using sectors to describe what stocks have in common.

Take a portfolio with half in each of two stocks. Their volatilities are 20% and 30%, and their correlation is 0.5. Their covariance is then 0.5 × 20 × 30 = 300.

Let $w_i$ be the weights, $\Sigma$ the covariance matrix and $\sigma_p$ the volatility of the portfolio. The share of the risk that comes from stock $i$ is:

$$
\frac{w_i\, (\Sigma w)_i}{\sigma_p^2} \qquad (\Sigma w)_2 = 0.5 \times 30^2 + 0.5 \times 300 = 600 \qquad \frac{0.5 \times 600}{475} = 63\%
$$

The portfolio's volatility is 21.8%. The second stock holds half of the money and 63% of the risk.

## How to read the result

Compare each share of risk with its weight. A company or sector whose share of risk is far above its weight drives the portfolio. The model sees only sectors, so two companies of different sectors that depend on the same business look more independent than they are.

## In the English example

In the example workspace, one sector holds 28.6% of the money and carries 44.7% of the risk. Movements shared across stocks account for 94% of the portfolio's variance.

## The calculation

Each stock's daily log returns are divided by its own changing volatility, clipped at extremes and centered. The mean of each sector is a factor, and what a stock does beyond its sector is its own. Both are estimated over 504 trading days and scaled to today's volatility.

**Covariance matrix of the holdings**

$\Sigma$ is the covariance matrix of the holdings' returns. $B$ records the sector of each stock, $\Omega$ is the covariance of the sector factors and $\Delta$ the diagonal matrix of variances of the stocks' own. $G$ is diagonal and scales the result so that the volatility of stock $i$ equals $\sigma_i$, its current one. With the weights $w$, $\sigma_p$ is the volatility of the portfolio.

$$
\Sigma = G \left( B\, \Omega\, B^{\top} + \Delta \right) G, \qquad G_{ii} = \frac{\sigma_i}{\sqrt{(B\, \Omega\, B^{\top} + \Delta)_{ii}}}, \qquad \sigma_p^2 = w^{\top} \Sigma\, w \tag{1}
$$

**Share of the risk**

$\rho_i$ is the share of the portfolio's variance that comes from holding $i$, with $w_i$, $\Sigma$ and $\sigma_p$ from (1). The shares of all holdings add up to one, and a sector's share is the sum of its companies'.

$$
\rho_i = \frac{w_i\, (\Sigma w)_i}{\sigma_p^2}, \qquad \sum_i \rho_i = 1 \tag{2}
$$

### Methods it uses

- [Exponentially weighted volatility (EWMA)](ewma-volatility.md): What is the current estimate of daily volatility?

## Notes and limits

Stocks in a sector share a common factor. Their remaining risks are independent.

The model uses 63 sessions to initialize volatility and 504 sessions to estimate factor risk. Holdings with insufficient data are excluded and listed separately.

Stocks in different sectors can move together, such as chip manufacturers and their power suppliers. A group of closely correlated holdings spans several sectors. Review the correlation groups and historical decline scenarios together.

Sector factor models are standard. AlphaLattice specifies the estimation procedure.

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `volatility_annualized`, `volatility_per_session`, `shared_share`, `sectors`, `holdings`

### Returns

Expected portfolio volatility and each holding’s contribution to risk.

## In Python

```python
RiskSurfaceProducer(recipe: RiskDecompositionRecipe = RiskDecompositionRecipe(kind='RiskDecompositionRecipe', recipe_id='SECTOR_FACTOR_IDIOSYNCRATIC_EWMA_RESCALED', return_unit='ONE_SESSION_OPEN_TO_OPEN_LOG_RETURN', conditional_volatility_decay=0.94, conditional_volatility_initialization_sessions=63, factor_fit_sessions=504, factor_fit_weighting='EQUAL_WEIGHT', residual_standardization='EWMA_CONDITIONAL_VOLATILITY', exposure_construction='ONE_HOT_FOUNDATION_SECTOR_KEY', factor_return_estimator='EQUAL_WEIGHT_SECTOR_MEAN', factor_covariance_estimator='SAMPLE_COVARIANCE_DDOF_1', missing_data_policy='ZERO_RESIDUAL_EWMA_STATE_HOLD', residual_clip_bound=10.0, idiosyncratic_estimator='SUM_SQUARES_OVER_ROWS_MINUS_SECTORS', variance_floor=1e-16, implementation_source_commit='d6fd71854e01a15d057fb5162891afa87bb4355e', implementation_source_blob='df83971dfc3df3d836b4c604bb83a96335e90bad', dense_materialization='NOT_REQUIRED', classification_authority='FOUNDATION_SECTOR_REVISION_MAP', recipe_hash='blake3:2037ef6ab8a8d9f8a2a911561828c079ad21806f8df29880fad753d360411820')) -> None
book_risk(model: FactorIdiosyncraticRiskSurface, weights: NDArray[np.float64]) -> BookRisk
```
