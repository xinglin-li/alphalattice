# data ask

通过只读 SQL 获取有限行数的查询结果。

## 在 AlphaLattice 中使用

```console
alphalattice data ask <experience_statement>
```

## 参数

| 名称 | 类型 | 要求 |
| --- | --- | --- |
| `experience_statement` | string | 必填 |

## 说明与限制

若需将完整结果写入文件，请用 data take。

用 data take 导出同一查询的结果。

## 示例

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
