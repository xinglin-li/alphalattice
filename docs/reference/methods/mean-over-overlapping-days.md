# Newey–West test of a mean with overlapping returns

Is the mean significant when return windows overlap?

## In AlphaLattice

- `study summary` — `result`
- `study verify` — `result`
- `trial run` — `comparison`
- `trial show` — `comparison`

## The calculation

Divide the sample mean by its Newey–West standard error. Use the larger of the holding period minus one and the lag from the Newey–West rule, capped at the sample size minus one. Compute the two-sided p-value from the standard normal distribution.

```python
newey_west_mean_test(values: 'FloatArray', *, minimum_lag: 'int' = 0) -> 'NeweyWestResult'
```

## Returns

Whether the average rank correlation or the average return spread between the top and bottom groups differs significantly from zero.

## Notes and limits

The sample contains many trading days.

Use the observations in the walk-forward test.

With long holding periods, 12 of 100 samples with no effect still produced false positives.

Check whether the holding period extends beyond a few sessions.

Use a higher critical value or a block standard error.

[Newey, West (1987). A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix. Econometrica. https://doi.org/10.2307/1913610: A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix](https://doi.org/10.2307/1913610)

[Newey, West (1994). Automatic Lag Selection in Covariance Matrix Estimation. The Review of Economic Studies. https://doi.org/10.2307/2297912: Automatic Lag Selection in Covariance Matrix Estimation](https://doi.org/10.2307/2297912)

## See also

[statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html)
