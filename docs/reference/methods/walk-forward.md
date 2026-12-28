# Walk-forward validation with a gap and a holdout

Does the factor still work on data outside the training period?

Anyone can find a rule that fits the past. Here the rule is fixed on one stretch of history and judged on the next, which it has not seen. Then both move forward and it starts again.

Take a factor whose rank correlation with later returns was -0.03 over the training years. Low values did better, so its direction is turned round. Over the next year the correlation was -0.01.

Let $\hat\delta$ be the direction learned, 1 or -1, and $\rho$ the correlation of the next year. The figure that counts is:

$$
x = \hat\delta\, \rho \qquad x = (-1) \times (-0.01) = 0.01
$$

The direction held in the new year, though the relation was weaker than in training.

## How to read the result

Look at each year as well as the average. A factor that works in one year out of five may owe its average to that year. Testing many ideas on the same years uses them up, which is why the last year stays closed until the end.

## The calculation

The direction of a factor is fixed on 756 training days and tested on the 252 days that follow. The window then moves on by 252 days, for at least 3 folds. Days whose outcome reaches into the next period are left out, and the last 252 days stay closed during development.

**Direction learned, then tested**

$\rho_t$ is the rank correlation on day $t$. In fold $k$, $\bar\rho_k$ is its mean over the training days and $\hat\delta_k$ the direction it gives. $x_t$ is the figure tested, on the validation days of that fold alone.

$$
\hat\delta_k = \begin{cases} 1 & \bar\rho_k \ge 0 \\ -1 & \bar\rho_k < 0 \end{cases}, \qquad x_t = \hat\delta_k\, \rho_t
$$

## Notes and limits

Patterns observed during training can persist into the next period.

At least 3 complete folds and a separate holdout of 252 sessions are required.

Market conditions can change between training and validation. One fold accounts for most of the average result. Inspect each fold separately.

Walk-forward validation with a gap is standard practice. AlphaLattice sets the window lengths.

## In AlphaLattice

- `study summary` — `result`
- `study verify` — `result`
- `trial run` — `comparison`
- `trial show` — `comparison`

### Returns

Evidence of factor performance on data outside the training sample.

## See also

[Time Series Split](https://scikit-learn.org/stable/modules/cross_validation.html#time-series-split)

## In Python

```python
FactorWalkForwardPolicy(*, kind: Literal['FactorWalkForwardPolicy'] = 'FactorWalkForwardPolicy', mode: Literal['ROLLING'] = 'ROLLING', prediction_horizon_sessions: Literal[1, 5, 21] = 1, train_sessions: Annotated[int, Ge(ge=2)] = 756, purge_sessions: Annotated[int, Ge(ge=1)] = 1, validation_sessions: Annotated[int, Ge(ge=1)] = 252, step_sessions: Annotated[int, Ge(ge=1)] = 252, embargo_sessions: Annotated[int, Ge(ge=0)] = 0, sealed_holdout_sessions: Annotated[int, Ge(ge=1)] = 252, minimum_folds: Annotated[int, Ge(ge=1)] = 3, policy_hash: Annotated[str, _PydanticGeneralMetadata(pattern='^blake3:[0-9a-f]{64}$')]) -> None
```
