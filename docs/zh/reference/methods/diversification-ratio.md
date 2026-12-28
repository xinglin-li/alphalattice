# 等效独立持仓数

组合的分散程度相当于多少只独立持仓？

持有一百只股票，如果它们同涨同跌，风险并没有分散到一百份。这个数字表示：当前组合的分散程度，相当于多少只风险相同且互不相关的股票。

假设两只股票各占一半资金，波动率均为 20%，相关系数为 0.5。此时组合波动率为 17.3%。

记各只股票的权重和波动率为 $w_i$ 和 $\sigma_i$，组合波动率为 $\sigma_p$。等效持仓数为：

$$
N_{\mathrm{eff}} = \left( \frac{\sum_i |w_i|\, \sigma_i}{\sigma_p} \right)^2 \qquad N_{\mathrm{eff}} = \left( \frac{20\%}{17.3\%} \right)^2 = 1.33
$$

两只股票的分散效果只相当于 1.33 只互不相关的股票。如果两者完全同步，这个数字为 1。

## 结果怎样判读

数值远低于持仓数量，说明大部分股票受相同因素影响。继续买入相似的股票，几乎不会提高这个数值。市场暴跌时相关性上升，分散效果恰好在最需要时减弱。

## 中文示例中的结果

示例工作区中，当前组合持有 114 家公司，分散效果相当于 5.2 只互不相关的股票。

## 计算方法

把各只股票的波动率按权重相加，再与整个组合的波动率比较。

**等效持仓数**

$w_i$ 为第 $i$ 只股票的权重，$\sigma_i$ 为其波动率。$\Sigma$ 为持仓收益率的协方差矩阵，$\sigma_p$ 为组合波动率。$N_{\mathrm{eff}}$ 表示分散程度相当于多少只风险相同且互不相关的股票。括号内的比率由 Choueifaty 和 Coignard (2008) 提出。出处：[Choueifaty, Coignard (2008)](https://doi.org/10.3905/jpm.2008.35.1.40)。

$$
\sigma_p^2 = w^{\top} \Sigma\, w, \qquad N_{\mathrm{eff}} = \left( \frac{\sum_i |w_i|\, \sigma_i}{\sigma_p} \right)^2
$$

### 用到的方法

- [行业因子风险模型](sector-factor-risk.md)：预计组合波动率有多高？哪些持仓贡献的风险最大？

## 说明与限制

风险模型能准确估计持仓间的相关性。

所需数据与所用风险模型相同。

市场急跌时，持仓间的相关性可能上升。查看历史压力情景下持仓之间的联动是否增强。结合历史下跌情景判断风险。

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `as_many_as`

### 返回值

达到相同风险分散程度所需的独立持仓数。

## 用 Python 计算

两只股票各占 50%，年化波动率均为 20%，相关系数为 0.5。

```python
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

## 出处

- [Choueifaty, Coignard (2008). Toward Maximum Diversification. The Journal of Portfolio Management.](https://doi.org/10.3905/jpm.2008.35.1.40)
