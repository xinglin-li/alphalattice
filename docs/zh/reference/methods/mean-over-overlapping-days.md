# 重叠收益的均值检验（Newey–West）

收益区间重叠时，均值是否显著偏离零？

如果每天的数值都对应之后一个月的收益，今天和明天的数值就几乎覆盖同一个月。一百个这样的交易日，远没有一百份独立的证据。这项检验先考虑这种重叠，再判断均值是否不同于零。

假设某个每日数值的均值为 0.02。如果把各日当作互不相关，标准误为 0.01。由于收益区间相互重叠，均值的方差实际上是它的 4 倍。

记均值为 $\bar x$，考虑重叠后的标准误为 $\widehat{\mathrm{se}}(\bar x)$。t 值为：

$$
T = \frac{\bar x}{\widehat{\mathrm{se}}(\bar x)} \qquad T = \frac{0.02}{0.01 \times \sqrt{4}} = 1.0
$$

如果不作校正，t 值为 2.0，结果就会显得显著。

## 结果怎样判读

t 值离零越远，均值越难用偶然解释。收益覆盖的时间越长，样本中相互独立的时段越少。独立时段很少时，这项检验仍会过多地给出显著结果。

## 中文示例中的结果

示例工作区中，预测未来一个月收益的 53 个因子里，最强的一个 t 值为 2.71，临界值为 3.71。

## 计算方法

用均值除以标准误，标准误已考虑收益区间相互重叠的影响。

**Newey–West 标准误**

$x_t$ 为被检验的每日数值，例如秩相关系数，$\bar x$ 为其 $n$ 个交易日的均值。$\hat\gamma_j$ 为相隔 $j$ 日的自协方差，最多取到 $q$ 日。$\widehat{\mathrm{se}}(\bar x)$ 为均值的标准误，权重线性递减，以保证方差不为负。出处：[Newey, West (1987)](https://doi.org/10.2307/1913610)。

$$
\hat\gamma_j = \frac{1}{n} \sum_{t=j+1}^{n} (x_t - \bar x)(x_{t-j} - \bar x), \qquad \widehat{\mathrm{se}}(\bar x) = \sqrt{\frac{1}{n} \Big( \hat\gamma_0 + 2 \sum_{j=1}^{q} \big( 1 - \tfrac{j}{q+1} \big) \hat\gamma_j \Big)} \tag{1}
$$

**滞后期数**

$h$ 为每个收益率所覆盖的交易日数。相邻收益率共用部分交易日，所以滞后期数 $q$ 不小于 $h - 1$。$q_n$ 为 Newey 和 West (1994) 对 $n$ 个交易日给出的经验规则。出处：[Newey, West (1994)](https://doi.org/10.2307/2297912)。

$$
q = \min\left\{ n - 1,\ \max\{ h - 1,\ q_n \} \right\}, \qquad q_n = \left\lfloor 4 \left( \tfrac{n}{100} \right)^{2/9} \right\rfloor \tag{2}
$$

**原假设与备择假设**

原假设 $H_0$ 认为 $x_t$ 的期望为零，备择假设 $H_1$ 认为不为零。

$$
H_0:\ \mathbb{E}[x_t] = 0, \qquad H_1:\ \mathbb{E}[x_t] \ne 0 \tag{3}
$$

**检验统计量与 p 值**

$T$ 为检验统计量，标准误按 (1) 计算。$H_0$ 成立且样本足够大时，它近似服从标准正态分布，$\Phi$ 为其分布函数。$p$ 为出现同样偏离或更大偏离的概率。

$$
T = \frac{\bar x}{\widehat{\mathrm{se}}(\bar x)}, \qquad p = 2\, \big( 1 - \Phi(|T|) \big) \tag{4}
$$

## 说明与限制

样本包含足够多的交易日。

使用滚动样本外检验的样本。

持有期较长时，100 组无效应数据中仍有 12 组误报。检查持有期是否超过数个交易日。提高临界值，或改用区块标准误。

## 在 AlphaLattice 中使用

- `study summary` — `result`
- `study verify` — `result`
- `trial run` — `comparison`
- `trial show` — `comparison`

### 返回值

平均秩相关系数或首尾两组的平均收益差是否显著偏离零。

## 另见

[statsmodels.stats.sandwich_covariance.cov_hac](https://www.statsmodels.org/stable/generated/statsmodels.stats.sandwich_covariance.cov_hac.html)

## 用 Python 计算

```python
newey_west_mean_test(values: FloatArray, *, minimum_lag: int = 0) -> NeweyWestResult
```

## 出处

- [Newey, West (1987). A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix. Econometrica.](https://doi.org/10.2307/1913610)
- [Newey, West (1994). Automatic Lag Selection in Covariance Matrix Estimation. The Review of Economic Studies.](https://doi.org/10.2307/2297912)
