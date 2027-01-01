# strategy judge

Enter a checked strategy for judgement or read its existing judgement. The first strategy reply gives tried_before with the same list scope, order and omitted count as strategy check. An unresolved predecessor can include up to three nearby tries and a command to retry using the first ID.

## In AlphaLattice

```console
alphalattice strategy judge <strategy_file>
```

## Parameters

| Name | Type | Admission |
| --- | --- | --- |
| `another-comparison` | boolean | Optional |
| `changed-from` | string | Optional |
| `file-kind` | string | Optional |
| `sentence` | string | Optional |
| `search-overrun-reason` | string | Optional |
| `chance` | number | Optional |
| `change` | string | Optional |
| `claim` | object | Optional |
| `considered` | array | Optional |
| `strategy_file` | array / string | Required |
| `idea` | string | Optional |
| `label` | string | Optional |
| `vary` | array | Optional |
| `tried-in-scripts` | integer | Optional |

**`--idea`, `--label`, `--chance`**

Supply all three to enter a new judgement. Omit all three to read or resume the latest judgement of the same file contents.

## Answer fields

| Name | Meaning |
| --- | --- |
| `word` | Verdict with the trials recorded at the test (text). |
| `word_today` | Verdict with the trials recorded today (text). |
| `lead.yearly` | Lead over the control (return fraction per year). |
| `lead.error` | Block standard error (return fraction per year). |
| `lead.needed_today` | Lead needed with the current trial count (return fraction per year). |

## Notes and limits

Use strategy check to validate the file before entering it.

Follow the Task if the answer starts one.

## Methods behind the figures

[Annualized volatility](../methods/annualized-volatility.md) · [Total return](../methods/total-return.md) · [Maximum drawdown](../methods/maximum-drawdown.md) · [Rank information coefficient (rank IC)](../methods/rank-correlation.md) · [Lead over holding the same list](../methods/strategy-lead.md) · [Incremental lead (spanning test)](../methods/added-to-earlier-files.md) · [Sharpe ratio](../methods/sharpe-ratio.md) · [Test of a model on days it never saw](../methods/model-test-on-later-days.md) · [Block standard error of the mean](../methods/block-error.md) · [Threshold for multiple tests (Šidák)](../methods/bar-for-tries.md) · [Ridge and elastic net regression](../methods/ridge-and-elastic-net.md) · [Huber regression](../methods/huber-regression.md) · [Histogram gradient boosting](../methods/histogram-gradient-boosting.md) · [Equal-weight composite of the strongest factors](../methods/signed-rank-composite.md) · [Brier score for a probability forecast](../methods/chance-score.md)

## Examples

```console
alphalattice strategy judge example --idea "Hold the sample list" --label "Example strategy" --chance 0.5
```

```json
{
  "status": "ADMITTED",
  "next_requests.status.operation": "STATUS"
}
```
