# Sector factor risk model

How volatile is the portfolio expected to be, and which holdings contribute most?

## In AlphaLattice

- [portfolio risk](../commands/portfolio-risk.md) — `volatility_annualized`, `volatility_per_session`, `shared_share`, `sectors`, `holdings`

## The calculation

Standardize each stock’s log returns by its exponentially weighted volatility. Clip extreme values and center each series. Use the equally weighted sector means as factors and estimate their sample covariance over 504 sessions. Estimate stock-specific risk from the residuals. Rescale by current volatility to obtain portfolio variance and risk contributions.

```python
RiskSurfaceProducer(recipe: 'RiskDecompositionRecipe' = RiskDecompositionRecipe(kind='RiskDecompositionRecipe', recipe_id='SECTOR_FACTOR_IDIOSYNCRATIC_EWMA_RESCALED', return_unit='ONE_SESSION_OPEN_TO_OPEN_LOG_RETURN', conditional_volatility_decay=0.94, conditional_volatility_initialization_sessions=63, factor_fit_sessions=504, factor_fit_weighting='EQUAL_WEIGHT', residual_standardization='EWMA_CONDITIONAL_VOLATILITY', exposure_construction='ONE_HOT_FOUNDATION_SECTOR_KEY', factor_return_estimator='EQUAL_WEIGHT_SECTOR_MEAN', factor_covariance_estimator='SAMPLE_COVARIANCE_DDOF_1', missing_data_policy='ZERO_RESIDUAL_EWMA_STATE_HOLD', residual_clip_bound=10.0, idiosyncratic_estimator='SUM_SQUARES_OVER_ROWS_MINUS_SECTORS', variance_floor=1e-16, implementation_source_commit='d6fd71854e01a15d057fb5162891afa87bb4355e', implementation_source_blob='df83971dfc3df3d836b4c604bb83a96335e90bad', dense_materialization='NOT_REQUIRED', classification_authority='FOUNDATION_SECTOR_REVISION_MAP', recipe_hash='blake3:2037ef6ab8a8d9f8a2a911561828c079ad21806f8df29880fad753d360411820')) -> 'None'
book_risk(model: 'FactorIdiosyncraticRiskSurface', weights: 'NDArray[np.float64]') -> 'BookRisk'
```

## Returns

Expected portfolio volatility and each holding’s contribution to risk.

## Notes and limits

Stocks in a sector share a common factor. Their remaining risks are independent.

The model uses 63 sessions to initialize volatility and 504 sessions to estimate factor risk. Holdings with insufficient data are excluded and listed separately.

**Covariance matrix of holding returns**

$$
\Sigma = G \left( B F B^{\top} + E \right) G
$$

G contains current stock volatilities, B records sector membership, F is the sector factor covariance matrix and E contains stock-specific variances.

**Next-session variance**

$$
\sigma_{t+1}^2 = \lambda \sigma_t^2 + (1 - \lambda) r_t^2
$$

λ = 0.94 is the decay factor and rₜ is the log return on day t.

Stocks in different sectors can move together, such as chip manufacturers and their power suppliers.

A group of closely correlated holdings spans several sectors.

Review the correlation groups and historical decline scenarios together.

Sector factor models are standard. AlphaLattice specifies the estimation procedure.

## See also

[Exponentially weighted volatility (EWMA)](ewma-volatility.md)
