# data show

See which market views and columns the workspace offers.

## In AlphaLattice

```console
alphalattice data show
```

## Notes and limits

Use data ask when you already know the view and want rows.

Use data ask with a view named in the answer.

## Examples

```console
alphalattice data show
```

```json
{
  "market.price.columns.symbol": "The symbol the share trades under today, or last did, for all its days. Where another company has it now, the earlier one is named by it and its number, as SGEN.US8125781026.",
  "market.price.columns.day": "The trading day.",
  "market.price.columns.close": "The last price of the market day, in the given quote unit. Share prices are split-adjusted before dividends."
}
```
