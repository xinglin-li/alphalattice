# 最大回撤

从高点到随后的低点，最大跌幅是多少？

最大回撤是从高点到之后低点的最大跌幅，也就是时机最差时的亏损：在最高点买入，在最低点卖出。

假设投入一元，价值依次为 1.00、1.20、0.90、1.10 和 1.30。它最后创出新高，但途中曾从 1.20 跌到 0.90：

<svg viewBox="0 0 360 140" aria-hidden="true"><polyline class="one" points="14.0,93.5 94.0,48.5 174.0,116.0 254.0,71.0 334.0,26.0"/><path class="mark" d="M94.0 48.5H174.0"/><path class="two" d="M174.0 48.5V116.0"/><text x="14.0" y="83.5">1.00</text><text x="94.0" y="38.5">1.20</text><text x="174.0" y="134.0">0.90</text><text x="254.0" y="61.0">1.10</text><text x="334.0" y="16.0">1.30</text></svg>**<ul><li class="one">一元的价值</li><li class="two">最大跌幅：25.0%</li><li class="mark">此前的高点：1.20</li></ul>**
从第 0 日起计，记第 $t$ 日的价值为 $\one{V_t}$，截至当天的最高值为 $M_t$。第 $t$ 日的回撤为：

$$
\two{D_t} = 1 - \frac{\one{V_t}}{M_t} \qquad \two{D_2} = 1 - \frac{\one{0.90}}{1.20} = \two{25.0\%}
$$

下跌 25.0% 之后，需要上涨 33.3% 才能回到原来的高点。

## 结果怎样判读

先想一想，遇到这样的跌幅能否继续持有。只比较相同日期的回撤，因为时间越长，遇到大跌的机会越多。区间较短或行情平稳时，回撤会低估今后的风险。

## 中文示例中的结果

在[第一项研究](../../examples/momentum-trials.md)中，领先最多的版本最大回撤为 39.2%，等权组合为 36.2%。

## 计算方法

把每天的价值与截至当天的最高值比较，其中最大的跌幅就是最大回撤。

**每日回撤**

$r_t$ 为第 $t$ 日的简单收益率，$V_t$ 为期初投入一元在第 $t$ 日的价值。$M_t$ 为截至当天的最高值，期初也计算在内。$D_t$ 为相对最高值的跌幅。

$$
V_0 = 1, \qquad V_t = V_{t-1} (1 + r_t), \qquad M_t = \max_{0 \le u \le t} V_u, \qquad D_t = 1 - \frac{V_t}{M_t} \tag{1}
$$

**最大回撤**

$D_{\max}$ 为 $n$ 个交易日中按 (1) 计算的最大跌幅。它表示亏损，页面上会加负号。

$$
D_{\max} = \max_{0 \le t \le n} D_t \tag{2}
$$

## 说明与限制

样本期包含市场下跌阶段。

至少需要两个交易日的价格。

区间过短或行情平稳时，历史最大回撤可能低估风险。今后的回撤可能更大。核对计算所覆盖的日期。查看组合风险分析中的历史下跌情景。

采用通用指标，未引用特定论文。

## 在 AlphaLattice 中使用

- [analyze compare](../commands/analyze-compare.md) — `deepest_fall_since`
- [analyze look](../commands/analyze-look.md) — `deepest_fall`, `deepest_fall_since`
- [strategy judge](../commands/strategy-judge.md) — `strategy`, `held_list`

### 返回值

区间内从高点到其后低点的最大跌幅。

## 用 Python 计算

期初投入一元，价值依次为 1.00、1.20、0.90、1.10 和 1.30。

```python
import numpy as np

worth = np.array([1.00, 1.20, 0.90, 1.10, 1.30])
fall = worth / np.maximum.accumulate(worth) - 1
print(f"{fall.min():.1%}")
```

```text
-25.0%
```

```python
maximum_drawdown(log_returns: FloatArray) -> float
```

从 1.20 跌至 0.90，最大回撤为 -25.0%。期末价值仍创出新高。
