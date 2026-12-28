# strategy check

Check that a strategy file can load and run on a small guarded sample. On success, tried_before gives earlier tries on the same list in this workspace, including goal and loose tries. Failures and worse outcomes come first, then newer entries within each group. Each row gives the label, change, outcome and original chance. omitted counts tries left out by the five-row or 1,200-character limit.

## Notes and limits

Use strategy judge to submit a checked file for evaluation.

Run strategy judge on the checked file.

## Examples

```console
alphalattice strategy check example
```

```json
{
  "status": "PASSED",
  "strategy": "example",
  "sample.days": 12
}
```
