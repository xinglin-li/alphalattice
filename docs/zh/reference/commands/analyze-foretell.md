# analyze foretell

基于工作区证据，评估指定标的的未来收益。

## 在 AlphaLattice 中使用

```console
alphalattice analyze foretell <names>
```

## 参数

| 名称 | 类型 | 要求 |
| --- | --- | --- |
| `ahead` | string | 选填 |
| `names` | array | 必填 |

## 说明与限制

若需查看已发生的收益，请用 analyze look。

先检查返回结果中的样本覆盖情况，再作判断。

## 结果的计算方法

[基于历史收益的单日区间](../methods/own-past-range.md) · [多日收益率区间](../methods/range-over-a-longer-span.md) · [指数加权波动率（EWMA）](../methods/ewma-volatility.md) · [预测区间的历史覆盖率](../methods/coverage-of-past-ranges.md) · [日均成交额预测区间](../methods/traded-value-range.md)

## 示例

```console
alphalattice analyze foretell EXA --ahead week
```

```json
{
  "subjects.0.name": "EXA",
  "subjects.0.settles": "2026-08-07",
  "subjects.0.figures.low_price.value": 113.11,
  "subjects.0.figures.high_price.value": 120.71
}
```
