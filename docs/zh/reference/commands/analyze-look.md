# analyze look

查看个股的近期收益和价格。若有相应的跟踪基金，输入指数名称会返回该基金的收益，并指明是哪只基金。分红和费用会使基金收益与指数不同。若询问指数本身的点位，可在名称前加 index:。

## 在 AlphaLattice 中使用

```console
alphalattice analyze look <names>
```

## 参数

| 名称 | 类型 | 要求 |
| --- | --- | --- |
| `amount` | number | 选填 |
| `names` | array | 必填 |
| `since` | string | 选填 |
| `until` | string | 选填 |

## 说明与限制

若需按相同日期比较多只股票，请用 analyze compare。

用 analyze relate 查看与该股同向或反向变动的标的。

## 结果的计算方法

[年化波动率](../methods/annualized-volatility.md) · [总收益率](../methods/total-return.md) · [最大回撤](../methods/maximum-drawdown.md) · [近月波动率的历史分位](../methods/usual-volatility.md) · [单日收益的历史分位](../methods/place-among-its-days.md) · [单日大跌与最差月份](../methods/worst-days-and-months.md) · [日均成交额](../methods/average-traded-value.md)

## 示例

```console
alphalattice analyze look EXA
```

```json
{
  "status": "ANALYZE_LOOK",
  "subjects.0.name": "EXA",
  "subjects.0.figures.return": {
    "count": 252,
    "from": "2025-07-30",
    "through": "2026-07-31",
    "unit": "fraction",
    "value": 0.035874
  }
}
```
