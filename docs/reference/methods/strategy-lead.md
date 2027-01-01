# Lead over holding the same list

Did the strategy beat an equally weighted list after costs?

This test answers two questions. How much more did the strategy earn each year than holding every company on its list equally? And is that lead large enough to rule out chance? The t value answers the second: it counts how many standard errors fit into the lead.

Take a strategy that led by 6 points a year over eight years, with a standard error of 2 points. Eight versions were tested, which puts the threshold at 2.54. The lead is 3 standard errors long, so it passes:

<svg viewBox="0 0 360 106" aria-hidden="true"><rect class="one" x="1" y="30" width="314.4" height="26" rx="3"/><rect class="two" x="1.0" y="66" width="103.5" height="26" rx="3"/><text class="on" x="11.0" y="84">1</text><rect class="two" x="106.5" y="66" width="103.5" height="26" rx="3"/><text class="on" x="116.5" y="84">2</text><rect class="two" x="211.9" y="66" width="103.5" height="26" rx="3"/><text class="on" x="221.9" y="84">3</text><path class="mark" d="M267.6 20V100"/><text x="267.6" y="13">2.54</text></svg>**<ul><li class="one">Annualized lead: 6 points</li><li class="two">Standard error: 2 points each</li><li class="mark">Threshold: 2.54 standard errors</li></ul>**
Let $\one{L}$ be the annualized lead and $\two{\widehat{\mathrm{se}}(L)}$ its standard error. The t value is their ratio:

$$
T = \frac{\one{L}}{\two{\widehat{\mathrm{se}}(L)}} \qquad T = \frac{\one{6}}{\two{2}} = 3
$$

With a standard error of 3 points, the same lead would come to a t value of 2 and fail.

## How to read the result

A high t value means the lead stands well clear of its own uncertainty. Near zero, it cannot be told from chance. Below zero, the strategy trailed its list. A high value misleads when the list holds only companies that are still there today, or when many versions were tried and not counted.

| Result | When |
| --- | --- |
| **Passed** | The t value is above the threshold for every test run so far, the list is the one known on each day, and earlier strategies do not already explain the lead. |
| **Failed** | The t value is not above the threshold, whichever list was used. A strategy that clearly trails is counted here too. |
| **Undetermined** | The t value is above the threshold, but the backtest applied today’s companies to past years. |
| **Explained by earlier ones** | The t value is above the threshold, but strategies tested earlier already explain the lead. |
| **Too short to tell** | The backtest has fewer than 504 trading days. |

## In the example

In the [first study](../../examples/momentum-trials.md), the best of eight versions led by 15.71 points a year with a standard error of 6.21 points. Its t value of 2.53 is below the threshold of 2.54, so it failed.

## The calculation

The annualized lead is the average daily difference between the strategy and its equally weighted list, over 252 sessions a year. Both are measured after trading costs.

**Annualized lead**

