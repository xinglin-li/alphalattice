# record show

按 ID 查看一条已保存的记录。

## 在 AlphaLattice 中使用

```console
alphalattice record show <record_id>
```

## 参数

| 名称 | 类型 | 要求 |
| --- | --- | --- |
| `export` | boolean | 选填 |
| `record_id` | string | 必填 |

## 说明与限制

若需查找该记录的 ID，请用 record list。

按返回结果提供的链接查看相关记录。

## 示例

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
