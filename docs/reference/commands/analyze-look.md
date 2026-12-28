# analyze look

Inspect a share’s returns and recent price movement.

## In AlphaLattice

```console
alphalattice analyze look <names>
```

## Parameters

| Name | Type | Admission |
| --- | --- | --- |
| `amount` | number | Optional |
| `names` | array | Required |
| `since` | string | Optional |

## Notes and limits

Use analyze compare to compare several shares on common dates.

Use analyze relate to check what moves with it.

## Methods behind the figures

[Annualized volatility](../methods/annualized-volatility.md) · [Total return](../methods/total-return.md) · [Maximum drawdown](../methods/maximum-drawdown.md) · [Recent volatility relative to its history](../methods/usual-volatility.md) · [Historical percentile of a daily return](../methods/place-among-its-days.md) · [Worst days and months](../methods/worst-days-and-months.md) · [Average daily traded value](../methods/average-traded-value.md)

## Examples

```console
alphalattice analyze look EXA
```

```json
{
  "status": "ANALYZE_LOOK",
  "subjects.0.name": "EXA",
  "subjects.0.figures.return": {
    "count": 252,
    "from": "2025-07-30",
    "through": "2026-07-31",
    "unit": "fraction",
    "value": 0.035874
  }
}
```
