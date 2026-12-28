# Brier score for a probability forecast

How accurate was the probability recorded before the test?

## In AlphaLattice

- [strategy judge](../commands/strategy-judge.md) — `chance` (Where a chance was given before the test.)

## The calculation

Code the outcome as one if the strategy’s lead or the model’s ranking measure is positive, and zero otherwise. Square the difference between the recorded probability and that outcome.

```python
settled(given: 'float', result: 'FileResult | ScoresResult | None') -> 'Chance'
```

## Returns

The squared error of the probability forecast. Lower scores indicate smaller errors.

## Notes and limits

The probability was recorded before the test ran.

A completed test with enough data for a verdict.

**Brier score**

$$
(p - o)^2
$$

p is the probability recorded in advance. The outcome o equals one if the event occurred and zero otherwise.

A single score says little about forecast quality.

Check whether the score covers only one try.

Compare scores across multiple tries.

[Brier (1950). Verification of Forecasts Expressed in Terms of Probability. Monthly Weather Review. https://doi.org/10.1175/1520-0493(1950)078<0001:vofeit>2.0.co;2: Verification of Forecasts Expressed in Terms of Probability](https://doi.org/10.1175/1520-0493(1950)078<0001:vofeit>2.0.co;2)

## See also

[Brier score loss](https://scikit-learn.org/stable/modules/model_evaluation.html#brier-score-loss)

## Examples

The forecast assigned a probability of 0.7 to a positive lead. The strategy finished ahead.

```python docs-example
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

The score is 0.09. It would have been 0.49 without a lead. A forecast of one half scores 0.25 either way.
