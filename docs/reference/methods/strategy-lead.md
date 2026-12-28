# Lead over holding the same list

Did the strategy beat an equally weighted list after costs?

## In AlphaLattice

- [strategy judge](../commands/strategy-judge.md) — `lead`, `word`, `word_today`, `at_costs`, `since_written`

## Answer fields

| Name | Meaning |
| --- | --- |
| `word` | Verdict with the trials recorded at the test (text). |
| `word_today` | Verdict with the trials recorded today (text). |
| `lead.yearly` | Lead over the control (return fraction per year). |
| `lead.error` | Block standard error (return fraction per year). |
| `lead.needed_today` | Lead needed with the current trial count (return fraction per year). |

## The calculation

Subtract the equally weighted list’s daily return from the strategy’s on the same days, both after costs. Annualize the mean difference using 252 sessions per year. Test the lead using its block standard error and the cutoff for all recorded tries. If the lead passes, test the incremental lead against the same cutoff using the larger of the two standard errors. Fewer than 504 sessions are insufficient for a verdict. Today’s list alone cannot establish a historical lead.

```python
lead(strategy: 'FloatArray', held_list: 'FloatArray') -> 'Lead'
added_needs(found: 'Lead', adds: 'Lead', files: 'int', sessions: 'int') -> 'float'
word(found: 'Lead | None', files: 'int', sessions: 'int', *, adds: 'Lead | None', todays_members: 'bool', together: 'int' = 21) -> 'Word'
```

## Returns

The annualized lead over the equally weighted list and the incremental lead beyond earlier strategies.

## Notes and limits

The test uses the list as it was known on each trading day.

At least 504 trading sessions are required.

**Annualized lead**

$$
L = \frac{N}{n} \sum_{t=1}^{n} d_t
$$

dₜ is the strategy’s return on day t minus the equally weighted list’s return that day, both after costs. The sample contains n sessions, with N = 252 sessions per year.

**Conditions for a significant lead**

$$
n \ge n_0, \qquad L > c_m E, \qquad A > c_m \max(E_A, E)
$$

n is the number of sessions and n₀ = 504 is the minimum for a verdict. E is the annualized block standard error of lead L. The cutoff for m tries is cₘ. A is the annualized incremental lead and its standard error is E with subscript A. All conditions must hold. Skip the final condition if there are no earlier strategies. With today’s list, even a result above the cutoff remains inconclusive.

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

**Average daily contribution**

$$
a = \begin{cases} \bar{d} - \sum_j \beta_j \bar{d}_j & \lVert e - \bar{e} \rVert > \varepsilon \lVert d - \bar{d} \rVert \\ 0 & \lVert e - \bar{e} \rVert \le \varepsilon \lVert d - \bar{d} \rVert \end{cases} \qquad \mathrm{se}(a) = \mathrm{se}_b(e) \sqrt{\frac{n}{n - k}}
$$

d is the new strategy’s daily lead and dⱼ is the daily lead of earlier strategy j. The fit uses n sessions and k earlier strategies. β gives the least-squares weights. Subtracting the weighted sum of earlier leads from d gives the difference e. The formula uses its block standard error. If the variation in e is at most ε = 1e-09 times the variation in d, the test treats it as rounding error. The two series then differ by at most a constant, and both the contribution and its standard error are zero.

A backtest can apply today’s list to historical dates.

In that case the result cannot establish a lead.

Repeat the test with the list as it was known on each date.

The cited study describes bias from choosing an index. AlphaLattice uses the strategy’s own list and the larger standard error for the incremental test. Using the incremental error alone allowed a small, steady saving in trading costs to pass.

[Sensoy (2009). Performance evaluation and self-designated benchmark indexes in the mutual fund industry. Journal of Financial Economics. https://doi.org/10.1016/j.jfineco.2008.02.011: Performance evaluation and self-designated benchmark indexes in the mutual fund industry](https://doi.org/10.1016/j.jfineco.2008.02.011)

## See also

[Block standard error of the mean](block-error.md) · [Šidák cutoff for multiple tries](bar-for-tries.md) · [Incremental lead (spanning test)](added-to-earlier-files.md)

## Examples

Over 504 sessions the strategy led by 2.71 percentage points per year, with a standard error of 1.58 percentage points. There were no earlier tries.

```python docs-example
from scipy.special import stdtrit

lead, error, sessions = 2.71, 1.58, 504
together, luck = 21, 0.05
statistic = lead / error
cutoffs = [stdtrit(sessions / together - 1, (1 - luck) ** (1 / files)) for files in (1, 2)]
assert statistic > cutoffs[0]
assert statistic <= cutoffs[1]
for files, cutoff in enumerate(cutoffs, start=1):
    print(files, f"{cutoff:.5f}", f"{statistic:.5f}", f"{cutoff * error:.2f}")
```

```text
1 1.71387 1.71519 2.71
2 2.06240 1.71519 3.26
```

With one try, the cutoff is 1.71387 standard errors. The lead of 2.71 percentage points just clears it. With 2 tries, the required lead would rise to 3.26 percentage points and the same result would fall short.
