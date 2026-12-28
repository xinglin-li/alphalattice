# 年化波动率

按年化口径计算，日收益率的波动有多大？

波动率衡量收益率围绕平均水平变动的幅度，按年表示，便于与年收益率对照。数值越高，上涨和下跌的幅度都越大。

假设五个交易日的收益率为 1%、-2%、1.5%、-0.5% 和 0.8%。多数落在下图的色带以内：

<svg viewBox="0 0 360 152" aria-hidden="true"><rect class="two band" x="1" y="28.5" width="358" height="74.6" rx="3"/><rect class="one" x="27.6" y="43.6" width="26.4" height="26.4" rx="3"/><text x="40.8" y="146">+1.0%</text><rect class="one" x="97.2" y="70.0" width="26.4" height="52.7" rx="3"/><text x="110.4" y="146">-2.0%</text><rect class="one" x="166.8" y="30.5" width="26.4" height="39.5" rx="3"/><text x="180.0" y="146">+1.5%</text><rect class="one" x="236.4" y="70.0" width="26.4" height="13.2" rx="3"/><text x="249.6" y="146">-0.5%</text><rect class="one" x="306.0" y="48.9" width="26.4" height="21.1" rx="3"/><text x="319.2" y="146">+0.8%</text><path class="mark" d="M1 65.8H359"/></svg>**<ul><li class="one">日收益率</li><li class="two">上下各一个标准差：1.42%</li><li class="mark">均值：0.16%</li></ul>**
记日收益率的标准差为 $\two{s}$，全年交易日数为 $A$ = 252。年化波动率为：

$$
\hat\sigma = \sqrt{A}\,\two{s} \qquad \hat\sigma = \sqrt{252} \times \two{1.42\%} = 22.5\%
$$

五个交易日太少，不能用来判断，这里只说明计算过程。

## 结果怎样判读

与同期指数的波动率对照着看。平稳时期算出的波动率可能低估之后的波动。它也分不清平稳上涨后的一次大跌与均匀的涨跌，因此还要看最大回撤。

## 中文示例中的结果

在[第一项研究](../../examples/momentum-trials.md)中，领先最多的版本年化波动率为 30.8%，等权组合为 19.0%。

## 计算方法

把日收益率的标准差折算到一年。提问时取最近 252 个交易日，检验策略时取整个回测区间。

**日收益率的标准差**

$r_t$ 为第 $t$ 日的简单收益率，$n$ 为收益率的个数，$\bar r$ 为均值。$s$ 为样本标准差，均值由同一样本估计，所以除数取 $n - 1$。

$$
\bar r = \frac{1}{n} \sum_{t=1}^{n} r_t, \qquad s^2 = \frac{1}{n - 1} \sum_{t=1}^{n} (r_t - \bar r)^2 \tag{1}
$$

**年化波动率**

$\hat\sigma$ 为年化波动率，$A$ = 252 为全年交易日数。各日收益率互不相关且波动相同时，波动率按时间的平方根增长。

$$
\hat\sigma = \sqrt{A}\, s \tag{2}
$$

**波动率的标准误**

$\widehat{\mathrm{se}}(\hat\sigma)$ 为波动率的大样本标准误，取最近 $n$ = 252 个收益率计算。$\hat\kappa$ 为样本峰度，正态分布的峰度为 $3$。极端涨跌越多，$\hat\kappa$ 越大，波动率的估计越不确定。

$$
\widehat{\mathrm{se}}(\hat\sigma) = \frac{\hat\sigma}{2} \sqrt{\frac{\hat\kappa - 1}{n}}, \qquad \hat\kappa = \frac{\frac{1}{n} \sum_{t=1}^{n} (r_t - \bar r)^4}{\left(\frac{1}{n} \sum_{t=1}^{n} (r_t - \bar r)^2\right)^2} \tag{3}
$$

## 说明与限制

用这一估计值判断未来一年的波动，前提是过去一年有代表性。

计算近一年的波动率需要连续 252 个交易日的数据。

平稳年份的波动率可能低估随后的波动。模拟中，收益率服从自由度为六的 t 分布时，估计的标准误约偏小 8%。尾部越厚，低估越明显。最近一个月的波动率处于历史较高分位。结合近月波动率的历史分位解读年化波动率。

采用教科书中的年化波动率及其大样本标准误，未引用特定论文。

## 在 AlphaLattice 中使用

- [portfolio risk](../commands/portfolio-risk.md) — `beside_index`（指数自身的波动率）
- [analyze compare](../commands/analyze-compare.md) — `volatility_annualized`
- [analyze look](../commands/analyze-look.md) — `volatility_annualized`
- [strategy judge](../commands/strategy-judge.md) — `strategy`, `held_list`

### 返回值

日收益率的年化标准差。

## 另见

[scipy.stats.kurtosis](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.kurtosis.html)

## 用 Python 计算

五个交易日的收益率依次为 1%、-2%、1.5%、-0.5% 和 0.8%。

```python
import numpy as np

daily = np.array([1, -2, 1.5, -0.5, 0.8]) / 100
year = 252
print(f"{daily.std(ddof=1):.2%}")
print(f"{daily.std(ddof=1) * np.sqrt(year):.1%}")
```

```text
1.42%
22.5%
```

```python
annualized_volatility(simple_returns: FloatArray, deviation: float | None = None) -> float
swings_error(swing: float, came: Array) -> float | None
```

日波动率为 1.42%，年化后为 22.5%。仅凭五个交易日的数据不足以作出判断。
