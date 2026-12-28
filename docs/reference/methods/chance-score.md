# Brier score for a probability forecast

How accurate was the probability recorded before the test?

Before a test, you or your agent can say how likely it is to succeed. This score compares the statement with what happened. Zero is perfect, and one is as wrong as possible.

Take a statement that a strategy will lead its list with a probability of 70%. It does lead.

Let $p$ be the probability stated and $o$ the outcome, 1 if it came true and 0 if not. The score is:

$$
B = (p - o)^2 \qquad B = (0.7 - 1)^2 = 0.09
$$

Had it not led, the score would be 0.49. Saying 50% every time always gives 0.25.

## How to read the result

Judge the mean over many statements. Below 0.25, they were better than always saying 50%. A single score means little, since even a good statement of 70% is wrong three times in ten.

## The calculation

The stated probability is compared with what happened. An outcome is a success if the strategy's lead, or the model's rank correlation, is above zero.

**Brier score of one forecast**

$p$ is the probability stated in advance, and the outcome $o$ is $1$ if the event came true and $0$ if not. $B$ is the score, and $0$ is best. Brier (1950) adds the same square for the event not happening, which doubles the score. Source: [Brier (1950)](https://doi.org/10.1175/1520-0493(1950)078<0001:vofeit>2.0.co;2).

$$
B = (p - o)^2
$$

## Notes and limits

The probability was recorded before the test ran.

A completed test with enough data for a verdict.

A single score says little about forecast quality. Check whether the score covers only one try. Compare scores across multiple tries.

## In AlphaLattice

- [strategy judge](../commands/strategy-judge.md) — `chance` (Where a chance was given before the test.)

### Returns

The squared error of the probability forecast. Lower scores indicate smaller errors.

## See also

[Brier score loss](https://scikit-learn.org/stable/modules/model_evaluation.html#brier-score-loss)

## In Python

The forecast assigned a probability of 0.7 to a positive lead. The strategy finished ahead.

```python
for given in (0.7, 0.5):
    for came in (1, 0):
        print(given, came, f"{(given - came) ** 2:.2f}")
```

```text
0.7 1 0.09
0.7 0 0.49
0.5 1 0.25
0.5 0 0.25
```

```python
settled(given: float, result: FileResult | ScoresResult | None) -> Chance
```

The score is 0.09. It would have been 0.49 without a lead. A forecast of one half scores 0.25 either way.

## Sources

- [Brier (1950). Verification of Forecasts Expressed in Terms of Probability. Monthly Weather Review.](https://doi.org/10.1175/1520-0493(1950)078<0001:vofeit>2.0.co;2)
