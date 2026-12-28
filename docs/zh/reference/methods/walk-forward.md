# 滚动样本外检验（含隔离期和预留样本）

因子在训练期之后仍然有效吗？

任何人都能找出一条符合历史的规则。这里先用一段历史确定规则，再用之后没有见过的一段来检验，然后两段一起向前移动，重新开始。

假设某因子在训练期内与之后收益的秩相关系数为 -0.03，说明数值低的股票表现更好，因此方向取反。之后一年的相关系数为 -0.01。

记训练期确定的方向为 $\hat\delta$，取 1 或 -1，之后一年的相关系数为 $\rho$。用于检验的数值为：

$$
x = \hat\delta\, \rho \qquad x = (-1) \times (-0.01) = 0.01
$$

方向在新的一年里仍然成立，但关系弱于训练期。

## 结果怎样判读

除了平均值，还要看每一年的结果。如果五年中只有一年有效，平均值可能全靠那一年。反复用同一段历史检验不同的想法，这段历史就不再是没有见过的数据，因此最后一年一直保留到最终检验。

## 计算方法

用 756 个训练交易日确定因子方向，再用之后 252 个交易日检验。窗口每次前移 252 个交易日，至少重复 3 折。收益区间跨入下一阶段的日期予以剔除，最后 252 个交易日在研究过程中不使用。

**先定方向，再作检验**

$\rho_t$ 为第 $t$ 日的秩相关系数。在第 $k$ 折中，$\bar\rho_k$ 为训练期的均值，$\hat\delta_k$ 为由此确定的方向。$x_t$ 为检验所用的数值，只取该折的验证期。

$$
\hat\delta_k = \begin{cases} 1 & \bar\rho_k \ge 0 \\ -1 & \bar\rho_k < 0 \end{cases}, \qquad x_t = \hat\delta_k\, \rho_t
$$

## 说明与限制

训练期内的规律可能延续到下一段。

至少需要 3 个完整的检验轮次，另留 252 个交易日作为封存样本。

训练期与检验期的市场环境可能不同。总体均值主要由某一轮的结果决定。逐轮核对检验结果。

带隔离期的滚动检验是通行做法。各段长度由 AlphaLattice 设定。

## 在 AlphaLattice 中使用

- `study summary` — `result`
- `study verify` — `result`
- `trial run` — `comparison`
- `trial show` — `comparison`

### 返回值

因子在训练样本之外的表现。

## 另见

[Time Series Split](https://scikit-learn.org/stable/modules/cross_validation.html#time-series-split)

## 用 Python 计算

```python
FactorWalkForwardPolicy(*, kind: Literal['FactorWalkForwardPolicy'] = 'FactorWalkForwardPolicy', mode: Literal['ROLLING'] = 'ROLLING', prediction_horizon_sessions: Literal[1, 5, 21] = 1, train_sessions: Annotated[int, Ge(ge=2)] = 756, purge_sessions: Annotated[int, Ge(ge=1)] = 1, validation_sessions: Annotated[int, Ge(ge=1)] = 252, step_sessions: Annotated[int, Ge(ge=1)] = 252, embargo_sessions: Annotated[int, Ge(ge=0)] = 0, sealed_holdout_sessions: Annotated[int, Ge(ge=1)] = 252, minimum_folds: Annotated[int, Ge(ge=1)] = 3, policy_hash: Annotated[str, _PydanticGeneralMetadata(pattern='^blake3:[0-9a-f]{64}$')]) -> None
```
