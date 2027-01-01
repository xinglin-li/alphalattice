# record list

在打开具体记录前，先检索已保存的研究条目。

## 在 AlphaLattice 中使用

```console
alphalattice record list
```

## 参数

| 名称 | 类型 | 要求 |
| --- | --- | --- |
| `cursor` | string | 选填 |
| `limit` | integer | 选填 |
| `kind` | string | 选填 |
| `state` | string | 选填 |
| `words` | string | 选填 |

## 说明与限制

若已掌握记录 ID，请用 record show。

将列表中的 ID 交给 record show。

## 示例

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
