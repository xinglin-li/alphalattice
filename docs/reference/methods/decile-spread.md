# Top-minus-bottom decile spread

How much did the top decile earn relative to the bottom decile?

## In AlphaLattice

- `study summary` — `result`
- `study verify` — `result`

## The calculation

Rank stocks by factor value each day, assigning ties their average rank. Subtract the bottom decile’s mean forward simple return from the top decile’s. Average these daily spreads.

```python
decile_spread_from_ranks(ranks: 'FloatArray', finite_targets: 'FloatArray') -> 'float | None'
```

## Returns

The difference in subsequent returns between the highest and lowest factor groups.

## Notes and limits

Stocks at both ends could trade at the recorded prices.

At least 100 stocks per trading session.

A few small companies can dominate the two extreme groups.

Check for high daily turnover in the extreme groups.

Check the strategy test for results after costs.

Grouping by decile is standard practice. No specific paper is cited.

## Examples

Rank twenty stocks by factor value. Returns increase slightly with each step in rank.

```python docs-example
import numpy as np

earned = np.linspace(-0.010, 0.028, 20)
tenth = len(earned) // 10
print(f"{earned[-tenth:].mean() - earned[:tenth].mean():.2%}")
```

```text
3.60%
```

The average return spread between the two highest and two lowest stocks is 3.60%.
