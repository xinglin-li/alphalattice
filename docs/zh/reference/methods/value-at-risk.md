# 单日风险价值（95% VaR）

模型估计单日亏损超过多少的概率为二十分之一？

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `loss_one_day_in_twenty`

## 计算方法

将模型给出的组合单日波动率乘以 1.6449，即相应的标准正态分布单侧分位数。

```python
_by_the_model(book: 'BookDay', held: 'NDArray[np.intp]', whole: 'risk_desk.BookRisk') -> 'dict[str, object]'
```

## 返回值

模型估计的单日亏损界限，超过该值的概率为 5%。

## 说明与限制

模型假定日收益率服从正态分布。

所需数据与所用风险模型相同。

**单日风险价值**

$$
\mathrm{VaR} = z\, \sigma_{\mathrm{day}}
$$

z = 1.6449，σ 为组合单日波动率。

**持仓收益率的协方差矩阵**

$$
\Sigma = G \left( B F B^{\top} + E \right) G
$$

G 为个股当前波动率，B 表示行业归属，F 为行业因子协方差矩阵，E 为个股特有方差。

市场急跌时，实际亏损可能远超该值。

实际亏损超过该值的天数占比明显高于二十分之一。

同时查看本页的历史下跌情景。

[J.P. Morgan and Reuters (1996). RiskMetrics Technical Document, fourth edition. https://www.msci.com/research-and-insights/paper/1996-riskmetrics-technical-document: RiskMetrics Technical Document, fourth edition](https://www.msci.com/research-and-insights/paper/1996-riskmetrics-technical-document)

## 另见

[行业因子风险模型](sector-factor-risk.md)

## 示例

某组合的预计单日波动率为 1.3244%。

```python docs-example
from scipy.special import ndtri

volatility = 0.013244
quantile = ndtri(0.95)
print(f"{quantile:.4f}")
print(f"{quantile * volatility:.2%}")
```

```text
1.6449
2.18%
```

单日 95% 风险价值为组合价值的 2.18%，即单日波动率的 1.6449 倍。
