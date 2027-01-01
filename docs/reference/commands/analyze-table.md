# analyze table

Run a sequence of analysis steps on dated rows.

## In AlphaLattice

```console
alphalattice analyze table <rows_from>
```

## Parameters

| Name | Type | Admission |
| --- | --- | --- |
| `keep-always` | boolean | Optional |
| `rows_from` | string | Required |
| `save-as` | string | Optional |
| `steps` | array | Optional |

## Notes and limits

Use data ask if a read-only query answers the question.

Use --save-as to keep the table for a later analysis.

## Methods behind the figures

[Rank information coefficient (rank IC)](../methods/rank-correlation.md) · [Threshold for multiple tests (Šidák)](../methods/bar-for-tries.md) · [Return spreads by score group](../methods/sorted-groups.md) · [What a signal adds beyond known factors](../methods/beyond-known-factors.md) · [Daily cross-sectional regression (Fama–MacBeth)](../methods/fama-macbeth-regression.md) · [Test for a difference in conditional returns](../methods/condition-against-its-like.md) · [Test for differences across market regimes](../methods/regime-difference.md) · [Lead–lag test](../methods/lead-and-lag.md) · [Cross-sectional residuals](../methods/cross-section-residual.md)

## Examples

```console
alphalattice analyze table "SELECT symbol, day, sector, close, volume FROM price" --steps "@steps.json"
```

`steps.json`:

```json
[
  {
    "do": "sort",
    "by": "ts_sum(close*volume, 21) / ts_sum(close*volume, 252)",
    "outcome": "after_21"
  }
]
```

```json
{
  "table.names": 3,
  "found.0.outcome": "after_21",
  "found.0.spread.value": -0.00249869
}
```
