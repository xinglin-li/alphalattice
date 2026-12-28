# 最大回撤

从高点到随后的低点，最大跌幅是多少？

## 在 AlphaLattice 中使用

- [analyze compare](../commands/analyze-compare.md) — `deepest_fall_since`
- [analyze look](../commands/analyze-look.md) — `deepest_fall`, `deepest_fall_since`
- [strategy judge](../commands/strategy-judge.md) — `strategy`, `held_list`

## 计算方法

用每天的价值除以截至当天的最高值，再减一。取各日结果中的最小值。

```python
maximum_drawdown(log_returns: 'FloatArray') -> 'float'
_deepest(path: 'Array') -> 'tuple[int, int]'
```

## 返回值

区间内从高点到其后低点的最大跌幅。

## 说明与限制

样本期包含市场下跌阶段。

至少需要两个交易日的价格。

**最大回撤**

$$
\min_t \left( \frac{V_t}{\max_{s \le t} V_s} - 1 \right)
$$

Vₜ 为期初投入一元在第 t 日的价值。

区间过短或行情平稳时，历史最大回撤可能低估风险。今后的回撤可能更大。

核对计算所覆盖的日期。

查看组合风险分析中的历史下跌情景。

采用通用指标，未引用特定论文。

## 示例

期初投入一元，价值依次为 1.00、1.20、0.90、1.10 和 1.30。

```python docs-example
import numpy as np

worth = np.array([1.00, 1.20, 0.90, 1.10, 1.30])
fall = worth / np.maximum.accumulate(worth) - 1
print(f"{fall.min():.1%}")
```

```text
-25.0%
```

从 1.20 跌至 0.90，最大回撤为 -25.0%。期末价值仍创出新高。
