# Test for differences across market regimes

Does the signal’s performance depend on the market regime?

## In AlphaLattice

- [analyze table](../commands/analyze-table.md) — `found` (In a test of two states of the market.)

## The calculation

Regress the daily return spread between groups on a market regime indicator. Use robust standard errors with at least 21 lags, keeping missing sessions in their calendar positions. Adjust the cutoff for all tests.

```python
regimes(found: 'Table', sort: 'Sorted', when: 'str') -> 'Told'
```

## Returns

The difference between the two regimes’ mean return spreads.

## Notes and limits

The regime was known at the close on each date.

At least 30 months are required. Both regimes must span enough months and separate periods.

**Critical t value**

$$
c_m = F_{t_\nu}^{-1}\!\left((1 - \alpha)^{1/m}\right), \qquad \nu = \frac{n}{b} - 1
$$

m is the number of tries and n is the number of trading sessions. Each block spans b = 21 sessions by default. Models with longer forecast horizons may use longer blocks. The target error rate is α = 5%. F is the cumulative distribution function of Student’s t distribution with ν degrees of freedom.

A regime may occur in only one or two separate periods.

Check the number of distinct periods in each regime.

Report the result as inconclusive.

[Newey, West (1987). A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix. Econometrica. https://doi.org/10.2307/1913610: A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix](https://doi.org/10.2307/1913610)

## See also

[Return spreads by score group](sorted-groups.md) · [Šidák cutoff for multiple tries](bar-for-tries.md) · [statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html)
