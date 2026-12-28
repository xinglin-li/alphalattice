# Eight momentum trials

Among large US companies, did the stocks with the biggest gains over the previous year beat an equal allocation to the full list? The study kept the original strategy and varied one condition at a time.

Website study 831f325e · 2,010 sessions · Dec 22, 2017 to Dec 22, 2025
{: .note }

## Compare the eight versions {#result-table}

Each bar shows one version’s t statistic. Select **At each test** to see the cutoff at the time of each try. Select **All eight** to compare every version against the same final cutoff.

<figure class="interactive" data-chart="trials" markdown="1">
<figcaption>None of the eight versions cleared the cutoff</figcaption>

| Version | t | Cutoff at the time | Cutoff after eight tries |
| --- | ---: | ---: | ---: |
| Original strategy | 1.08 | 1.66 | 2.54 |
| 20 stocks | 1.21 | 1.98 | 2.54 |
| 50 stocks | 0.87 | 2.15 | 2.54 |
| Rebalance all at once | 1.17 | 2.27 | 2.54 |
| Rotate 21 tranches | 0.95 | 2.36 | 2.54 |
| 10% cap per stock | 1.08 | 2.43 | 2.54 |
| No volatility target | 1.66 | 2.49 | 2.54 |
| Six-month momentum | 1.06 | 2.54 | 2.54 |

</figure>

| Condition | Strategy setting | t | Cutoff at the time |
| --- | --- | --- | --- |
| Original version | Rank stocks by their gains over the previous year | 1.08 | 1.66 |
| Number of holdings | 20 stocks | 1.21 | 1.98 |
| Number of holdings | 50 stocks | 0.87 | 2.15 |
| Rebalancing | Rebalance the entire portfolio at once | 1.17 | 2.27 |
| Rebalancing | Rotate 21 tranches | 0.95 | 2.36 |
| Weight limit per stock | Raise from 6% to 10% | 1.08 | 2.43 |
| Volatility targeting | Remove the target | 1.66 | 2.49 |
| Lookback period | Shorten from one year to six months | 1.06 | 2.54 |

## Reproduce the final cutoff {#case-code}

Use 2,010 sessions and eight tries in the [cutoff formula](https://alphalattice.dev/docs/reference/methods/strategy-lead.md#notes). Then compare the highest t statistic, 1.66, with the final cutoff.

```python docs-example
from scipy.special import stdtrit

cutoff = stdtrit(2010 / 21 - 1, 0.95 ** (1 / 8))
assert 1.66 <= cutoff
print(round(cutoff, 5), bool(1.66 > cutoff))
```

```text
2.53795 False
```

## What the study shows {#case-limit}

The highest t statistic fell below the final cutoff. None of the eight versions passed.

The backtest used today’s list, omitting companies that had left it. Even if a version cleared the cutoff, you would still need to check the list’s historical membership and trading costs.

The versions appear in the order used in the Chinese edition of [the original replay](https://alphalattice.dev/).
