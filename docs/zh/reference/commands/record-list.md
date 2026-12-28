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
alphalattice record list
```

```json
{
  "status": "RECORD",
  "total": 1,
  "entries.0.title": "Compare two sample shares"
}
```
