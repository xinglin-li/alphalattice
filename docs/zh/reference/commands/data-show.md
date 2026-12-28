# data show

查看工作区提供的市场数据视图与字段。

## 在 AlphaLattice 中使用

```console
alphalattice data show
```

## 说明与限制

若已确定视图并需要查询记录，请用 data ask。

选定返回结果中的视图后，用 data ask 查询。

## 示例

```console
alphalattice data show
```

```json
{
  "market.price.columns.symbol": "The symbol the share trades under today, for all its days.",
  "market.price.columns.day": "The trading day.",
  "market.price.columns.close": "The last price of the day, in today's shares: splits are taken out, dividends are not."
}
```
