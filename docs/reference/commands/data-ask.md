# data ask

Ask prices, factor values, companies, lists and filings in one read-only SQL query, with a bounded result.

## In AlphaLattice

```console
alphalattice data ask <experience_statement>
```

## Parameters

| Name | Type | Admission |
| --- | --- | --- |
| `experience_statement` | string | Required |

## Notes and limits

Use data take when you need the whole result in a file.

Use data take to export the same query.

## Examples

```console
alphalattice data ask 'SELECT symbol, count(*) AS sessions FROM price GROUP BY symbol ORDER BY symbol'
```

```json
{
  "columns": [
    "symbol",
    "sessions"
  ],
  "rows": [
    [
      "EXA",
      783
    ],
    [
      "EXB",
      783
    ],
    [
      "SPY",
      783
    ]
  ]
}
```
