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
alphalattice record list --state stopped
```

```json
{
  "status": "RECORD",
  "total": 0,
  "stopped_summary.queued_tasks": 0,
  "stopped_summary.pending_decisions": 1,
  "stopped_summary.tries_without_verdict": 0,
  "stopped_summary.reasons_unrecorded": 0,
  "stopped_summary.read_with.queued_tasks": "task list",
  "stopped_summary.read_with.pending_decisions": "decision list"
}
```
