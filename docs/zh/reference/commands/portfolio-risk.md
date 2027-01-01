# portfolio risk

使用组合更新的任务 ID 查看对应日期的组合风险。

## 在 AlphaLattice 中使用

```console
alphalattice portfolio risk <task_id>
```

## 参数

| 名称 | 类型 | 要求 |
| --- | --- | --- |
| `beside` | string | 选填 |
| `task_id` | string | 必填 |
| `update-publication` | string | 选填 |

## 说明与限制

若需比较成分标的的收益联动，请用 analyze relate。

查看任务记录，了解结果依据的输入和决策。

## 结果的计算方法

[行业因子风险模型](../methods/sector-factor-risk.md) · [单日风险价值（95% VaR）](../methods/value-at-risk.md) · [单日预期尾部损失（95% ES）](../methods/expected-shortfall.md) · [等效独立持仓数](../methods/diversification-ratio.md) · [有效风险方向数（主成分分析）](../methods/principal-directions.md) · [组合贝塔系数](../methods/market-beta.md) · [年化波动率](../methods/annualized-volatility.md) · [持仓相关性分组（平均连接法）](../methods/correlation-groups.md) · [日收益率相关系数](../methods/daily-correlation.md) · [历史下跌情景](../methods/past-falls.md) · [组合因子偏离](../methods/factor-tilts.md) · [风险模型事后检验](../methods/risk-model-check.md)

## 示例

```console
alphalattice portfolio risk a1fa0001-000
```

```json
{
  "status": "BOOK_RISK",
  "companies": 2,
  "covered_weight": 1.0,
  "risk_as_of": "2026-07-31"
}
```
