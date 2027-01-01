# analyze relate

Check how daily returns have moved together.

## In AlphaLattice

```console
alphalattice analyze relate <names>
```

## Parameters

| Name | Type | Admission |
| --- | --- | --- |
| `names` | array | Required |
| `since` | string | Optional |
| `until` | string | Optional |

## Notes and limits

Use analyze compare for returns and risk side by side.

Use analyze table to construct a further test from dated rows.

## Methods behind the figures

[Correlation of daily returns](../methods/daily-correlation.md) · [Return regression with Newey–West standard errors](../methods/slopes-over-time.md) · [Average return on the market’s worst days](../methods/when-the-market-falls.md)

## Examples

```console
alphalattice analyze relate EXA EXB
```

```json
{
  "subjects.0.name": "EXA",
  "subjects.2.name": "EXB",
  "subjects.2.figures.correlation": {
    "count": 252,
    "from": "2025-07-30",
    "through": "2026-07-31",
    "unit": "ratio",
    "value": -0.0257
  }
}
```
