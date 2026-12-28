# 组合贝塔系数

指数涨跌时，组合通常变动多少？

贝塔系数表示指数变动 1% 时，组合平均变动多少。等于 1 时与指数同幅变动，小于 1 时变动较小，大于 1 时变动较大。

假设某组合有一半资金是现金。四个交易日中，指数变动 1%、-2%、1.5% 和 -0.5%，组合变动 0.6%、-1.1%、0.8% 和 -0.2%：

<svg viewBox="0 0 360 168" aria-hidden="true"><path class="axis" d="M8 84H352M180.0 10V158"/><path class="mark" d="M8.0 147.1L352.0 18.4"/><circle cx="251.7" cy="54.6" r="4.5"/><circle cx="36.7" cy="138.0" r="4.5"/><circle cx="287.5" cy="44.8" r="4.5"/><circle cx="144.2" cy="93.8" r="4.5"/><path class="two" d="M180.0 82.8H251.7"/><path class="one" d="M251.7 82.8V56.0"/></svg>**<ul><li class="one">组合沿直线的变动：0.55%</li><li class="two">指数的变动：1%</li><li class="mark">由四个交易日拟合的直线，每个点是一天</li></ul>**
两者的收益率各减去均值后，记其乘积之和为 $\one{S_{pm}}$，指数自身的平方和为 $\two{S_{mm}}$。贝塔系数就是直线的斜率：

$$
\hat\beta = \frac{\one{S_{pm}}}{\two{S_{mm}}} \qquad \hat\beta = \frac{\one{4.1}}{\two{7.5}} = 0.55
$$

四个交易日太少，不能用来判断。AlphaLattice 使用最近一年的数据。

## 结果怎样判读

贝塔越高，大盘下跌时受到的影响越大。贝塔低不等于风险低，组合还可能因自身原因剧烈波动。如果一年内持仓的风格变化很大，这个数字的参考价值有限。

## 中文示例中的结果

示例工作区中，当前组合相对标普 500 的贝塔系数为 0.97。

## 计算方法

取最近 252 个交易日，以指数日收益率解释组合日收益率，拟合直线的斜率就是贝塔系数。

**样本协方差与方差**

$r_{p,t}$ 和 $r_{m,t}$ 为组合与指数第 $t$ 日的简单收益率，$\bar r_p$ 和 $\bar r_m$ 为各自的均值。$n$ 为最近 252 个交易日中组合有价格的天数。$s_{pm}$ 为样本协方差，$s_m$ 为指数收益率的样本标准差。

$$
s_{pm} = \frac{1}{n - 1} \sum_{t=1}^{n} (r_{p,t} - \bar r_p)(r_{m,t} - \bar r_m), \qquad s_m^2 = \frac{1}{n - 1} \sum_{t=1}^{n} (r_{m,t} - \bar r_m)^2 \tag{1}
$$

**贝塔系数**

$\hat\beta$ 是以指数收益率解释组合收益率的最小二乘斜率，即 Sharpe (1964) 资本资产定价模型中贝塔的估计值。这里直接使用收益率，没有扣除现金收益。出处：[Sharpe (1964)](https://doi.org/10.1111/j.1540-6261.1964.tb02865.x)。

$$
\hat\beta = \frac{s_{pm}}{s_m^2} \tag{2}
$$

## 说明与限制

以当前持仓回溯过去一年。

有价格的交易日须超过 21 个。

组合风格近期发生变化时，历史比较的参考价值有限。查看行业权重是否明显变化。同时查看风险模型中的行业贡献。

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `beside_index`（已有持仓价格时）

### 返回值

指数收益率变动 1% 时，组合收益率的平均变动幅度。

## 用 Python 计算

比较指数与现金占一半的组合在四个交易日的收益率。

```python
import numpy as np

index = np.array([1.0, -2.0, 1.5, -0.5])
book = np.array([0.6, -1.1, 0.8, -0.2])
both = np.cov(book, index)
print(f"{both[0, 1] / both[1, 1]:.2f}")
```

```text
0.55
```

```python
beside_index(prices: PriceHistory, ours: Array) -> dict[str, object]
beta(returns: FloatArray, benchmark: FloatArray) -> float | None
```

贝塔系数为 0.55。指数变动 1% 时，组合平均变动约 0.55%。

## 出处

- [Sharpe (1964). Capital Asset Prices: A Theory of Market Equilibrium under Conditions of Risk. The Journal of Finance.](https://doi.org/10.1111/j.1540-6261.1964.tb02865.x)
