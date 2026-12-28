# Maximum drawdown

How far did the value fall from its peak?

Maximum drawdown is the deepest fall from a high to a later low. It is what you would have lost with the worst timing: in at the top and out at the bottom.

Take a dollar that is worth 1.00, 1.20, 0.90, 1.10 and 1.30 in turn. It ends at a new high, yet it once fell from 1.20 to 0.90:

<svg viewBox="0 0 360 140" aria-hidden="true"><polyline class="one" points="14.0,93.5 94.0,48.5 174.0,116.0 254.0,71.0 334.0,26.0"/><path class="mark" d="M94.0 48.5H174.0"/><path class="two" d="M174.0 48.5V116.0"/><text x="14.0" y="83.5">1.00</text><text x="94.0" y="38.5">1.20</text><text x="174.0" y="134.0">0.90</text><text x="254.0" y="61.0">1.10</text><text x="334.0" y="16.0">1.30</text></svg>**<ul><li class="one">Value of one dollar</li><li class="two">The deepest fall: 25.0%</li><li class="mark">The high before it: 1.20</li></ul>**
Let $\one{V_t}$ be the value on day $t$, counted from day 0, and $M_t$ the highest value so far. The drawdown on day $t$ is:

$$
\two{D_t} = 1 - \frac{\one{V_t}}{M_t} \qquad \two{D_2} = 1 - \frac{\one{0.90}}{1.20} = \two{25.0\%}
$$

A fall of 25.0% takes a rise of 33.3% to make good.

## How to read the result

Ask whether you could have held on through a fall of that size. Compare drawdowns only over the same dates, because a longer period has had more chances to fall. A short or calm period understates what may still come.

## In the English example

In the [first study](../../examples/momentum-trials.md), the best version fell 38.0% at its deepest, against 36.2% for its list.

## The calculation

Each day's value is set against the highest value so far. The largest of these falls is the maximum drawdown.

**Drawdown on a day**

$r_t$ is the simple return on day $t$ and $V_t$ the value of one dollar put in at the start. $M_t$ is the highest value up to that day, the start included, and $D_t$ the fall from it.

$$
V_0 = 1, \qquad V_t = V_{t-1} (1 + r_t), \qquad M_t = \max_{0 \le u \le t} V_u, \qquad D_t = 1 - \frac{V_t}{M_t} \tag{1}
$$

**Maximum drawdown**

$D_{\max}$ is the largest fall in (1) over $n$ days. Pages show it with a minus sign, since it is a loss.

$$
D_{\max} = \max_{0 \le t \le n} D_t \tag{2}
$$

## Notes and limits

The period includes a market decline.

Prices for at least two trading sessions.

A short or calm period can understate risk. Future drawdowns may be larger. Check the dates covered by the calculation. Review the portfolio’s historical decline scenarios in the risk analysis.

This is a standard measure. No specific paper is cited.

## In AlphaLattice

- [analyze compare](../commands/analyze-compare.md) — `deepest_fall_since`
- [analyze look](../commands/analyze-look.md) — `deepest_fall`, `deepest_fall_since`
- [strategy judge](../commands/strategy-judge.md) — `strategy`, `held_list`

### Returns

The largest decline from a peak to a later low during the period.

## In Python

A dollar invested at the start takes successive values of 1.00, 1.20, 0.90, 1.10 and 1.30.

```python
import numpy as np

worth = np.array([1.00, 1.20, 0.90, 1.10, 1.30])
fall = worth / np.maximum.accumulate(worth) - 1
print(f"{fall.min():.1%}")
```

```text
-25.0%
```

```python
maximum_drawdown(log_returns: FloatArray) -> float
```

The decline from 1.20 to 0.90 gives a maximum drawdown of -25.0%. The final value still reaches a new high.
