# analyze foretell

Measure what the workspace can support about a named subject’s forward returns.

## In AlphaLattice

```console
alphalattice analyze foretell <names>
```

## Parameters

| Name | Type | Admission |
| --- | --- | --- |
| `ahead` | string | Optional |
| `names` | array | Required |

## Notes and limits

Use analyze look to review observed performance.

Read the reported coverage before drawing a conclusion.

## Methods behind the figures

[One-day return range from historical returns](../methods/own-past-range.md) · [Return ranges over longer horizons](../methods/range-over-a-longer-span.md) · [Exponentially weighted volatility (EWMA)](../methods/ewma-volatility.md) · [Historical coverage of forecast ranges](../methods/coverage-of-past-ranges.md) · [Forecast range for daily traded value](../methods/traded-value-range.md)

## Examples

```console
alphalattice analyze foretell EXA --ahead week
```

```json
{
  "subjects.0.name": "EXA",
  "subjects.0.settles": "2026-08-07",
  "subjects.0.figures.low_price.value": 113.11,
  "subjects.0.figures.high_price.value": 120.71
}
```
