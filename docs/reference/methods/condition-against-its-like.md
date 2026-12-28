# Test for a difference in conditional returns

Do subsequent returns differ when the condition holds?

## In AlphaLattice

- [analyze table](../commands/analyze-table.md) — `found` (In a test of a condition.)

## The calculation

Compare stocks that meet the condition with those that do not on the same trading day. For one stock, compare its own days with and without the condition. Test the mean difference using a block standard error and a cutoff adjusted for all comparisons. Report the minimum detectable difference when available.

```python
test(found: 'Table', when: 'str', outcome: 'str') -> 'Told'
apart(some: 'Panel', others: 'Panel', spans: 'int') -> 'Mean | None'
```

## Returns

The difference in mean forward returns between the two groups and its significance.

## Notes and limits

The two groups differ only in whether they meet the condition.

A verdict requires at least 630 sessions.

**Standard error of the mean**

$$
\mathrm{se} = \sqrt{\frac{b}{n} \cdot \frac{1}{n} \sum_{i=1}^{n} \left(\bar{x}_{i,b} - \bar{x}\right)^2}
$$

x̄ is the mean over n sessions. The block mean x̄ᵢ,ᵦ covers b sessions starting on day i, wrapping from the last day back to the first.

**Critical t value**

$$
c_m = F_{t_\nu}^{-1}\!\left((1 - \alpha)^{1/m}\right), \qquad \nu = \frac{n}{b} - 1
$$

m is the number of tries and n is the number of trading sessions. Each block spans b = 21 sessions by default. Models with longer forecast horizons may use longer blocks. The target error rate is α = 5%. F is the cumulative distribution function of Student’s t distribution with ν degrees of freedom.

Few sessions may meet the condition.

The minimum detectable difference exceeds a plausible effect.

Report the result as inconclusive.

The calculation compares two means and preserves trading-day order.

## See also

[Block standard error of the mean](block-error.md) · [Šidák cutoff for multiple tries](bar-for-tries.md)
