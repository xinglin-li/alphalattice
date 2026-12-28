# 等效独立持仓数

组合的分散程度相当于多少只独立持仓？

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `as_many_as`

## 计算方法

将每只股票的波动率乘以其持仓权重的绝对值。求和后除以组合波动率，再将比值平方。

```python
_by_the_model(book: 'BookDay', held: 'NDArray[np.intp]', whole: 'risk_desk.BookRisk') -> 'dict[str, object]'
```

## 返回值

达到相同风险分散程度所需的独立持仓数。

## 说明与限制

风险模型能准确估计持仓间的相关性。

所需数据与所用风险模型相同。

**等效独立持仓数**

$$
N = \left( \frac{\sum_i |w_i| \sigma_i}{\sigma_p} \right)^2
$$

wᵢ 为第 i 只股票的持仓权重，σᵢ 为该股波动率，σₚ 为组合波动率。

**持仓收益率的协方差矩阵**

$$
\Sigma = G \left( B F B^{\top} + E \right) G
$$

G 为个股当前波动率，B 表示行业归属，F 为行业因子协方差矩阵，E 为个股特有方差。

市场急跌时，持仓间的相关性可能上升。

查看历史压力情景下持仓之间的联动是否增强。

结合历史下跌情景判断风险。

[Choueifaty, Coignard (2008). Toward Maximum Diversification. The Journal of Portfolio Management. https://doi.org/10.3905/jpm.2008.35.1.40: Toward Maximum Diversification](https://doi.org/10.3905/jpm.2008.35.1.40)

## 另见

[行业因子风险模型](sector-factor-risk.md)

## 示例

两只股票各占 50%，年化波动率均为 20%，相关系数为 0.5。

```python docs-example
import numpy as np

weights, swings = np.array([0.5, 0.5]), np.array([0.20, 0.20])
alike = np.array([[1.0, 0.5], [0.5, 1.0]])
book = np.sqrt((weights * swings) @ alike @ (weights * swings))
print(f"{book:.1%}")
print(f"{(weights @ swings / book) ** 2:.2f}")
```

```text
17.3%
1.33
```

组合波动率为 17.3%，分散程度相当于 1.33 只独立持仓。
