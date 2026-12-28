# 基于历史收益的单日区间

到下一个收盘时，价格可能变动多少？

这种方法给出下一交易日收益率的区间，预期五天中有四天落在其中。它结合了股票当前的波动幅度，以及自身历史涨跌的分布。

假设某只股票当前的单日波动率为 1.5%。历史上有十分之一的日子，跌幅超过当时波动率的 1.2 倍；另有十分之一，涨幅超过 1.3 倍。

记当前波动率为 $\hat\sigma$，历史上的两个倍数为 $\hat Q$，下跌取负号。区间的两个端点为：

$$
B = \exp(\hat\sigma\, \hat Q) - 1 \qquad e^{1.5\% \times (-1.2)} - 1 = -1.8\% \qquad e^{1.5\% \times 1.3} - 1 = 2.0\%
$$

## 结果怎样判读

预期五天中有一天落在区间之外，因此偶尔未命中并不代表失败。区间不预测方向。它也不知道日程安排：公司发布财报当天，实际波动会更大。

## 计算方法

把过去的涨跌除以当时的预期波动率，取 10% 和 90% 分位数，再乘以当前的波动率。

**区间端点**

$\ell_t$ 为第 $t$ 日的对数收益率，$\hat\sigma_t$ 为根据此前交易日估计的当日波动率。$\hat Q(u)$ 为最近 252 个 $x_t$ 的分位数。取 $u$ = 10% 和 90%，结合下一交易日的预期波动率 $\hat\sigma_{n+1}$，$B(u)$ 给出区间的两个端点，以简单收益率表示。出处：[Barone-Adesi, Giannopoulos, Vosper (1999)](https://doi.org/10.1002/(sici)1096-9934(199908)19:5<583::aid-fut5>3.0.co;2-s)。

$$
x_t = \frac{\ell_t}{\hat\sigma_t}, \qquad B(u) = \exp\left( \hat\sigma_{n+1}\, \hat Q(u) \right) - 1
$$

### 用到的方法

- [指数加权波动率（EWMA）](ewma-volatility.md)：当前的日波动率是多少？

## 说明与限制

假定按波动率调整后的日收益率在一年内分布相近。

先用 63 个日收益率初始化波动率，再用 252 个日收益率估计区间上下限。

季度财报发布等已知日期的事件可能影响区间。结果会注明估计区间未考虑事件日期。结合财报日历解读区间。

原方法模拟完整路径。这里仅取单日分布的两个分位数。

## 在 AlphaLattice 中使用

- [analyze foretell](../commands/analyze-foretell.md) — `low`, `high`, `low_price`, `high_price`（预测下一交易日时）

### 返回值

下一个交易日收益率的估计区间。

## 出处

- [Barone-Adesi, Giannopoulos, Vosper (1999). VaR without correlations for portfolios of derivative securities. Journal of Futures Markets.](https://doi.org/10.1002/(sici)1096-9934(199908)19:5<583::aid-fut5>3.0.co;2-s)
