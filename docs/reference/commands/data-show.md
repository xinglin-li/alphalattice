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
  "market.price.columns.symbol": "The symbol the share trades under today, for all its days.",
  "market.price.columns.day": "The trading day.",
  "market.price.columns.close": "The last price of the day, in today's shares: splits are taken out, dividends are not."
}
```
