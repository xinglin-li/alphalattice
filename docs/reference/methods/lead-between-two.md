# Test for a difference in returns

Which performed better, and was the difference significant?

Over any period, one of two stocks did better. This test asks whether the gap says something about the two, or whether chance would often produce one as large.

Take two funds with four years in common. One earned 4 points a year more than the other, with a standard error of 3 points. The difference is 1.33 standard errors long, and it would have to reach 2.01:

<svg viewBox="0 0 360 106" aria-hidden="true"><rect class="one" x="1" y="30" width="199.2" height="26" rx="3"/><rect class="two" x="1.0" y="66" width="148.9" height="26" rx="3"/><text class="on" x="11.0" y="84">1</text><rect class="two" x="151.9" y="66" width="48.3" height="26" rx="3"/><text class="on" x="161.9" y="84">2</text><path class="mark" d="M302.7 20V100"/><text x="302.7" y="13">2.01</text></svg>**<ul><li class="one">Difference a year: 4 points</li><li class="two">Standard error: 3 points each</li><li class="mark">Threshold: 2.01 standard errors</li></ul>**
Let $\one{L}$ be the difference a year and $\two{\widehat{\mathrm{se}}(L)}$ its standard error. The test compares their ratio with the threshold:

$$
T = \frac{\one{L}}{\two{\widehat{\mathrm{se}}(L)}} \qquad T = \frac{\one{4}}{\two{3}} = 1.33
$$

So the two cannot be told apart yet. The gap would have to be 6.0 points a year. If it stays at 4, about 5 more years of data would settle it.

## How to read the result

A significant difference means that chance alone would rarely give a gap this large. One that is not significant does not mean the two are equal, only that the data cannot tell. The test misleads if one of them was chosen because it had already risen: count from the day you chose it.

## In the English example

In [JPMorgan and Bank of America](../../ask/compare.md), ten years of shared history show a gap of 4.8 points a year with a standard error of 4.2 points. It would take 8.3 points to rule out chance.

## The calculation

The mean daily difference between two returns, set against its block standard error. Either side may lead, so the test is two-sided. If the difference could be chance, the answer says how many more years of similar data it would take to tell the two apart.

**Annualized difference**

$r_{i,t}$ and $r_{0,t}$ are the simple returns on day $t$ of asset $i$ and of the first one named, over the $n$ days they share. $d_t$ is the daily difference, $\bar d$ its mean and $L$ the difference a year, with $A$ = 252 trading days in a year. If they share less than a year, the answer gives $n\, \bar d$ instead.

$$
d_t = r_{i,t} - r_{0,t}, \qquad \bar d = \frac{1}{n} \sum_{t=1}^{n} d_t, \qquad L = A\, \bar d \tag{1}
$$

**Hypotheses**

The null hypothesis $H_0$ says that the expected daily difference is zero. The alternative $H_1$ allows either one to lead.

$$
H_0:\ \mathbb{E}[d_t] = 0, \qquad H_1:\ \mathbb{E}[d_t] \ne 0 \tag{2}
$$

**Rule of rejection**

$T$ is the test statistic and $\widehat{\mathrm{se}}(\bar d)$ the block standard error, from blocks of $b$ = 21 days. Reject $H_0$ when $|T|$ exceeds the threshold $c_{2m}$. $m$ is the number of comparisons in the answer, and each counts as two tests because it is read in both directions. $\alpha$ = 5% is the probability that any of them passes by chance, and $F_{t_\nu}$ the distribution function of Student's $t$ with $\nu$ degrees of freedom. Under 504 shared days, no verdict is given.

$$
T = \frac{\bar d}{\widehat{\mathrm{se}}(\bar d)}, \qquad |T| > c_{2m}, \qquad c_{2m} = F^{-1}_{t_\nu}\!\left((1 - \alpha)^{1/(2m)}\right), \qquad \nu = \frac{n}{b} - 1 \tag{3}
$$

**Years still needed**

$Y_{+}$ is given when $H_0$ stands. It takes the difference and the variability of the days seen as they are: the standard error then shrinks with the square root of time, until $|T|$ reaches the threshold. The answer rounds it up to whole years, and leaves it out above 50.

$$
Y_{+} = \frac{n}{A} \left( \left( \frac{c_{2m}}{T} \right)^2 - 1 \right) \tag{4}
$$

### Methods it uses

- [Block standard error of the mean](block-error.md): How much sampling uncertainty is there in the daily mean?
- [Threshold for multiple tests (Šidák)](bar-for-tries.md): After several tries, is the best result still statistically significant?

## Notes and limits

Neither subject was selected because of past gains.

The comparison requires 60 common sessions. Annualization requires 252, and a verdict requires 504.

Selecting a stock because its price rose introduces selection bias. Check whether past performance prompted the comparison. Start the comparison after the date you first identified the stock.

This combines a block standard error with a multiple-testing correction.

## In AlphaLattice

- [analyze compare](../commands/analyze-compare.md) — `lead_a_year`, `lead_over_the_days`, `lead_needed`, `more_years`, `verdict` (For each after the first named.)

### Returns

The direction of the lead and whether chance could explain it.
