# 夏普比率

每承担一单位波动，策略获得多少收益？

夏普比率是每承担一单位波动所获得的收益，用来比较平稳和剧烈的策略。收益更高但波动同比例放大时，夏普比率并不会提高。

假设某策略平均每日收益 0.05%，日收益率的标准差为 1%。折算到全年：

<svg viewBox="0 0 360 74" aria-hidden="true"><rect class="one" x="1" y="4" width="230.2" height="26" rx="3"/><text class="end" x="239.2" y="22">12.6%</text><rect class="two" x="1" y="40" width="290.0" height="26" rx="3"/><text class="end" x="299.0" y="58">15.9%</text></svg>**<ul><li class="one">全年平均收益</li><li class="two">全年波动率</li></ul>**
记全年平均收益为 $\one{A\bar r}$，全年波动率为 $\two{\sqrt{A}\,s}$。夏普比率为：

$$
\hat S = \frac{\one{A\bar r}}{\two{\sqrt{A}\,s}} \qquad \hat S = \frac{\one{12.6\%}}{\two{15.9\%}} = 0.79
$$

每承担 1 个百分点的波动，获得 0.79 个百分点的收益。

## 结果怎样判读

与同期的指数或股票池对照着看。低于零表示策略亏损。如果大额亏损很少出现，而样本期内恰好没有，或者只展示多个版本中最好的一个，较高的夏普比率会误导。

## 中文示例中的结果

在[第一项研究](../../examples/momentum-trials.md)中，领先最多的版本夏普比率为 1.04，等权组合为 0.87，但它仍未通过检验。

## 计算方法

日收益率的均值除以日收益率的标准差，再折算到一年。

**均值与标准差**

$r_t$ 为第 $t$ 日扣除交易成本后的简单收益率，$n$ 为收益率的个数。$\bar r$ 为均值，$s$ 为样本标准差。

$$
\bar r = \frac{1}{n} \sum_{t=1}^{n} r_t, \qquad s^2 = \frac{1}{n - 1} \sum_{t=1}^{n} (r_t - \bar r)^2 \tag{1}
$$

**年化夏普比率**

$\hat S$ 为年化夏普比率，$A$ = 252 为全年交易日数。Sharpe (1994) 使用相对基准的超额收益，基准通常为现金。这里假定现金收益为零，所以直接使用 $r_t$。出处：[Sharpe (1994)](https://doi.org/10.3905/jpm.1994.409501)。

$$
\hat S = \frac{A\, \bar r}{\sqrt{A}\, s} = \sqrt{A}\, \frac{\bar r}{s} \tag{2}
$$

## 说明与限制

同等幅度的上涨和下跌对波动率的影响相同。

至少需要两个日收益率，且不能完全相同。

策略若偶尔出现大额亏损，亏损发生前的夏普比率可能偏高。查看最大回撤相对波动率是否偏大。同时查看相对原股票池的超额收益和标准误。

## 在 AlphaLattice 中使用

- [strategy judge](../commands/strategy-judge.md) — `strategy`, `held_list`

### 返回值

按年化口径计算的单位波动收益。

## 用 Python 计算

某策略的日均收益率为 0.05%，日波动率为 1%，全年按 252 个交易日计。

```python
import math

mean, spread = 0.0005, 0.01
print(f"{mean / spread * math.sqrt(252):.2f}")
```

```text
0.79
```

```python
sharpe_ratio(simple_returns: FloatArray, deviation: float | None = None) -> float | None
```

年化夏普比率为 0.79。

## 出处

- [Sharpe (1994). The Sharpe Ratio. The Journal of Portfolio Management.](https://doi.org/10.3905/jpm.1994.409501)
