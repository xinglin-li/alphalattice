# portfolio risk

Read a book's risk using the Task ID from a dated Portfolio update.

## In AlphaLattice

```console
alphalattice portfolio risk <task_id>
```

## Parameters

| Name | Type | Admission |
| --- | --- | --- |
| `beside` | string | Optional |
| `task_id` | string | Required |
| `update-publication` | string | Optional |

## Notes and limits

Use analyze relate to compare the underlying names’ returns.

Read the Task’s record for the inputs and decisions behind the result.

## Methods behind the figures

[Sector factor risk model](../methods/sector-factor-risk.md) · [One-day value at risk (95%)](../methods/value-at-risk.md) · [One-day expected shortfall (95%)](../methods/expected-shortfall.md) · [Effective number of independent holdings](../methods/diversification-ratio.md) · [Effective risk directions (principal component analysis)](../methods/principal-directions.md) · [Portfolio beta relative to the index](../methods/market-beta.md) · [Annualized volatility](../methods/annualized-volatility.md) · [Clustering holdings by correlation (average linkage)](../methods/correlation-groups.md) · [Correlation of daily returns](../methods/daily-correlation.md) · [Historical market decline scenarios](../methods/past-falls.md) · [Portfolio factor tilts](../methods/factor-tilts.md) · [Risk model backtest](../methods/risk-model-check.md)

## Examples

```console
alphalattice portfolio risk a1fa0001-000
```

```json
{
  "status": "BOOK_RISK",
  "companies": 2,
  "covered_weight": 1.0,
  "risk_as_of": "2026-07-31"
}
```
