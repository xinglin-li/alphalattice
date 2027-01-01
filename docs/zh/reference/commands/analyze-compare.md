# analyze compare

在同一时间区间比较多个标的的收益与风险。

## 在 AlphaLattice 中使用

```console
alphalattice analyze compare <names>
```

## 参数

| 名称 | 类型 | 要求 |
| --- | --- | --- |
| `names` | array | 必填 |
| `since` | string | 选填 |
| `until` | string | 选填 |

## 说明与限制

若需细看一只股票的近期走势，请用 analyze look。

用 analyze relate 查看各标的之间的联动。

## 结果的计算方法

[年化波动率](../methods/annualized-volatility.md) · [总收益率](../methods/total-return.md) · [最大回撤](../methods/maximum-drawdown.md) · [收益率差异检验](../methods/lead-between-two.md)

## 示例

```console
alphalattice analyze compare EXA EXB
```

```json
{
  "subjects.0.name": "EXA",
  "subjects.0.figures.return.value": 0.035874,
  "subjects.1.name": "EXB",
  "subjects.1.figures.return.value": 0.050466,
  "subjects.1.verdict": "not told apart"
}
```
