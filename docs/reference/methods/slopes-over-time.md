# Return regression with Newey–West standard errors

Which returns move together, and by how much?

## In AlphaLattice

- [analyze relate](../commands/analyze-relate.md) — `explained`, `adds`, `slope_alone`, `slope`, `slope_before`, `slope_lately`, `slope_change`

## The calculation

Fit daily returns by least squares. Add the market, the sector excluding the stock itself, then the other assets in order. Compute Newey–West standard errors with the authors’ lag rule. Estimate the slope separately for the latest 63 sessions and the preceding 252 sessions.

```python
slopes_over_time(values: 'FloatArray', beside: 'FloatArray') -> 'SlopesOverTime'
newey_west_lag(count: 'int') -> 'int'
```

## Returns

Regression coefficients and the share of return variation the model explains.

## Notes and limits

The same linear relationship holds on rising and falling days.

At least 60 common sessions are required. Comparing slopes requires the latest 63 sessions and the preceding 252.

Returns can track the market more closely on down days.

The average return on the market’s worst days differs markedly from the regression estimate.

Examine the market’s worst days separately.

[Newey, West (1987). A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix. Econometrica. https://doi.org/10.2307/1913610: A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix](https://doi.org/10.2307/1913610)

[Newey, West (1994). Automatic Lag Selection in Covariance Matrix Estimation. The Review of Economic Studies. https://doi.org/10.2307/2297912: Automatic Lag Selection in Covariance Matrix Estimation](https://doi.org/10.2307/2297912)

## See also

[statsmodels.regression.linear_model.OLS](https://www.statsmodels.org/stable/generated/statsmodels.regression.linear_model.OLS.html) · [statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html)
