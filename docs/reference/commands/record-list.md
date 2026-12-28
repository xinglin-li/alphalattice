# record list

Find saved research entries before opening a specific record.

## In AlphaLattice

```console
alphalattice record list
```

## Parameters

| Name | Type | Admission |
| --- | --- | --- |
| `cursor` | string | Optional |
| `limit` | integer | Optional |
| `kind` | string | Optional |
| `state` | string | Optional |
| `words` | string | Optional |

## Notes and limits

Use record show when you already have a record ID.

Pass a listed ID to record show.

## Examples

```console
alphalattice record list
```

```json
{
  "status": "RECORD",
  "total": 1,
  "entries.0.title": "Compare two sample shares"
}
```
