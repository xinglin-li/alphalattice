# analyze compare

Compare returns and risk for several subjects on a shared period.

## In AlphaLattice

```console
alphalattice analyze compare <names>
```

## Parameters

| Name | Type | Admission |
| --- | --- | --- |
| `names` | array | Required |
| `since` | string | Optional |
| `until` | string | Optional |

## Notes and limits

Use analyze look to examine one share’s recent movement.

Use analyze relate to check co-movement.

## Methods behind the figures

[Annualized volatility](../methods/annualized-volatility.md) · [Total return](../methods/total-return.md) · [Maximum drawdown](../methods/maximum-drawdown.md) · [Test for a difference in returns](../methods/lead-between-two.md)

## Examples

```console
alphalattice analyze compare EXA EXB
```

```json
{
  "subjects.0.name": "EXA",
  "subjects.0.figures.return.value": 0.035874,
  "subjects.1.name": "EXB",
  "subjects.1.figures.return.value": 0.050466,
  "subjects.1.verdict": "not told apart"
}
```
