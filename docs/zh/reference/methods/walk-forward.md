# 滚动样本外检验（含隔离期和预留样本）

因子在训练期之后仍然有效吗？

## 在 AlphaLattice 中使用

- `study summary` — `result`
- `study verify` — `result`
- `trial run` — `comparison`
- `trial show` — `comparison`

## 计算方法

用 756 个交易日确定因子方向，在随后 252 个交易日检验。窗口每次前移 252 个交易日，至少完成 3 轮。剔除收益期跨入下一段的观测，最后 252 个交易日留作封存样本，开发期间不读取。

```python
FactorWalkForwardPolicy(*, kind: Literal['FactorWalkForwardPolicy'] = 'FactorWalkForwardPolicy', mode: Literal['ROLLING'] = 'ROLLING', prediction_horizon_sessions: Literal[1, 5, 21] = 1, train_sessions: Annotated[int, Ge(ge=2)] = 756, purge_sessions: Annotated[int, Ge(ge=1)] = 1, validation_sessions: Annotated[int, Ge(ge=1)] = 252, step_sessions: Annotated[int, Ge(ge=1)] = 252, embargo_sessions: Annotated[int, Ge(ge=0)] = 0, sealed_holdout_sessions: Annotated[int, Ge(ge=1)] = 252, minimum_folds: Annotated[int, Ge(ge=1)] = 3, policy_hash: Annotated[str, _PydanticGeneralMetadata(pattern='^blake3:[0-9a-f]{64}$')]) -> None
_fold_orientation(training_ics: 'tuple[float, ...]') -> 'Literal[-1, 1] | None'
```

## 返回值

因子在训练样本之外的表现。

## 说明与限制

训练期内的规律可能延续到下一段。

至少需要 3 个完整的检验轮次，另留 252 个交易日作为封存样本。

训练期与检验期的市场环境可能不同。

总体均值主要由某一轮的结果决定。

逐轮核对检验结果。

带隔离期的滚动检验是通行做法。各段长度由 AlphaLattice 设定。

## 另见

[Time Series Split](https://scikit-learn.org/stable/modules/cross_validation.html#time-series-split)
