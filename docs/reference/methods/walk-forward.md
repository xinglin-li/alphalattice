# Walk-forward validation with a gap and a holdout

Does the factor still work on data outside the training period?

## In AlphaLattice

- `study summary` — `result`
- `study verify` — `result`
- `trial run` — `comparison`
- `trial show` — `comparison`

## The calculation

Determine the factor’s direction from 756 training sessions. Test it over the next 252 validation sessions. Advance by 252 sessions and repeat for at least 3 folds. Exclude observations whose outcomes overlap the next period. Reserve the final 252 sessions and leave them out of development.

```python
FactorWalkForwardPolicy(*, kind: Literal['FactorWalkForwardPolicy'] = 'FactorWalkForwardPolicy', mode: Literal['ROLLING'] = 'ROLLING', prediction_horizon_sessions: Literal[1, 5, 21] = 1, train_sessions: Annotated[int, Ge(ge=2)] = 756, purge_sessions: Annotated[int, Ge(ge=1)] = 1, validation_sessions: Annotated[int, Ge(ge=1)] = 252, step_sessions: Annotated[int, Ge(ge=1)] = 252, embargo_sessions: Annotated[int, Ge(ge=0)] = 0, sealed_holdout_sessions: Annotated[int, Ge(ge=1)] = 252, minimum_folds: Annotated[int, Ge(ge=1)] = 3, policy_hash: Annotated[str, _PydanticGeneralMetadata(pattern='^blake3:[0-9a-f]{64}$')]) -> None
_fold_orientation(training_ics: 'tuple[float, ...]') -> 'Literal[-1, 1] | None'
```

## Returns

Evidence of factor performance on data outside the training sample.

## Notes and limits

Patterns observed during training can persist into the next period.

At least 3 complete folds and a separate holdout of 252 sessions are required.

Market conditions can change between training and validation.

One fold accounts for most of the average result.

Inspect each fold separately.

Walk-forward validation with a gap is standard practice. AlphaLattice sets the window lengths.

## See also

[Time Series Split](https://scikit-learn.org/stable/modules/cross_validation.html#time-series-split)
