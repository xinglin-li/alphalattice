# data take

将市场数据查询结果写入 CSV 或 Parquet。

## 在 AlphaLattice 中使用

```console
alphalattice data take <experience_statement>
```

## 参数

| 名称 | 类型 | 要求 |
| --- | --- | --- |
| `experience_statement` | string | 选填 |
| `first-day` | string | 选填 |
| `last-day` | string | 选填 |
| `fields` | string | 选填 |
| `as` | string | 选填 |
| `list` | string | 选填 |
| `names` | string | 选填 |

**`--fields`, `--first-day`, `--last-day`**

这些选项仅适用于按公司或名单导出。

**`<statement>`, `--names`, `--list`**

请从 SELECT 语句、公司名称或名单中任选一种输入。

## 说明与限制

导出前可用 data ask 检查少量结果。

打开命令返回的文件。

## 示例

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
