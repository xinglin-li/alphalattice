# 近月波动率的历史分位

最近一个月的波动率高于往常吗？

45% 的波动率对公用事业公司来说很剧烈，对年轻的科技公司却很平常。这里把最近一个月与这只股票自己过去的各个月比较。

假设某只股票最近一个月的波动率为 45%，历史中位数为 30%。此前 100 个月中，有 88 个月波动更小。

记最近一个月的波动率为 $\hat\sigma_0$，此前的月数为 $K$。它在历史中的位置为：

$$
\pi = \frac{\#\{ k : \hat\sigma_k < \hat\sigma_0 \}}{K} \qquad \pi = \frac{88}{100} = 88\%
$$

它的波动是历史中位数的 1.5 倍，高于过去 88% 的月份。

## 结果怎样判读

分位较高，说明近期情况有变，但不说明价格会往哪个方向走。平静的月份之后往往仍然平静，剧烈的月份之后往往仍然剧烈。如果公司的业务已经改变，早年的数据参考价值有限。

## 示例中的结果

在[示例工作区](../../ask/performance.md)中，英伟达近 21 个交易日的年化波动率为 69.5%，是历史中位数 39.4% 的 1.76 倍，高于此前 88% 的区间。

## 计算方法

把最近 21 个交易日的波动率与此前每个等长区间比较，并给出这些区间的中位数和四分位数。

**最近一个月的历史分位**

把历史划分为互不重叠的区间，每个区间 21 个交易日。$s_k$ 为第 $k$ 个区间内日收益率的样本标准差，$\hat\sigma_k$ 为其波动率，全年按 $A$ = 252 个交易日折算。$k = 0$ 为最近的区间，与此前 $K$ 个区间比较。$\pi$ 为其中波动更小的占比，相等的按一半计入。

$$
\hat\sigma_k = \sqrt{A}\, s_k, \qquad \pi = \frac{1}{K} \sum_{k=1}^{K} \left( \mathbf{1}\{\hat\sigma_k < \hat\sigma_0\} + \tfrac{1}{2}\, \mathbf{1}\{\hat\sigma_k = \hat\sigma_0\} \right)
$$

### 用到的方法

- [年化波动率](annualized-volatility.md)：按年化口径计算，日收益率的波动有多大？

## 说明与限制

此前各月的波动率能代表通常水平。

至少需要 20 个此前的完整区块，每个交易日都要有价格。

公司业务发生变化或上市时间较短时，历史数据的参考价值有限。查看纳入比较的完整区块数。与所属行业的波动率比较。

比较使用同一只股票在不同区块的波动率。

## 在 AlphaLattice 中使用

- [analyze look](../commands/analyze-look.md) — `last_day_in_swings`, `volatility_21_sessions`, `usual_volatility_21_sessions`, `volatility_21_sessions_q25`, `volatility_21_sessions_q75`, `volatility_21_sessions_ratio`, `volatility_21_sessions_percentile`

### 返回值

近月波动率在该股历史分布中的位置。

## 另见

[scipy.stats.percentileofscore](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.percentileofscore.html)
