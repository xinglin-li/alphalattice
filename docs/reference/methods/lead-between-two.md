# Test for a difference in returns

Which performed better, and was the difference significant?

## In AlphaLattice

- [analyze compare](../commands/analyze-compare.md) — `lead_a_year`, `lead_over_the_days`, `lead_needed`, `more_years`, `verdict` (For each after the first named.)

## The calculation

Annualize the average daily return difference. Use its block standard error and a two-sided cutoff adjusted for all pairs in the comparison. If the difference is inconclusive, estimate how many more years of similar data would be needed to distinguish the two.

```python
_beside(name: 'str', days: 'Together', at: 'int', against: 'int', lacks: 'list[Lack]') -> 'tuple[dict[str, Figure], str]'
```

## Returns

The direction of the lead and whether chance could explain it.

## Notes and limits

Neither subject was selected because of past gains.

The comparison requires 60 common sessions. Annualization requires 252, and a verdict requires 504.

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

Selecting a stock because its price rose introduces selection bias.

Check whether past performance prompted the comparison.

Start the comparison after the date you first identified the stock.

This combines a block standard error with a multiple-testing correction.

## See also

[Block standard error of the mean](block-error.md) · [Šidák cutoff for multiple tries](bar-for-tries.md)
