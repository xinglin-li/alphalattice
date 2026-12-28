# Engle–Granger 价差检验

两个标的之间的价差会收敛吗？

业务相似的两家公司，股价之间常常保持稳定的比例。这项检验要回答的是：价格偏离这一比例后，价差是会重新收敛，还是两者各走各的。

假设两只股票的价格偏离通常的比例 8%。如果每过一天价差保留 95%，它会这样收敛：

<svg viewBox="0 0 360 128" aria-hidden="true"><path class="mark" d="M30 108H356"/><path class="two" d="M30 66.0H103.4V108"/><polyline class="one" points="30.0,24.0 35.4,28.2 40.9,32.2 46.3,36.0 51.7,39.6 57.2,43.0 62.6,46.3 68.0,49.3 73.5,52.3 78.9,55.1 84.3,57.7 89.8,60.2 95.2,62.6 100.6,64.9 106.1,67.0 111.5,69.1 116.9,71.0 122.4,72.9 127.8,74.6 133.2,76.3 138.7,77.9 144.1,79.4 149.5,80.8 155.0,82.2 160.4,83.5 165.8,84.7 171.3,85.9 176.7,87.0 182.1,88.0 187.6,89.0 193.0,90.0 198.4,90.9 203.9,91.7 209.3,92.5 214.7,93.3 220.2,94.0 225.6,94.7 231.0,95.4 236.5,96.0 241.9,96.6 247.3,97.2 252.8,97.7 258.2,98.3 263.6,98.7 269.1,99.2 274.5,99.6 279.9,100.1 285.4,100.5 290.8,100.8 296.2,101.2 301.7,101.5 307.1,101.9 312.5,102.2 318.0,102.5 323.4,102.7 328.8,103.0 334.3,103.2 339.7,103.5 345.1,103.7 350.6,103.9 356.0,104.1"/><text x="13" y="28.0">8%</text><text x="13" y="70.0">4%</text><text x="103.4" y="124">14</text></svg>**<ul><li class="one">两者的价差，逐日变化</li><li class="two">半衰期：13.5 个交易日</li><li class="mark">价差为零</li></ul>**
记价差经过一天后保留的比例为 $\hat\theta$。缩小一半所需的时间为：

$$
\two{h} = \frac{\ln(1/2)}{\ln \hat\theta} \qquad \two{h} = \frac{\ln 0.5}{\ln 0.95} = \two{13.5}
$$

二十个交易日后，8% 的价差还剩 2.9%。

## 结果怎样判读

先看结论：只有三项检验都认为价差会收敛，半衰期才有意义。再看比例在后半段是否仍然成立。检验的组合多了，总有一些会碰巧显得收敛，因此应在查看价格之前选定两个标的。

## 中文示例中的结果

在[示例工作区](../../ask/price-gap.md)中，可口可乐与百事的比例用前五年数据拟合，之后不再成立：后续 1,258 个交易日中，有 636 个的价差超过两倍标准差。

## 计算方法

用前半段数据拟合两者的价格比例，并检验围绕它的价差是否会收敛。之后保持比例不变，在后半段继续跟踪。

**价格比例与价差**

