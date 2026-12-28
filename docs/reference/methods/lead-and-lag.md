# Lead–lag test

Does one stock tend to move before another?

## In AlphaLattice

- [analyze table](../commands/analyze-table.md) — `found` (In a test of which moves first.)

## The calculation

For each ordered pair, regress the second stock’s next-session return on the first stock’s current return. Control for the current returns of the second stock and the market. Use heteroskedasticity-robust standard errors and a cutoff that accounts for all pairs.

```python
moves_first(found: 'Table', column: 'str', market: 'Panel') -> 'Told'
_slope(came: 'Panel', driver: 'Panel', beside: 'Panel', index: 'Panel') -> 'tuple[float, float] | None'
```

## Returns

Whether one stock’s daily return helps explain the other stock’s next-day return.

## Notes and limits

Both stocks close at the same time.

At least 630 common sessions are required.

**Critical t value**

$$
c_m = F_{t_\nu}^{-1}\!\left((1 - \alpha)^{1/m}\right), \qquad \nu = \frac{n}{b} - 1
$$

m is the number of tries and n is the number of trading sessions. Each block spans b = 21 sessions by default. Models with longer forecast horizons may use longer blocks. The target error rate is α = 5%. F is the cumulative distribution function of Student’s t distribution with ν degrees of freedom.

Infrequent trading can create an apparent lag.

The same stock appears to lag every other stock.

Exclude that stock and rerun the test.

[White (1980). A Heteroskedasticity-Consistent Covariance Matrix Estimator and a Direct Test for Heteroskedasticity. Econometrica. https://doi.org/10.2307/1912934: A Heteroskedasticity-Consistent Covariance Matrix Estimator and a Direct Test for Heteroskedasticity](https://doi.org/10.2307/1912934)

## See also

[Šidák cutoff for multiple tries](bar-for-tries.md)
