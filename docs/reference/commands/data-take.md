# data take

Write a market-data query result to CSV or Parquet.

## In AlphaLattice

```console
alphalattice data take <experience_statement>
```

## Parameters

| Name | Type | Admission |
| --- | --- | --- |
| `experience_statement` | string | Optional |
| `first-day` | string | Optional |
| `last-day` | string | Optional |
| `fields` | string | Optional |
| `as` | string | Optional |
| `list` | string | Optional |
| `names` | string | Optional |

**`--fields`, `--first-day`, `--last-day`**

Use these only with company names or a list.

**`<statement>`, `--names`, `--list`**

Supply exactly one input: a SELECT, company names, or a list.

## Notes and limits

Use data ask to inspect a small result before exporting.

Open the file reported by the command.

## Examples

```console
alphalattice data take "SELECT symbol, day, close FROM price WHERE symbol = 'EXA' ORDER BY day LIMIT 3"
```

```json
{
  "rows": 3,
  "first_day": "2023-06-16",
  "last_day": "2023-06-21"
}
```
