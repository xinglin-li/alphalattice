# Eight momentum trials

Do the previous year’s winners among large US companies outperform equal weights? The study varied one condition at a time.

Website study 831f325e · 2,010 sessions · Dec 22, 2017 to Dec 22, 2025
{: .note }

## Compare eight variants {#result-table}

<figure class="interactive" data-chart="trials" markdown="1">
<figcaption>None of the eight versions cleared the cutoff</figcaption>

| Version | t | Cutoff then | Cutoff after eight |
| --- | ---: | ---: | ---: |
| The first version | 1.08 | 1.66 | 2.54 |
| 20 names | 1.21 | 1.98 | 2.54 |
| 50 names | 0.87 | 2.15 | 2.54 |
| Traded every day | 1.17 | 2.27 | 2.54 |
| Traded over a month | 0.95 | 2.36 | 2.54 |
| A 10% cap on a name | 1.08 | 2.43 | 2.54 |
| Always invested | 1.66 | 2.49 | 2.54 |
| Six-month momentum | 1.06 | 2.54 | 2.54 |

</figure>

| Version | Change | t | Original cutoff |
| --- | --- | --- | --- |
|  | Rank by the previous year’s change | 1.08 | 1.66 |
|  | Hold 20 stocks | 1.21 | 1.98 |
|  | Hold 50 stocks | 0.87 | 2.15 |
|  | Rebalance the entire book | 1.17 | 2.27 |
|  | Rotate 21 tranches | 0.95 | 2.36 |
|  | Raise the position cap from 6% to 10% | 1.08 | 2.43 |
|  | Remove volatility targeting | 1.66 | 2.49 |
|  | Shorten lookback to six months | 1.06 | 2.54 |

## Reproduce the final cutoff {#case-code}

Insert 2,010 sessions and eight trials into the [threshold formula](https://alphalattice.dev/docs/reference/methods/strategy-lead.md#notes). The largest t value is 1.66, below the final cutoff.

```python docs-example
from scipy.special import stdtrit

cutoff = stdtrit(2010 / 21 - 1, .95 ** (1 / 8))
assert 1.66 <= cutoff
print(round(cutoff, 5), bool(1.66 > cutoff))
```

```text
2.53795 False
```

## What the study shows {#case-limit}

None of the eight variants passed. This study looks back using current constituents and omits earlier exits. Even a result above the cutoff would require a membership and cost review.

Open [the original replay](https://alphalattice.dev/). The order follows the Chinese replay.
