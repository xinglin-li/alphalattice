# 行业因子风险模型

预计组合波动率有多高？哪些持仓贡献的风险最大？

组合的风险不等于各只股票风险的平均值。它取决于每只股票的权重、波动幅度，以及哪些股票会一起变动。这个模型用行业来描述股票之间的共同变动，并据此估计组合的波动率和风险来源。

假设某组合由两只股票各占一半，波动率分别为 20% 和 30%，相关系数为 0.5，因此协方差为 0.5 × 20 × 30 = 300。

记权重为 $w_i$，协方差矩阵为 $\Sigma$，组合波动率为 $\sigma_p$。来自第 $i$ 只股票的风险占比为：

$$
\frac{w_i\, (\Sigma w)_i}{\sigma_p^2} \qquad (\Sigma w)_2 = 0.5 \times 30^2 + 0.5 \times 300 = 600 \qquad \frac{0.5 \times 600}{475} = 63\%
$$

组合波动率为 21.8%。第二只股票只占一半资金，却承担了 63% 的风险。

## 结果怎样判读

把每项风险占比与其权重对照。风险占比明显高于权重的公司或行业，主导着组合的波动。模型只识别行业，因此业务相互依赖、但分属不同行业的公司，看起来会比实际更独立。

## 中文示例中的结果

示例工作区中，风险最集中的行业占组合权重的 28.6%，承担了 44.7% 的风险。组合方差中有 94% 来自股票之间的共同变动。

## 计算方法

先把每只股票的日对数收益率除以自身随时间变化的波动率，截去极端值并减去均值。每个行业的平均值作为一个因子，个股偏离行业的部分作为自身风险。两者均用 504 个交易日估计，再按当前波动率还原。

**持仓的协方差矩阵**

$\Sigma$ 为持仓收益率的协方差矩阵。$B$ 记录每只股票所属的行业，$\Omega$ 为行业因子的协方差矩阵，$\Delta$ 为个股特有方差构成的对角矩阵。$G$ 为对角矩阵，使股票 $i$ 的波动率等于其当前波动率 $\sigma_i$。$w$ 为持仓权重，$\sigma_p$ 为组合波动率。

$$
\Sigma = G \left( B\, \Omega\, B^{\top} + \Delta \right) G, \qquad G_{ii} = \frac{\sigma_i}{\sqrt{(B\, \Omega\, B^{\top} + \Delta)_{ii}}}, \qquad \sigma_p^2 = w^{\top} \Sigma\, w \tag{1}
$$

**风险占比**

$\rho_i$ 为第 $i$ 只股票在组合方差中的占比，$w_i$、$\Sigma$ 和 $\sigma_p$ 含义同 (1)。全部持仓的占比之和为一，行业的占比为其所含公司之和。

$$
\rho_i = \frac{w_i\, (\Sigma w)_i}{\sigma_p^2}, \qquad \sum_i \rho_i = 1 \tag{2}
$$

### 用到的方法

- [指数加权波动率（EWMA）](ewma-volatility.md)：当前的日波动率是多少？

## 说明与限制

同行业股票受共同因子影响，其余风险相互独立。

用 63 个交易日初始化波动率，再用 504 个交易日估计因子风险。数据不足的持仓单独列出，不纳入计算。

不同行业的股票可能同步波动，例如芯片企业与供电企业。同一组同步波动的持仓来自多个行业。结合持仓相关性分组和历史下跌情景判断。

采用行业因子是通行做法，具体估计方法由 AlphaLattice 设定。

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `volatility_annualized`, `volatility_per_session`, `shared_share`, `sectors`, `holdings`

### 返回值

组合的预期波动率和各只持仓的风险贡献。

## 用 Python 计算

```python
RiskSurfaceProducer(recipe: RiskDecompositionRecipe = RiskDecompositionRecipe(kind='RiskDecompositionRecipe', recipe_id='SECTOR_FACTOR_IDIOSYNCRATIC_EWMA_RESCALED', return_unit='ONE_SESSION_OPEN_TO_OPEN_LOG_RETURN', conditional_volatility_decay=0.94, conditional_volatility_initialization_sessions=63, factor_fit_sessions=504, factor_fit_weighting='EQUAL_WEIGHT', residual_standardization='EWMA_CONDITIONAL_VOLATILITY', exposure_construction='ONE_HOT_FOUNDATION_SECTOR_KEY', factor_return_estimator='EQUAL_WEIGHT_SECTOR_MEAN', factor_covariance_estimator='SAMPLE_COVARIANCE_DDOF_1', missing_data_policy='ZERO_RESIDUAL_EWMA_STATE_HOLD', residual_clip_bound=10.0, idiosyncratic_estimator='SUM_SQUARES_OVER_ROWS_MINUS_SECTORS', variance_floor=1e-16, implementation_source_commit='d6fd71854e01a15d057fb5162891afa87bb4355e', implementation_source_blob='df83971dfc3df3d836b4c604bb83a96335e90bad', dense_materialization='NOT_REQUIRED', classification_authority='FOUNDATION_SECTOR_REVISION_MAP', recipe_hash='blake3:2037ef6ab8a8d9f8a2a911561828c079ad21806f8df29880fad753d360411820')) -> None
book_risk(model: FactorIdiosyncraticRiskSurface, weights: NDArray[np.float64]) -> BookRisk
```