$P_{1,t}$ 和 $P_{2,t}$ 为两者第 $t$ 日的复权价格。用前半段数据作最小二乘拟合，得到对数价格之间的比例 $\hat\beta$ 和截距 $\hat a$。$\hat z_t$ 为余下的价差，以对数表示。出处：[Engle, Granger (1987)](https://doi.org/10.2307/1913236)。

$$
\log P_{1,t} = a + \beta \log P_{2,t} + z_t, \qquad \hat z_t = \log P_{1,t} - \hat a - \hat\beta \log P_{2,t} \tag{1}
$$

**原假设与备择假设**

原假设 $H_0$ 下，(3) 中的系数 $\phi$ 为零，价差没有固定的中心。备择假设 $H_1$ 下，价差会被拉回。

$$
H_0:\ \phi = 0, \qquad H_1:\ \phi < 0 \tag{2}
$$

**Engle–Granger 统计量**

$\Delta$ 表示相对前一日的变化。各 $\psi_j$ 项用于吸收相邻交易日之间的相关性，项数 $k$ 由赤池信息准则确定。$u_t$ 为误差项，$T$ 为检验统计量，$\widehat{\mathrm{se}}(\hat\phi)$ 为标准误。由于比例是拟合得到的，$T$ 须对照专用的临界值，比 $t$ 分布更严格。对同一价差还作 ADF 和 KPSS 检验，三者须在 5% 水平上一致。出处：[Engle, Granger (1987)](https://doi.org/10.2307/1913236)。

$$
\Delta \hat z_t = \phi\, \hat z_{t-1} + \sum_{j=1}^{k} \psi_j\, \Delta \hat z_{t-j} + u_t, \qquad T = \frac{\hat\phi}{\widehat{\mathrm{se}}(\hat\phi)} \tag{3}
$$

**半衰期**

$\theta$ 为价差在一日之后仍保留的比例，$\mu$ 为截距，$v_t$ 为误差项。$h$ 为价差缩小一半所需的交易日数，仅当 $\hat\theta$ 在 $0$ 与 $1$ 之间时给出。

$$
\hat z_t = \mu + \theta\, \hat z_{t-1} + v_t, \qquad h = \frac{\ln(1/2)}{\ln \hat\theta} \tag{4}
$$

**后半段的价差扩大**

保持 (1) 中的 $\hat a$ 和 $\hat\beta$ 不变，$D_t$ 为后半段的价差，以前半段的样本标准差 $s_z$ 为单位，超过 2 倍即为扩大。价差扩大后在同一侧停留满 3 个半衰期，视为比例失效；半衰期未知时按 63 个交易日计算。

$$
D_t = \frac{\hat z_t}{s_z}, \qquad |D_t| > 2 \tag{5}
$$

## 说明与限制

价格已复权、比例稳定、两个标的在查看数据前选定。

至少 756 个有可用价格的共同交易日。

比例发生变化，或查看行情后筛选了许多标的组合。沿用原比例后，原先会收敛的价差扩大且没有收敛，或已经检验了多组标的。参考前半段的检验前，先看后半段的表现和已检验的标的组合数。

后半段沿用固定比例和前半段的波动尺度。同一目标下对每组标的只计数一次。 使用固定随机种子重放独立高斯随机游走，有 21 组被判为会收敛，共 512 组（4.10%）。

## 在 AlphaLattice 中使用

- `analyze gap` — `ratio`, `gap_now`, `wide_days`, `closed_within`, `engle_granger_statistic`, `engle_granger_p_value`, `adf_statistic`, `adf_p_value`, `kpss_statistic`, `kpss_p_value`

### 返回值

价差是否收敛、半衰期，以及固定比例后的表现。

## 另见

[statsmodels.tsa.stattools.coint](https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.coint.html) · [statsmodels.tsa.stattools.adfuller](https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.adfuller.html) · [statsmodels.tsa.stattools.kpss](https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.kpss.html) · [statsmodels.regression.linear_model.OLS](https://www.statsmodels.org/stable/generated/statsmodels.regression.linear_model.OLS.html)

## 用 Python 计算

用随机种子 104 生成拟合期的 378 个交易日。第一个对数价格等于第二个的 1.4 倍加上平稳扰动。

```python
from numpy import column_stack, ones
from numpy.random import default_rng
from statsmodels.regression.linear_model import OLS
from statsmodels.tsa.stattools import coint

rng = default_rng(104)
other = rng.normal(size=378).cumsum()
own = 1.4 * other + rng.normal(size=len(other))
ratio = OLS(own, column_stack((ones(len(other)), other))).fit().params[1]
_, p_value, _ = coint(own, other, trend="c", return_results=False)
print(f"{ratio:.2f} {p_value:.3f}")
```

```text
1.40 0.000
```

```python
fit(log_prices: FloatArray, places: Places) -> Fit
replay(model: Fit, log_prices: FloatArray, places: Places) -> Replay
```

拟合比例约为 1.4，Engle–Granger 拒绝无协整的原假设。完整结果还用 ADF 和 KPSS 检验价差。

## 出处

- [Engle, Granger (1987). Co-Integration and Error Correction: Representation, Estimation, and Testing. Econometrica.](https://doi.org/10.2307/1913236)
