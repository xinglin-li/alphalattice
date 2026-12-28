# Block standard error of the mean

How much sampling uncertainty is there in the daily mean?

The standard error tells you how far an average might be off by chance. Returns on nearby days are often alike, because the holdings hardly change. Treating every day as new evidence would make the error look too small, so AlphaLattice looks at whole blocks of days.

Take a strategy that led by 2, 3, -1, -2, 1 and 3 on six days, 1 on average. Good days and bad days come together. In blocks of two days:

<svg viewBox="0 0 360 152" aria-hidden="true"><rect class="one" x="20.9" y="32.1" width="19.9" height="33.9" rx="3"/><text x="30.9" y="146">1</text><rect class="one" x="70.6" y="15.1" width="19.9" height="50.9" rx="3"/><text x="80.6" y="146">2</text><rect class="one" x="120.3" y="66.0" width="19.9" height="17.0" rx="3"/><text x="130.3" y="146">3</text><rect class="one" x="170.1" y="66.0" width="19.9" height="33.9" rx="3"/><text x="180.0" y="146">4</text><rect class="one" x="219.8" y="49.0" width="19.9" height="17.0" rx="3"/><text x="229.7" y="146">5</text><rect class="one" x="269.5" y="15.1" width="19.9" height="50.9" rx="3"/><text x="279.4" y="146">6</text><rect class="one again" x="319.2" y="32.1" width="19.9" height="33.9" rx="3"/><text x="329.1" y="146">1</text><path class="mark" d="M1 49.0H359"/><path class="two" d="M23.9 23.6H87.5"/><path class="two" d="M73.6 49.0H137.2"/><path class="two" d="M123.3 91.5H187.0"/><path class="two" d="M173.0 74.5H236.7"/><path class="two" d="M222.8 32.1H286.4"/><path class="two" d="M272.5 23.6H336.1"/></svg>**<ul><li class="one">Lead of each day, 1 to 6; day 1 comes round again</li><li class="two">Mean of each block of two days</li><li class="mark">Mean of all days: 1.0</li></ul>**
Let $\two{\bar x_i}$ be the mean of the block that starts on day $i$, $\bar x$ the mean of all $n$ = 6 days and $b$ = 2 the length of a block. The standard error is:

$$
\widehat{\mathrm{se}} = \sqrt{\frac{b}{n} \cdot \frac{1}{n} \sum_{i=1}^{n} (\two{\bar x_i} - \bar x)^2} \qquad \widehat{\mathrm{se}} = \sqrt{\frac{2}{6} \times \two{2.33}} = 0.88
$$

Counting each day on its own would give 0.78, which is too confident.

## How to read the result

Read it beside the average it belongs to. An average several standard errors away from zero is hard to put down to chance. The error is too small when good and bad stretches last longer than a block, so check whether the lead comes from a single period.

## In the English example

In the [first study](../../examples/momentum-trials.md), the best version led by 8.11 points a year, with a standard error of 4.89 points.

## The calculation

The sample is cut into every run of 21 consecutive trading days, and the error is worked out from how far the means of those runs spread. When forward returns are tested, a block is at least 4 times the holding period.

**Means of the sample and of its blocks**

$x_t$ is the observation on day $t$, $\bar x$ the mean of all $n$ days and $\bar x_i$ the mean of the block of $b$ days that starts on day $i$. A block that runs past the last day goes on from the first.

$$
\bar x = \frac{1}{n} \sum_{t=1}^{n} x_t, \qquad \bar x_i = \frac{1}{b} \sum_{j=0}^{b-1} x_{i+j} \tag{1}
$$

**Standard error of the mean**

$\widehat{\mathrm{se}}(\bar x)$ is the standard error of the mean. The second factor is the variance of the $n$ block means in (1), and $n/b$ is the number of blocks the sample holds. Künsch (1989) lets no block run past the end of the sample; wrapping gives each day equal weight. Source: [Künsch (1989)](https://doi.org/10.1214/aos/1176347265).

$$
\widehat{\mathrm{se}}(\bar x) = \sqrt{\frac{b}{n} \cdot \frac{1}{n} \sum_{i=1}^{n} (\bar x_i - \bar x)^2} \tag{2}
$$

## Notes and limits

Dependence between trading days fades within one block.

With the default block length, an error estimate requires more than 21 sessions and a verdict requires at least 504.

The simulation used 2,500 samples of nine years each. The edge changed every three to six months and was worth two standard deviations a year while present. The false positive rate ranged from 9% to 13%, compared with a target of 5%. Check whether the lead comes mainly from a single period. Compare results year by year.

Wrapping the blocks gives each day equal weight. AlphaLattice sets the block length.

## In AlphaLattice

- [strategy judge](../commands/strategy-judge.md) — `ranking`, `first_names` (For a model, in place of a strategy's lead.)

### Returns

The estimated standard error of the daily mean.

## In Python

```python
error_of(days: FloatArray, *, together: int = 21) -> float | None
kept_together(ahead: int) -> int
```

## Sources

- [Künsch (1989). The Jackknife and the Bootstrap for General Stationary Observations. The Annals of Statistics.](https://doi.org/10.1214/aos/1176347265)
