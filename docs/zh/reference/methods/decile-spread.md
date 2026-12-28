# 最高与最低十分位组的收益差

排名最高和最低的两个十分位组，收益率相差多少？

## 在 AlphaLattice 中使用

- `study summary` — `result`
- `study verify` — `result`

## 计算方法

每个交易日按因子值给股票排序，相同值取平均秩。用最高十分位组的平均后续简单收益率减去最低十分位组的对应值，再对各日收益差取均值。

```python
decile_spread_from_ranks(ranks: 'FloatArray', finite_targets: 'FloatArray') -> 'float | None'
```

## 返回值

因子排名最高组与最低组的后续收益率之差。

## 说明与限制

两端的股票均可按记录的价格成交。

每个交易日至少需要 100 只股票。

两端可能集中在少数小公司。

核对两端分组的日换手率是否偏高。

查看策略检验中扣除成本后的结果。

按十分位分组是通行做法，未引用特定论文。

## 示例

将二十只股票按因子值排序，收益率随因子值逐只上升。

```python docs-example
import numpy as np

earned = np.linspace(-0.010, 0.028, 20)
tenth = len(earned) // 10
print(f"{earned[-tenth:].mean() - earned[:tenth].mean():.2%}")
```

```text
3.60%
```

排名最高的两只股票与最低的两只股票之间，平均收益率之差为 3.60%。
