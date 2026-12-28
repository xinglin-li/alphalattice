# record show

Open one saved record by its ID.

## In AlphaLattice

```console
alphalattice record show <record_id>
```

## Parameters

| Name | Type | Admission |
| --- | --- | --- |
| `export` | boolean | Optional |
| `record_id` | string | Required |

## Notes and limits

Use record list when you need to find its ID.

Follow the related records the answer names.

## Examples

```console
alphalattice record show 00000102
```

```json
{
  "status": "RECORD_ENTRY",
  "title": "Compare two sample shares",
  "state": "running"
}
```
