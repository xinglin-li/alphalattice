# 读懂结果里的时间口径

读取面板的时间标记时，要同时看评估和输入历史。封存的结果保留其封存时所用的输入；之后的数据会产生一个以其自身标识区分的新结果。供应商的重述仍可能使已发布的数值与其当前数字不同。证据缺失时，标记保持为 `NOT_RECORDED`，不要根据结果的日期推断历史口径。

| 结果 | 完整答复的位置 |
| --- | --- |
| 实验 | `timing.temporal_scope` |
| 因子构建或试验 | `temporal_scope` |
| 已安装的组合报告 | `reading_context.temporal_scope` |

使用已保存的完整答复，或加上 `--view full`。`--output` 会保留紧凑显示可能省略的字段。

## 看懂持仓的录入日与形成日 {#positions-date-and-formation}

对于更新，`research-update plan --package <package> --date <date>` 中指定的日期，就是进入交易日（entry session），即持仓在开盘时录入的交易日。

- 形成日是其前一个交易所交易日。该日的收盘，即为持仓的数值信息截止点。
- 未被拒绝的计划，其 `positions_for` 给出 `trade_date`、`as_of_session`、`as_of_close_at`，以及一段平实的 `reading`。
- 日期被拒绝时，拒绝信息会说明下一步怎么做。

所指定的日期，既不是最后下载的行情日，也不是形成日。证据另有独立的来源可用性说明。

## 看懂名单的起点与评估窗口 {#membership-and-evaluation}

`t0_session` 是第一个合格面板的结束交易日。它的初始名单会回填较早的成员，之后观察到的进入和退出，提供此后的历史。

- T0 之前的覆盖是近似的，并非完整的按当时可知的成员名单。
- 由仍然存续的上市标的收集的名单，会被标记为带有幸存者偏差（`survivorship_bias`）。产品不检验之后的观察是否修正了这一标记。

| 字段 | 读作 |
| --- | --- |
| `initial_cohort_size` | 回填的上市标的数量 |
| `window_start`, `window_end` | 被评估的窗口 |
| `data_start` | 结果的输入数据包读取的第一个交易日 |
| `window_before_t0`, `data_before_t0` | 这两个标记说明被评估的窗口和输入历史是否早于 T0。所需日期缺失时，该标记为 `null`。 |
| `universe_basis` | 成员依据；`INITIAL_COHORT_BACKFILL_NOT_POINT_IN_TIME` 表示回填 |
| `survivorship_bias` | 名单政策的偏差 |

## 看懂行业与价格口径 {#sector-and-price-history}

结果的 `sector_treatment` 来自面板的 `sector_history_treatment`：

- `CURRENT_CLASSIFICATION_BACKFILLED`：整个历史区间使用当前行业分类。
- `FIRST_RECORDED_CLASSIFICATION_BACKFILLED_THEN_AS_OBSERVED`：先回填首次记录的行业分类，之后的变更从各自的生效交易日起计入。

两者都不保证历史行业分类完整。`sector_observed_on`、`sector_reclassification_count` 和 `sector_first_reclassified` 标明观察日期和变更。

行业刷新在所属交易所的交易日或下一个交易日生效，且不越过第一个未发布的交易日。行业刷新从不改变已发布的交易日。计算使用每个交易日的生效行业。供应商对价格的重述仍可能改变已发布的数值。

行情口径有两种：

- 字段 `price_basis: split_adjusted`：采用供应商当前的拆股口径，并以复权收盘价对之后的拆股和分红做向后调整。缩放不变性不代表它具有按当时可知的性质。
- 字段 `price_basis: unadjusted`：使用实际成交的价格和股数，并把结果快照记录的每一次拆股都计入，不论该拆股在当日是否已知。

名称带 `_pit` 的公式叶子，会把实际成交的数值重新基准到其交易日。对 `volume_pit`，小数拆股比例按价格调整处理，拆股前的股数假定按拆股的方式缩放；这一点无法离线核对。未知的标记保留在 `statements` 中。

源码契约：[时间标记](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/feature_engine/publication/temporal_statement.py)、[读回时序](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/control/product_host/research_authoring/timing.py)、[行业词汇](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/domain_contracts/sector_treatment.py)、[生效交易日](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/market_data_ops/sources/sector_forward.py)。
