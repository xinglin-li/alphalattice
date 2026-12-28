# analyze table

对带日期的记录依次执行分析步骤。

## 在 AlphaLattice 中使用

```console
alphalattice analyze table <rows_from>
```

## 参数

| 名称 | 类型 | 要求 |
| --- | --- | --- |
| `keep-always` | boolean | 选填 |
| `rows_from` | string | 必填 |
| `save-as` | string | 选填 |
| `steps` | array | 选填 |

## 说明与限制

若只读查询即可回答问题，请用 data ask。

若后续分析需要复用结果，请用 --save-as 保存表格。

## 结果的计算方法

[秩相关系数（Rank IC）](../methods/rank-correlation.md) · [按得分分组检验收益差](../methods/sorted-groups.md) · [剔除已知因子后的增量](../methods/beyond-known-factors.md) · [逐日截面回归（Fama–MacBeth）](../methods/fama-macbeth-regression.md) · [条件收益差检验](../methods/condition-against-its-like.md) · [市场状态差异检验](../methods/regime-difference.md) · [领先与滞后检验](../methods/lead-and-lag.md) · [截面中性化](../methods/cross-section-residual.md)

## 示例

```console
alphalattice analyze table 'SELECT symbol, day, close FROM price ORDER BY symbol, day LIMIT 10' --steps '[{"do":"describe","columns":["close"]}]'
```

```json
{
  "table.rows": 10,
  "found.0.do": "describe",
  "found.0.columns.close.mean": 101.376
}
```
