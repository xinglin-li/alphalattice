# Maximum drawdown

How far did the value fall from its peak?

## In AlphaLattice

- [analyze compare](../commands/analyze-compare.md) — `deepest_fall_since`
- [analyze look](../commands/analyze-look.md) — `deepest_fall`, `deepest_fall_since`
- [strategy judge](../commands/strategy-judge.md) — `strategy`, `held_list`

## The calculation

Divide each day’s value by the highest value reached so far and subtract one. Take the lowest result.

```python
maximum_drawdown(log_returns: 'FloatArray') -> 'float'
_deepest(path: 'Array') -> 'tuple[int, int]'
```

## Returns

The largest decline from a peak to a later low during the period.

## Notes and limits

The period includes a market decline.

Prices for at least two trading sessions.

**Maximum drawdown**

$$
\min_t \left( \frac{V_t}{\max_{s \le t} V_s} - 1 \right)
$$

Vₜ is the value on day t of one dollar invested at the start.

A short or calm period can understate risk. Future drawdowns may be larger.

Check the dates covered by the calculation.

Review the portfolio’s historical decline scenarios in the risk analysis.

This is a standard measure. No specific paper is cited.

## Examples

A dollar invested at the start takes successive values of 1.00, 1.20, 0.90, 1.10 and 1.30.

```python docs-example
import numpy as np

worth = np.array([1.00, 1.20, 0.90, 1.10, 1.30])
fall = worth / np.maximum.accumulate(worth) - 1
print(f"{fall.min():.1%}")
```

```text
-25.0%
```

The decline from 1.20 to 0.90 gives a maximum drawdown of -25.0%. The final value still reaches a new high.
