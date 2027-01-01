# analyze relate

查看标的日收益的联动关系。

## 在 AlphaLattice 中使用

```console
alphalattice analyze relate <names>
```

## 参数

| 名称 | 类型 | 要求 |
| --- | --- | --- |
| `names` | array | 必填 |
| `since` | string | 选填 |
| `until` | string | 选填 |

## 说明与限制

若需并列查看收益与风险，请用 analyze compare。

如需用逐日记录做进一步检验，请用 analyze table。

## 结果的计算方法

[日收益率相关系数](../methods/daily-correlation.md) · [采用 Newey–West 稳健标准误的收益率回归](../methods/slopes-over-time.md) · [大盘表现最差时的日均收益率](../methods/when-the-market-falls.md)

## 示例

```console
alphalattice analyze relate EXA EXB
```

```json
{
  "subjects.0.name": "EXA",
  "subjects.2.name": "EXB",
  "subjects.2.figures.correlation": {
    "count": 252,
    "from": "2025-07-30",
    "through": "2026-07-31",
    "unit": "ratio",
    "value": -0.0257
  }
}
```