$r^{\mathrm{s}}_t$ and $r^{\mathrm{ew}}_t$ are the simple returns on day $t$ of the strategy and of its equally weighted list, both after trading costs. Over $n$ trading days, $d_t$ is the daily lead and $\bar d$ its mean. With $A$ = 252 trading days in a year, $L$ is the annualized lead. Source: [Sensoy (2009)](https://doi.org/10.1016/j.jfineco.2008.02.011).

$$
d_t = r^{\mathrm{s}}_t - r^{\mathrm{ew}}_t, \qquad \bar d = \frac{1}{n} \sum_{t=1}^{n} d_t, \qquad L = A\, \bar d \tag{1}
$$

**Hypotheses**

The null hypothesis $H_0$ says that the expected daily lead is zero or less. The alternative $H_1$ says that it is above zero. The test is one-sided, so a strategy that trails its list cannot pass.

$$
H_0:\ \mathbb{E}[d_t] \le 0, \qquad H_1:\ \mathbb{E}[d_t] > 0 \tag{2}
$$

**Test statistic**

$\widehat{\mathrm{se}}(\bar d)$ is the block standard error of $\bar d$. Holdings change little from one day to the next, so the error is estimated from blocks of $b$ = 21 trading days. Annualizing both sides leaves the ratio as it is: $T = L / \widehat{\mathrm{se}}(L)$. Künsch (1989) keeps the blocks inside the sample; here they wrap from the last day to the first, so that each day has equal weight. Source: [Künsch (1989)](https://doi.org/10.1214/aos/1176347265).

$$
T = \frac{\bar d}{\widehat{\mathrm{se}}(\bar d)} \tag{3}
$$

**Rule of rejection**

Reject $H_0$ when $T$ from (3) exceeds the threshold $c_m$. $F_{t_\nu}$ is the distribution function of Student’s $t$ with $\nu$ degrees of freedom. After $m$ tests, $\alpha$ = 5% is the probability that at least one passes by chance, if the tests are independent as Šidák (1967) assumes. Counting the $n/b$ blocks as independent observations is AlphaLattice’s own approximation. Under 504 trading days, no verdict is given. Source: [Šidák (1967)](https://doi.org/10.1080/01621459.1967.10482935).

$$
T > c_m, \qquad c_m = F^{-1}_{t_\nu}\!\left((1 - \alpha)^{1/m}\right), \qquad \nu = \frac{n}{b} - 1 \tag{4}
$$

**Lead beyond earlier strategies**

This applies only when (4) holds and other strategies were tested before. $\hat a$ is the mean daily lead that a fixed mix of them does not explain, and $\widehat{\mathrm{se}}(\hat a)$ its standard error. Huberman and Kandel (1987) test the intercept and the weights together. Here the intercept alone is tested, against the larger of the two errors, so that a small, steady saving in costs does not pass. Source: [Huberman, Kandel (1987)](https://doi.org/10.1111/j.1540-6261.1987.tb03917.x).

$$
\hat a > c_m \max\left\{\widehat{\mathrm{se}}(\hat a),\ \widehat{\mathrm{se}}(\bar d)\right\} \tag{5}
$$

### Methods it uses

- [Block standard error of the mean](block-error.md): How much sampling uncertainty is there in the daily mean?
- [Threshold for multiple tests (Šidák)](bar-for-tries.md): After several tries, is the best result still statistically significant?
- [Incremental lead (spanning test)](added-to-earlier-files.md): Can a fixed mix of earlier strategies explain the new strategy’s lead?

## Notes and limits

The test uses the list as it was known on each trading day.

At least 504 trading sessions are required.

A backtest can apply today’s list to historical dates. A t value up to the threshold then reads “Failed”, and one above it reads “Undetermined”. Repeat the test with the list as it was known on each date.

Sensoy (2009) describes the bias that comes from choosing an index. AlphaLattice therefore compares a strategy with its own list. [Zipline replay](../../guide/handbook/methods.md#zipline) reports the independently calculated book returns.

## In AlphaLattice

- [strategy judge](../commands/strategy-judge.md) — `lead`, `word`, `word_today`, `at_costs`, `since_written`

### Returns

The annualized lead over the equally weighted list and the incremental lead beyond earlier strategies.

### Answer fields

| Name | Meaning |
| --- | --- |
| `word` | Verdict with the trials recorded at the test (text). |
| `word_today` | Verdict with the trials recorded today (text). |
| `lead.yearly` | Lead over the control (return fraction per year). |
| `lead.error` | Block standard error (return fraction per year). |
| `lead.needed_today` | Lead needed with the current trial count (return fraction per year). |

## In Python

Over 504 sessions the strategy led by 2.71 percentage points per year, with a standard error of 1.58 percentage points. There were no earlier tests.

```python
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

```python
lead(strategy: FloatArray, held_list: FloatArray, *, annual_sessions: float = 252.0, together: int = 21) -> Lead
added_needs(found: Lead, adds: Adds, files: int, sessions: int) -> float
word(found: Lead | None, files: int, sessions: int, *, adds: Adds | None, todays_members: bool, together: int = 21) -> Word
```

After one test, the t value of 1.71519 is just above the threshold of 1.71387. After two tests the threshold rises to 2.06240, and the same t value falls below it.

## Sources

- [Sensoy (2009). Performance evaluation and self-designated benchmark indexes in the mutual fund industry. Journal of Financial Economics.](https://doi.org/10.1016/j.jfineco.2008.02.011)
- [Künsch (1989). The Jackknife and the Bootstrap for General Stationary Observations. The Annals of Statistics.](https://doi.org/10.1214/aos/1176347265)
- [Šidák (1967). Rectangular Confidence Regions for the Means of Multivariate Normal Distributions. Journal of the American Statistical Association.](https://doi.org/10.1080/01621459.1967.10482935)
- [Huberman, Kandel (1987). Mean-Variance Spanning. The Journal of Finance.](https://doi.org/10.1111/j.1540-6261.1987.tb03917.x)
