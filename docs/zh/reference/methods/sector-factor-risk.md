# 行业因子风险模型

预计组合波动率有多高？哪些持仓贡献的风险最大？

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `volatility_annualized`, `volatility_per_session`, `shared_share`, `sectors`, `holdings`

## 计算方法

用各股的指数加权波动率将对数收益率标准化，限制极端值后减去各自的均值。取各行业的等权均值作为因子，用 504 个交易日估计因子的样本协方差。用残差估计个股特有风险，再按当前波动率还原，计算组合方差与各项风险贡献。

```python
RiskSurfaceProducer(recipe: 'RiskDecompositionRecipe' = RiskDecompositionRecipe(kind='RiskDecompositionRecipe', recipe_id='SECTOR_FACTOR_IDIOSYNCRATIC_EWMA_RESCALED', return_unit='ONE_SESSION_OPEN_TO_OPEN_LOG_RETURN', conditional_volatility_decay=0.94, conditional_volatility_initialization_sessions=63, factor_fit_sessions=504, factor_fit_weighting='EQUAL_WEIGHT', residual_standardization='EWMA_CONDITIONAL_VOLATILITY', exposure_construction='ONE_HOT_FOUNDATION_SECTOR_KEY', factor_return_estimator='EQUAL_WEIGHT_SECTOR_MEAN', factor_covariance_estimator='SAMPLE_COVARIANCE_DDOF_1', missing_data_policy='ZERO_RESIDUAL_EWMA_STATE_HOLD', residual_clip_bound=10.0, idiosyncratic_estimator='SUM_SQUARES_OVER_ROWS_MINUS_SECTORS', variance_floor=1e-16, implementation_source_commit='d6fd71854e01a15d057fb5162891afa87bb4355e', implementation_source_blob='df83971dfc3df3d836b4c604bb83a96335e90bad', dense_materialization='NOT_REQUIRED', classification_authority='FOUNDATION_SECTOR_REVISION_MAP', recipe_hash='blake3:2037ef6ab8a8d9f8a2a911561828c079ad21806f8df29880fad753d360411820')) -> 'None'
book_risk(model: 'FactorIdiosyncraticRiskSurface', weights: 'NDArray[np.float64]') -> 'BookRisk'
```

## 返回值

组合的预期波动率和各只持仓的风险贡献。

## 说明与限制

同行业股票受共同因子影响，其余风险相互独立。

用 63 个交易日初始化波动率，再用 504 个交易日估计因子风险。数据不足的持仓单独列出，不纳入计算。

**持仓收益率的协方差矩阵**

$$
\Sigma = G \left( B F B^{\top} + E \right) G
$$

G 为个股当前波动率，B 表示行业归属，F 为行业因子协方差矩阵，E 为个股特有方差。

**下一交易日的方差**

$$
\sigma_{t+1}^2 = \lambda \sigma_t^2 + (1 - \lambda) r_t^2
$$

λ = 0.94 为衰减系数，rₜ 为第 t 日的对数收益率。

不同行业的股票可能同步波动，例如芯片企业与供电企业。

同一组同步波动的持仓来自多个行业。

结合持仓相关性分组和历史下跌情景判断。

采用行业因子是通行做法，具体估计方法由 AlphaLattice 设定。

## 另见

[指数加权波动率（EWMA）](ewma-volatility.md)
