# Block standard error of the mean

How much sampling uncertainty is there in the daily mean?

## In AlphaLattice

- [strategy judge](../commands/strategy-judge.md) — `ranking`, `first_names` (For a model, in place of a strategy's lead.)

## The calculation

Start a block of 21 sessions on each trading day, wrapping back to the start of the sample as needed. Divide the sample length by the block length to get the effective block count. Divide the standard deviation of the block means by the square root of this count. For forward returns, use 4 times the holding period if that gives a longer block.

```python
error_of(days: 'FloatArray', *, together: 'int' = 21) -> 'float | None'
kept_together(ahead: 'int') -> 'int'
```

## Returns

The estimated standard error of the daily mean.

## Notes and limits

Dependence between trading days fades within one block.

With the default block length, an error estimate requires more than 21 sessions and a verdict requires at least 504.

**Standard error of the mean**

$$
\mathrm{se} = \sqrt{\frac{b}{n} \cdot \frac{1}{n} \sum_{i=1}^{n} \left(\bar{x}_{i,b} - \bar{x}\right)^2}
$$

x̄ is the mean over n sessions. The block mean x̄ᵢ,ᵦ covers b sessions starting on day i, wrapping from the last day back to the first.

The simulation used 2,500 samples of nine years each. The edge changed every three to six months and was worth two standard deviations a year while present. The false positive rate ranged from 9% to 13%, compared with a target of 5%.

Check whether the lead comes mainly from a single period.

Compare results year by year.

Wrapping the blocks gives each day equal weight. AlphaLattice sets the block length.

[Künsch (1989). The Jackknife and the Bootstrap for General Stationary Observations. The Annals of Statistics. https://doi.org/10.1214/aos/1176347265: The Jackknife and the Bootstrap for General Stationary Observations](https://doi.org/10.1214/aos/1176347265)
