# strategy check

Check that a strategy file can load and run on a small guarded sample, or give the full path of a CSV with a day and a daily return, or what the account was worth, from a backtest of your own: its lead over SPY and its gain above cash are each told with their error, and for how many versions, all fixed before any was tested, they are past what luck gives the best. That is no verdict. What an account was worth is not judged where money was paid in or taken out: give its return by day. A CSV with a column for each version you tried is told by the one kept, or by the best of them, beside what luck alone brings the best of so many. On success of a file, tried_before gives earlier tries on the same list in this workspace, including goal and loose tries. Failures and worse outcomes come first, then newer entries within each group. Each row gives the label, change, outcome and original chance. omitted counts tries left out by the five-row or 1,200-character limit.

## Notes and limits

Use strategy judge to submit a checked file for evaluation.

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
