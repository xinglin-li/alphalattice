# strategy watch

Read the state of strategies the workspace tracks.

## In AlphaLattice

```console
alphalattice strategy watch
```

## Parameters

| Name | Type | Admission |
| --- | --- | --- |
| `package` | string | Optional |

## Notes and limits

Use strategy judge to evaluate an authored file before installation.

Open the record for the strategy you want to investigate.

## Examples

```console
alphalattice strategy watch
```

```json
{
  "status": "WATCHED",
  "strategies": []
}
```
