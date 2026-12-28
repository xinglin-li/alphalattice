# 单日预期尾部损失（95% ES）

在亏损最大的二十分之一交易日中，组合平均亏损多少？

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `expected_shortfall_one_day_in_twenty`, `historical_tail_loss`

## 计算方法

正态模型用单日波动率乘以 2.063。历史法按报告日的持仓权重回溯，最多取最近 252 个交易日，只用相邻交易日之间的收益率。取收益率最低的二十分之一，计算平均亏损。边界观测只计入所需的比例。

```python
_by_the_model(book: 'BookDay', held: 'NDArray[np.intp]', whole: 'risk_desk.BookRisk') -> 'dict[str, object]'
_historical_tail(daily: 'Array', complete: 'NDArray[np.bool_]', weights: 'Array', names: 'Sequence[str]') -> 'dict[str, object]'
```

## 返回值

最差二十分之一情形下的平均亏损，同时列出正态模型和历史估计结果。

## 说明与限制

正态模型假定日收益率服从均值为零的正态分布。历史估计的参考价值取决于近期行情与未来市场环境的相似程度。

正态法需要风险模型给出的组合单日波动率，历史法需要可用的日收益率。

**正态模型下的预期尾部损失**

$$
\mathrm{ES}=\sigma\,\phi(z)/a
$$

σ 为组合单日波动率，φ 为标准正态分布的密度函数。标准正态分位数 z 对应的右尾概率 a 为二十分之一。

**单日风险价值**

$$
\mathrm{VaR} = z\, \sigma_{\mathrm{day}}
$$

z = 1.6449，σ 为组合单日波动率。

样本期短、市场状态变化或多只持仓缺少历史价格时，估计可能不稳定。

核对尾部样本数、价格不全的持仓名单和两种估计的差异。

结合历史压力测试，比较不同市场状态下的估计结果。

历史估计沿用 skfolio cvar 对等权观测的定义。现金收益按零计。持仓缺少价格时，使用当日有价格持仓的加权平均收益率。

[Rockafellar, Uryasev (2000). Optimization of Conditional Value-at-Risk. The Journal of Risk. https://doi.org/10.21314/JOR.2000.038: Optimization of Conditional Value-at-Risk](https://doi.org/10.21314/JOR.2000.038)

[Acerbi, Tasche (2002). On the Coherence of Expected Shortfall. Journal of Banking & Finance. https://doi.org/10.1016/S0378-4266(02)00283-2: On the Coherence of Expected Shortfall](https://doi.org/10.1016/S0378-4266(02)00283-2)

[skfolio (2026). skfolio.measures.cvar. https://skfolio.org/generated/skfolio.measures.cvar.html: skfolio.measures.cvar](https://skfolio.org/generated/skfolio.measures.cvar.html)

## 另见

[单日风险价值（95% VaR）](value-at-risk.md) · [scipy.stats.norm](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.norm.html)

## 示例

某组合单日波动率为 1%，二十个交易日的亏损从 0.05% 到 1.00% 不等。

```python docs-example
from scipy.stats import norm

print(f"{0.01 * norm.pdf(norm.isf(0.05)) / 0.05:.2%}")
losses = [day / 2000 for day in range(1, 21)]
print(f"{losses[-2]:.2%}")
print(f"{losses[-1]:.2%}")
```

```text
2.06%
0.95%
1.00%
```

正态模型估计的预期尾部损失为 2.06%。历史亏损界限为 0.95%。只有最差的一个交易日计入尾部均值，历史预期尾部损失为 1.00%。
