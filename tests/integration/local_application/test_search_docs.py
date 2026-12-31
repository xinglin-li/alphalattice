"""One sentence asked of the product: found, short, and without a Host, a workspace or a model."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from contextlib import suppress
from itertools import batched
from pathlib import Path
from typing import Any, Final
from uuid import UUID

import duckdb
import numpy as np
import pytest

from alphalattice.capabilities.knowledge.known import known_entries
from alphalattice.capabilities.knowledge.methods import method_told
from alphalattice.foundation.data_layer.passages import Passages
from alphalattice.interface.local_application import (
    cli,
    client,
    command_cards,
    example_host,
    search_docs,
    tool_lines,
)
from alphalattice.interface.local_application.cli_contract import command_table, flag
from alphalattice.interface.local_application.failure_codes import LocalResearchClientError

TEST_SOURCE = "src/alphalattice/interface/local_application/search_docs.py"
WHOLE = search_docs.ANSWER_BYTES + search_docs.STANDS_BYTES
"""The room of a whole answer: what is found, and what stands here beside it."""
EXAM = """\
goal | how long did each stage of the goal take
activity | what were the newest requests and what did each read
experience record | before I start I need to know what was tried earlier on this idea
plugin | new plugin scaffold pls
experience goal | does an old finding still hold given the new one
committee | what does comitee think of the book
workbench | get me a one-time link to the workbench
goal | I want to open a goal for the filings signal and bind this session to it
experience record | find the older notes most related to tax-loss selling
goal | add note to goal momentum failed in small caps
portfolio-update research-update | show the latest portfolio update
score research-update | show the score snapshot the strategy published
plugin | what plugins are installed and what do they take
analyst-reads | who reads analyst bundles now
plugin | run that installed capability with these parameters
usage-reading | turn on reading the agents' usage for this workspace
strategy | how's my strategy been doing lately
activity | I have to wait for this task to end without a timer
experience goal | this old lesson is about the wrong sector, fix it
book | export a delivery report for the book
data data-update | are the prices and filings current?
strategy | turn the strategy on so it runs forward day by day
backup | I should back up what the workspace cannot rebuild before the change
portfolio | I need to see where the portfolio book stands before the committee meets
decision | what is waiting on me right now
model | I want to test this model on a copy of the workspace before anything else
strategy | before I try the strategy I should check its file is fine
portfolio-update research-update | plan portfolio update for yesterdays sessions
automation | turn daily update on for these pkgs
goal | take this session to the open goal
goal | stop the goal, it's not worth it, mark it abandoned
research-update | show the latest research update and its book
analyst-reads | I need the analyst bundles to be read by the lead from now on
book study | draft a book from one candidate of the study
trial feature | run a trial on the factor I planned
goal | the goal's target changed, update its declaration
committee | I'm on the committee, what's been said on the floor so far
candidate study | put these two saved candidates side by side
review bundle | the CRO wants a dossier for this book, send it to me
committee | send my view to the committee
task activity | is anythng still running?
experience | what did we learn from the last few runs
result study | compare two saved results whats diff
feature | list formula factors in plan
session | print the exporter settings for claude code
review | I have to request a CRO review of this book before publishing
decision | I need to know whether the person already answered the question I asked
study | compare two finished books on the same data
portfolio-update research-update | run the planned portfolio update
goal | I'm done with this goal, close it out
experience | 把我对这次试验的复盘记下来
committee | 投委会对仓位那块有什么意见
decision | 你问我的那个问题，我的答复是：是
committee | 把我写的意见递交给投委会
research-update | 先规划一下研究更新，对到最新一个交易日
experience | 前面几次失败的尝试，结论都记在哪儿了
data-update data | 昨晚更新的那批行情数据入库完成没？
committee | 有没有人在投委会点我的名
portfolio | 这个组合在大跌的月份最多能亏多少
analyst-reads | 现在谁在读分析师的材料包
session | 这次对话用了多少 token
activity | 跑完了通知我的 codex 线程
network | 工作区能不能联网，现在是开着还是关着
score research-update | 策略发布的打分快照给我看下
backup | 把工作区里重建不了的东西备份一份
storage | 工作区占了多少盘
decision | 等我回答那个问题，等到回答为止
automation | 把这个组合的资金定成 200 万美元
data experience | 用 SQL 查一下上周每只股票的收盘价
portfolio-update research-update | 为昨天的交易时段规划一次组合更新
task activity | 机器上还有没有在跑的活儿？
trial feature | 把我规划的因子跑一次试验
committee | 我在投委会里，台上现在讨论到哪一条了
handoff study | 基于这次因子决定的 alpha 声明，先预览一下，什么都别跑
portfolio | 投资组合现在是什么状况
declaration study | 把这个声明在 JSON 和 YAML 之间转一下
model | 这个模型能不能在工作区的复制品上先试一下
issue | 数据里有哪些待处理的问题
schema operation | 这个命令要填哪些字段，给我看下模板
evidence | SEC 文件里哪些提到了这个短语
strategy | 拿 2018 年以来的数据回放这个策略，给我打个分
strategy | 把这个策略挂上，让它开始逐日往前推
result book | 把这个结果导出成文件
incident task | 有没有没处理的事故记录
strategy | 我想把一个选股规则写成代码文件，好让系统执行
decision | 现在有什么在等我拍板
risk-link strategy | 把这份风险研究报告挂到组合上当证据
upgrade | 升级之后改了哪些研究，给我看一眼
strategy | 眼下在跑的那个策略，停掉吧
release strategy | 把保存好的开发结果冻结成候选
evidence-consent | SEC 下载额度现在还剩多少
curation study | 这次因子研究里哪些因子该留下，给我看选择依据
experience record | 这个想法以前试过没有，结果咋样
study | 两份跑完的组合，同一份数据，比一比
event activity | 把我刚做的这件事记进活动流
calibration research-update | 用打分快照校准组合输入
plugin | 装了哪些插件，各要什么输入
review | 这个文件夹里分析师的回答都提交了吗
review bundle | 这个组合的 CRO 卷宗发给我
study history | 全部研究里，做过的回测一共几个
"""  # noqa: RUF001
"""A hundred sentences, half of them Chinese, each after the families that answer it. Their writer
saw every command's purpose and none of the sentences the search reads."""


ASKED = """\
factor/momentum | Do last year's winners keep rising?
factor/momentum | 过去一年涨得最多的股票还会继续涨吗？
trap/best-of-many | I tried thirty versions and the best one has a t-value of 2.4. Is it real?
trap/best-of-many | 我试了很多参数，最好的那个可信吗？
trap/looking-ahead | Can I use a company's quarterly numbers from the last day of the quarter?
trap/only-the-survivors | 我的股票池是今天的标普 500 成分股，回测十年会有什么问题？
trap/too-short-a-span | Is two years of backtest enough to tell?
trap/overlapping-returns | How do I test 21-day forward returns taken every day?
trap/a-model-that-knows-the-future | 能不能让语言模型读 2023 年的新闻来预测当时的股价？
model/trading-costs | The strategy trades half its book every week. What will costs leave?
model/optimised-weights | 组合优化比等权更好吗？
factor/52-week-high | Does buying stocks at their 52-week high work?
factor/short-term-reversal | 上个月跌得最多的股票会反弹吗？
factor/idiosyncratic-volatility | Are calm stocks better than volatile ones?
factor/hard-to-trade | What does amihud_21 tell me?
data/the-newest-day | 今天收盘后马上取数据，成交量准不准？
data/a-ticker-is-not-a-company | A company changed its ticker. How do I join its history?
filing/public-after-the-close | 10-K 是盘后发布的，当天收盘能用吗？
filing/current-reports | Which 8-K should I read first?
filing/a-late-report | 公司推迟提交年报意味着什么？
"""  # noqa: RUF001
"""What a research asks, each after the entry of knowledge that answers it."""


METHOD_EXAM = """\
development | method/freeze-the-research-plan
What should I write down before looking at the returns?
看结果以前，哪些条件必须先写进研究方案？
development | method/freeze-the-research-plan
Can I end the experiment once the score turns positive?
分数刚转正就结束试验，会影响显著性吗？
development | method/freeze-the-research-plan
I changed the end date after a bad month. How do I label the result?
因为某个月拖累业绩，我改了截止日，这次还算验证吗？
development | data/an-index-list-has-dates trap/only-the-survivors
What happens if I backtest today's constituents in earlier years?
用现有成分股回测多年前，会产生什么偏差？
development | data/an-index-list-has-dates trap/only-the-survivors
How do I handle a company that was delisted while I owned it?
组合持仓中途退市，末笔收益该怎么处理？
development | trap/looking-ahead filing/public-after-the-close data/restated-figures
Could yesterday's closing decision have seen this earnings release?
报告是昨天提交的，昨天收盘策略究竟看得到吗？
development | trap/looking-ahead filing/public-after-the-close data/restated-figures
Which filing version should a simulated April decision read?
回到四月份做模拟决策，该使用哪个申报版本？
development | trap/looking-ahead filing/public-after-the-close data/restated-figures
Why is the fiscal period end too early for the earnings input?
为什么不能一到财季结束就把财报数据放进回测？
development | data/raw-prices-and-actions data/a-price-level-then data/a-split-left-in
Should a minimum-dollar-price screen use the adjusted close?
最低股价筛选应使用复权价还是实际价？
development | data/raw-prices-and-actions data/a-price-level-then data/a-split-left-in
How do I tell whether the vendor has already included dividends?
怎么核实行情供应商是否已经计入股息再投资？
development | method/audit-the-comparable-sample
Why did thousands of observations disappear after I joined these returns?
两条收益序列一连接就少了很多行，哪里可能出了问题？
development | method/audit-the-comparable-sample
One market closed early and the other did not. Which observations pair up?
一个交易所提前收市，另一个正常收市，这天怎么配对？
development | method/audit-the-comparable-sample
Can I fill a suspended name's missing close with zero return?
停牌日没有收盘记录，能把收益直接填成零吗？
development | trap/the-wrong-benchmark
Is a large-cap index a fair comparison for this small-company strategy?
小盘策略与大盘指数比较，能说明选股能力吗？
development | trap/the-wrong-benchmark
Should I compare against cash, the whole list, or the broad market?
这个问题的对照应选现金、同股票池还是宽基指数？
development | method/read-factor-groups
Is the spread coming from winners, losers, or both?
多空差究竟来自头组上涨还是尾组走弱？
development | method/read-factor-groups
Does a signal improve gradually across all quantiles?
各分位数组合的后续收益有没有逐级变化？
development | method/read-factor-groups
Why did the effect vanish when I weighted by capitalization?
换成市值加权后差异消失，应怎样理解？
development | model/trading-costs
How much did the rebalance really buy and sell after price drift?
价格先变动再调仓，实际买卖了组合的多少？
development | model/trading-costs
What is the difference between reporting one-way and total traded value?
报告里的单边换手和双边成交额有什么区别？
development | model/trading-costs
At what fee level does the net lead disappear?
单边费率升到多少时，扣费后的超额会消失？
development | model/trading-costs
Will the best gross variant stay ahead if spreads widen?
价差变宽后，毛收益第一的方案还领先吗？
development | model/trading-costs
What should I keep fixed when varying the execution charge?
检验不同交易费率时，哪些研究条件应锁定？
development | method/estimate-capacity-with-scenarios
How much of the market's volume would a larger book require?
组合规模扩大后，订单会占市场成交量多少？
development | method/estimate-capacity-with-scenarios
What happens if orders larger than the allowed participation are deferred?
超过成交占比上限的订单推迟执行，会怎样影响结果？
development | method/choose-a-t-test-or-resampling
When is a paired mean interval reasonable for daily active returns?
每日主动收益在什么条件下适合用配对 t 区间？
development | method/choose-a-t-test-or-resampling
Should I resample individual days or keep neighboring dates together?
重抽样时可以逐日抽取，还是应该保留相邻交易日？
development | method/choose-a-t-test-or-resampling
How do I compare two strategies that ran on exactly the same dates?
两套策略在完全相同的日期运行，该怎样比较均值？
development | trap/overlapping-returns
I computed a new one-month return every day. How do I correct the standard error?
每天都算过去一个月的收益，标准误应该怎么修正？
development | trap/overlapping-returns
Does sharing holding days inflate how much evidence I appear to have?
许多远期标签覆盖同一批交易日，会高估样本信息量吗？
development | trap/too-short-a-span
How many years would I need to detect a modest net improvement?
要识别不大的净超额，至少要多少年的记录？
development | trap/too-short-a-span
The current sample is small. What effect could it realistically detect?
目前样本偏少，可以识别多大的效应？
development | trap/too-short-a-span
How do I pick the length of a comparison before seeing its outcome?
未看试验结果时，应如何确定比较区间的长度？
development | method/control-family-wise-error
I tried a dozen variants. How should I adjust the smallest p-value?
同一想法试了十几套参数，最低 p 值应如何校正？
development | method/control-family-wise-error
What threshold controls the chance of any false positive in my planned comparisons?
怎样定门槛，才能控制整组比较至少出现一次误报的概率？
development | method/screen-with-false-discovery-control
I can tolerate some false leads in a screening list. How should I set the cutoff?
做候选池初筛时允许少量误报，应该用什么门槛？
development | method/screen-with-false-discovery-control
Does a five-percent FDR mean this individual result is ninety-five percent credible?
错误发现率目标为 5%，能理解成每个入围结果有 95% 把握吗？
development | method/screen-with-false-discovery-control
Can I apply BH when my factor tests are dependent?
因子检验之间可能相关，BH 还适用吗？
development | method/deflate-a-selected-sharpe
The champion has the highest risk-adjusted return across many runs. How much is selection?
多轮回测只挑夏普最高的方案，怎样估算选优本身的影响？
development | method/deflate-a-selected-sharpe
Which trial information do I need for a backtest-overfitting adjustment?
想校正回测过拟合，至少需要保留哪些试验信息？
development | method/validate-forward-with-purged-labels
How do I split a model when the training labels run into the test dates?
训练标签的收益区间延伸到验证期，应该怎么切分？
development | method/validate-forward-with-purged-labels
Can I fit a scaler once before rolling through historical forecasts?
做历史滚动验证时，可以先在全样本上标准化吗？
development | method/validate-forward-with-purged-labels
What should I remove from the last few training sessions before each evaluation?
每段验证前，应从训练尾部剔除怎样的记录？
development | model/forecasting-volatility
Does a fitted variance process really improve on the simple exponentially weighted forecast?
拟合条件方差模型，相对指数加权的朴素方法有实际改善吗？
development | model/forecasting-volatility
Which loss should I score when squared returns are a noisy volatility proxy?
用日收益平方代理波动，模型比较采用哪类损失更合适？
development | method/score-forecast-intervals
My prediction bands contain most outcomes, but they are very wide. Are they any good?
预测区间命中率很高，但区间很宽，这算预测得好吗？
development | method/score-forecast-intervals
Why are forecast misses concentrated in the same few weeks?
区间未命中总集中在几周，评价时怎么处理？
development | method/score-forecast-intervals
Can I score ranges that were issued only on volatile days?
只在波动大的时候才发布区间，覆盖率还能直接比较吗？
development | method/test-for-a-stable-price-spread
These two stocks move together. Does their relative price tend to return to an equilibrium?
两只股票经常同涨同跌，它们的相对价格会回到均衡吗？
development | method/test-for-a-stable-price-spread
What critical values apply to a unit-root check on fitted pair residuals?
检验配对回归的残差单位根，临界值应怎样选？
development | method/define-the-event-counterfactual
How much of the move around an announcement is unusual after market movements?
剔除市场波动后，公告附近还有多大的异常收益？
development | method/define-the-event-counterfactual
Which unaffected companies make a fair comparison for the disclosure?
应选哪些未受事件影响的公司来做对照？
development | method/define-the-event-counterfactual
A release arrived after the bell. Where should the response window start?
消息在收盘后公开，事件窗应该从哪一段开始？
development | trap/a-chosen-start
Can I say the rule works differently in high- and low-volatility markets?
如何判断策略在高低波动时期的表现确有差异？
development | trap/a-chosen-start
Does a breakpoint estimated using all years support live switching?
用全样本估出的断点，能否证明当时可实时切换仓位？
development | method/read-co-movement-in-a-crisis
How much did these holdings lose together on bad market days?
市场最差的那些天，这些持仓共同亏了多少？
development | method/read-co-movement-in-a-crisis
Could rising correlations just reflect higher volatility in the stress sample?
压力期相关系数升高，会不会仅仅因为波动变大？
development | method/read-co-movement-in-a-crisis
How reliable is a downside estimate based on one crash?
下行估计只有一次危机样本，是否可信？
development | method/try-a-negative-control
What outcome should stay quiet if the signal has the proposed mechanism?
如果假设的作用机制成立，哪个结果原则上不会受影响？
development | method/try-a-negative-control
Could made-up disclosure dates produce a similar result?
换成无真实披露的对照日期，还会看到相近效应吗？
development | trap/hidden-bets
How much of my strategy's performance is market, size or style exposure?
策略的业绩有多少可由市场、规模或风格敞口解释？
development | trap/hidden-bets
How do I test the remaining intercept after accounting for common risks?
控制共同风险后，怎样检验剩下的回归截距？
development | trap/hidden-bets
What happens to the residual if I change the factor set?
换一组合乎经济逻辑的因子，剩余收益会改变吗？
development | method/test-the-added-input
Does this new feature add anything beyond the strong baseline inputs?
新特征的预测力相比最强基线变量有没有增量？
development | method/test-the-added-input
If I turn a predictor off, should I refit both model versions?
做特征消融时，基准和新版本是否都应重新拟合？
development | method/read-the-interval-against-a-margin
The result is statistically significant but only a few basis points. Is it meaningful?
虽然统计显著，但只有几个基点，实务上值得在意吗？
development | method/read-the-interval-against-a-margin
What would it take to say two models are practically equivalent?
满足什么条件，才能说两个方案在实务上等效？
development | method/read-the-interval-against-a-margin
The confidence interval spans a loss and a large gain. How should I report this?
区间同时包含亏损和可观超额，该怎样写结论？
development | method/reconcile-mean-lead-with-wealth
My strategy won on the average day yet ended with less money. How can that happen?
策略平均每天占优，为什么最后的钱反而少？
development | method/reconcile-mean-lead-with-wealth
Should I average return differences or compound each portfolio's series?
应对每日收益差取均值，还是分别计算组合复利？
development | method/record-a-reproducible-result
Which identifiers let another reader rerun exactly what the report used?
另一个人要重做这次分析，应提供哪些精确标识？
development | method/record-a-reproducible-result
How should I save the dataset vintage and the cutoff behind a conclusion?
需要怎样记录结论依赖的数据版本与信息截点？
development | method/record-a-reproducible-result
What does the record need if a random seed can move the answer?
运行结果受随机种子影响时，复现记录应记什么？
development | trap/best-of-many method/freeze-the-research-plan
What should I retain when a backtest fails or is abandoned?
回测运行失败或提前放弃时，要保留哪些记录？
development | trap/best-of-many method/freeze-the-research-plan
How do I label a variant I considered but never ran?
考虑过但没有执行的参数版本，台账怎样标记？
held | method/freeze-the-research-plan
How many looks at the reserved data can I take?
留出的验证期计划查看几次才合适？
held | method/freeze-the-research-plan
Decide in advance what evidence would make me drop this idea.
帮我先定下在哪些情况下停止这个研究。
held | data/an-index-list-has-dates trap/only-the-survivors
A symbol changed twice in the sample. Which identifier belongs in the join?
样本中一只证券改了两次代码，连接键应当用什么？
held | data/an-index-list-has-dates trap/only-the-survivors
Can quarter-end holdings establish who was eligible between reports?
只有季末披露，能确认季度内每天的入选资格吗？
held | data/an-index-list-has-dates trap/only-the-survivors
Show how the result changes if terminal returns are missing.
帮我列出退市终值缺失时，结论会受多大影响。
held | trap/looking-ahead filing/public-after-the-close data/restated-figures
A correction came later. Can I use it for an earlier signal?
随后更正的数字能否用于更正之前的信号？
held | trap/looking-ahead filing/public-after-the-close data/restated-figures
Show me how to handle filings with a date and no time.
没有具体公开时刻的申报记录，历史连接应怎么做？
held | data/raw-prices-and-actions data/a-price-level-then data/a-split-left-in
The chart halved overnight. Was that a loss or an action?
隔夜股价减半，是股东亏损还是发生了拆股？
held | data/raw-prices-and-actions data/a-price-level-then data/a-split-left-in
Why did my old eligibility results change after a dividend?
后来的派息为什么会改变以前的筛选结果？
held | data/raw-prices-and-actions data/a-price-level-then data/a-split-left-in
Which price series should I use for simulated fills?
模拟成交应使用哪种口径的价格？
held | method/audit-the-comparable-sample
Report how many stress dates the two strategies actually share.
把两套方案实际重合的压力期日期和数量列出来。
held | method/audit-the-comparable-sample
How do I separate a halt from a feed outage?
怎样区分停牌没有报价和数据源故障？
held | trap/the-wrong-benchmark
My two series use different dividends and execution times. Can I compare their leads?
两组序列分红与成交时点口径不同，超额还可比吗？
held | trap/the-wrong-benchmark
Which comparator separates stock selection from the universe effect?
哪种对照能把选股和股票池本身的影响区分开？
held | trap/the-wrong-benchmark
Show me what equal weighting itself contributes to our comparison.
帮我了解等权基准自身带来了哪些敞口。
held | method/read-factor-groups
What should I inspect when most observations have the same rank?
大量证券得分并列时，分组结果该看什么？
held | method/read-factor-groups
Compare the long leg with the whole eligible universe.
单看多头组，它相对全部当时可选证券表现如何？
held | model/trading-costs
Why did target weights stay equal while the strategy traded?
每期目标都等权，为什么仍会发生成交？
held | model/trading-costs
Should flows and in-kind transfers count toward the reported measure?
申赎资金与实物划转是否应计入换手？
held | model/trading-costs
Reconcile the weight changes with actual notionals before applying fees.
算费率前，先核对权重变化是否对应实际成交金额。
held | model/trading-costs
Are the inputs to this fee model charged per side or per round trip?
这里的交易费用输入是单边还是一次往返？
held | model/trading-costs
Put the gross and net returns side by side for several realistic rates.
请按几档合理费率并列给出毛收益和净收益。
held | method/estimate-capacity-with-scenarios
At what capital size does estimated market impact erase the lead?
资金规模达到什么水平时，预估冲击会吞掉超额收益？
held | method/estimate-capacity-with-scenarios
Is average daily volume enough to justify a fill assumption?
只有平均日成交额，能否据此认定订单都能成交？
held | method/estimate-capacity-with-scenarios
Stress the deployment size under thinner volume and wider spreads.
用缩量和价差扩大的两档情况重估可承载规模。
held | method/choose-a-t-test-or-resampling
The spread has a few enormous days. Which uncertainty estimate fits?
收益差受少数巨大波动日影响，误差该怎样估计？
held | method/choose-a-t-test-or-resampling
Check whether the conclusion changes when the resampling blocks are longer.
用更长区块重抽样时，试验结论是否发生变化？
held | trap/overlapping-returns
What lag span makes sense when outcomes share sessions?
收益窗口共用交易日时，HAC 的滞后范围该如何选？
held | trap/overlapping-returns
Could the answer change if I sample only disjoint windows?
改用无交叠的持有期，结论可能变化多大？
held | trap/overlapping-returns
Why are thousands of rolling monthly observations less convincing than they look?
上千条滚动月收益，为什么不能看作上千个独立观测？
held | trap/too-short-a-span
Does adding old markets increase the precision that matters?
把很早的制度时期纳入样本，真的会让当前问题更容易判断吗？
held | trap/too-short-a-span
The result is insignificant. Could the study just lack power?
未达到显著水平，会不会只是检验功效不足？
held | method/control-family-wise-error
How is Holm different from using the same divided threshold for each test?
Holm 逐步调整与每项统一除以检验数有何区别？
held | method/control-family-wise-error
Do abandoned comparisons belong in the count?
筛选中淘汰的比较需要计入总次数吗？
held | method/control-family-wise-error
Which tests are in the same family if any can trigger the same decision?
只要一项显著就会推进同一个决策，这些检验是否同属一族？
held | method/screen-with-false-discovery-control
How should I treat the stronger dependence case without overstating discovery rates?
依赖关系较复杂时，怎样避免对筛选准确率过度承诺？
held | method/screen-with-false-discovery-control
What should follow a batch screening before a candidate is accepted?
批量筛选结果出来后，入围项还要怎样确认？
held | method/deflate-a-selected-sharpe
How do skew and heavy tails affect the assessment of the winning ratio?
收益偏度和厚尾会怎样影响对胜出夏普的判断？
held | method/deflate-a-selected-sharpe
My variants are almost identical. Can I count each as an independent try?
参数版本十分接近，能把每个都算成一次独立试验吗？
held | method/deflate-a-selected-sharpe
The failures were never saved. How much confidence can I put in the chosen Sharpe?
失败运行没有留档，胜出的夏普应当如何解读？
held | method/validate-forward-with-purged-labels
Does a split with future training rows represent what could have run live?
用验证期之后的数据训练，还能称为当时可运行的回放吗？
held | method/validate-forward-with-purged-labels
I changed the parameters after each validation. Which data still qualifies as untouched?
每次看完验证都调参，还有哪些数据可算真正留出？
held | model/forecasting-volatility
How do I compare two volatility models on the same future horizon?
两种波动模型如何在同一期限和同一批样本外日期上比较？
held | model/forecasting-volatility
A complex model fits the sample well. Is that enough to keep it?
复杂模型在训练期拟合更好，是否足以选用？
held | model/forecasting-volatility
Does a lower variance forecasting loss tell me the direction of the move?
波动预测损失较低，能判断下一期的涨跌方向吗？
held | method/score-forecast-intervals
How do I compare interval estimates with the same nominal probability?
两套区间标称概率一样，怎样判断哪套更有信息量？
held | method/score-forecast-intervals
Should overlapping monthly forecasts be treated as independent hits?
连续发布的月度区间彼此重叠，命中次数能独立计数吗？
held | method/test-for-a-stable-price-spread
How do I distinguish a shared trend from stable mean reversion?
怎样区分共同趋势与价差持续向均值回归？
held | method/test-for-a-stable-price-spread
The spread broke after a corporate event. How should I interpret the older test?
公司事件后价差关系改变，以前的检验还能说明什么？
held | method/test-for-a-stable-price-spread
Do I need a search adjustment after testing hundreds of pairs?
一共筛了几百对证券，最后保留的一对应怎样修正？
held | method/define-the-event-counterfactual
What if several firms report on the same day?
多家发行人在同一天披露，误差该如何处理？
held | method/define-the-event-counterfactual
How should I deal with another important announcement inside the event window?
事件窗内还有另一条重大消息，应如何判读主要事件？
held | trap/a-chosen-start
I split at the worst drawdown. Is that independent evidence?
在最大回撤当天切开样本，算独立证据吗？
held | trap/a-chosen-start
How much support is there if one market state appeared only twice?
某种市场状态只出现过两次，证据能支持多强的结论？
held | trap/a-chosen-start
What state indicator was actually available at each decision?
每个历史决策时点，实际可观测的是哪一种状态指标？
held | method/read-co-movement-in-a-crisis
How do I compare stress results when the two markets trade at different hours?
两边开收盘时间不同，怎样比较共同下跌？
held | method/read-co-movement-in-a-crisis
What would let me distinguish common shocks from contagion?
怎样区分资产同时遭受共同冲击与风险真的互相传染？
held | method/try-a-negative-control
How can the placebo keep the original patterns across dates and issuers?
安慰剂检验怎样保留原数据的时间和发行人相关结构？
held | method/try-a-negative-control
The control shows a similar effect. Which assumptions should I revisit?
对照上也出现同样的效应，应先复核哪些假设？
held | method/try-a-negative-control
Does a quiet placebo remove every alternative explanation?
安慰剂未检出效应，能排除所有其他解释吗？
held | trap/hidden-bets
Which frequencies and currencies should be aligned before the regression?
因子回归前，应怎样统一频率、日期和计价币种？
held | trap/hidden-bets
Does a positive residual show stock-selection skill?
回归残余收益为正，是否就代表有选股能力？
held | method/test-the-added-input
How do I compare two fits without giving one more tuning opportunities?
两套模型怎样控制调参机会相同再比较？
held | method/test-the-added-input
What if a similar feature was already in the baseline?
若基线里已有近似特征，单项撤掉后没有变化该怎么解释？
held | method/test-the-added-input
Can I attribute a better result when the data and signal changed together?
改信号的同时也改了输入数据，还能说提振来自新信号吗？
held | method/read-the-interval-against-a-margin
How do I choose the smallest difference worth caring about before seeing the data?
看数据以前，如何确定多大的差异才有经济意义？
held | method/read-the-interval-against-a-margin
Does failing to reject zero establish that the effect is negligible?
没有拒绝零差异，能否断言效应小到可以忽略？
held | method/reconcile-mean-lead-with-wealth
How can I show both the significance test and the owner's ending value?
怎样在报告中同时展示显著性检验和持有人的最终收益？
held | method/reconcile-mean-lead-with-wealth
Which costs and cash flows belong in the growth calculation?
计算财富增长时，应纳入哪些现金流与交易成本？
held | method/reconcile-mean-lead-with-wealth
Is an annual rate useful for a backtest that lasted only a few weeks?
回测只有几个星期，给出年化收益有多大意义？
held | method/record-a-reproducible-result
Can I link to the latest artifact if I used an earlier snapshot?
实际用了旧快照，报告链接可以写成最新版本吗？
held | method/record-a-reproducible-result
A teammate reproduced my run. Have we independently validated the claim?
同事复算出一样的结果，就能算是独立验证了吗？
held | trap/best-of-many method/freeze-the-research-plan
Which old attempt does this change descend from and what actually changed?
这次版本从哪一个试验改来，具体只动了什么？
held | trap/best-of-many method/freeze-the-research-plan
I know only the winners from an earlier search. What can I claim about the search size?
早期只留下胜出的几个方案，还能认定一共试了多少次吗？
held | trap/best-of-many method/freeze-the-research-plan
How can the next researcher see an honest history of candidate choices?
怎样让接手的人看到真实的试验选择过程和淘汰原因？
"""  # noqa: RUF001
"""Development or held-out partition, expected entries, and the same question in both languages."""


PRODUCT = """\
what-it-does | what can this thing actually do
what-it-does | Does AlphaLattice place trades for me?
what-it-does | Does it work with Codex or only Claude Code?
what-it-does | can it pull live intraday prices or only daily?
what-it-does | What's the limit of what it can do? like can it do options or crypto
what-it-does | Does this work on Linux too or just mac
privacy | does anything get uploaded when I run a backtest
privacy | Can I turn off the internet completely and still use it?
privacy | Does it keep logs of what I search for
privacy | what gets sent back to your servers, if anything
privacy | is my portfolio visible to anyone else
privacy | Does the agent app see my research data or just the tool outputs?
install | how do I install this on windows 11
install | install on mac with homebrew?
install | How do I uninstall it completely
install | stop the server, how
install | Can I install it into Codex instead of Claude Code
install | Install fails on Linux with a python error, what now
getting-started | where do I start
getting-started | what should I type first
getting-started | What happens the first time I run it
getting-started | What can the agent do for me without asking
getting-started | walk me through a normal trading day with this
getting-started | hi, new here, what do i say to it
upgrading | how do I update to the newest version
upgrading | Will my old research be lost after upgrading?
upgrading | can I go back to the previous version if the new one breaks
upgrading | Upgrading broke my workbench page, help
upgrading | Do I need to reinstall everything for the update?
upgrading | what changed between versions when I upgrade
data-and-care | Where does AlphaLattice store my files?
data-and-care | how do i back up my data
data-and-care | Moving my data to a new laptop, how?
data-and-care | how much disk space does the price data take
data-and-care | how to clean up old cache files
data-and-care | How do I refresh the price data to today's close
third-party-and-data | where does the price data come from
third-party-and-data | Do I need to pay for the SEC filings or are they free?
third-party-and-data | How much does this cost per month
release-notes | what's new in this version
release-notes | What changed in the latest release?
release-notes | release notes please
plugins | How do I add my own data source to AlphaLattice?
plugins | Can I write my own factor and plug it in
plugins | why was my plugin rejected
methods | How does it avoid overfitting in backtests?
methods | how is a backtest judged, what counts as a good result
methods | is the backtest result trustworthy, how do you check it
what-it-does | 这个能干嘛
what-it-does | 你们这个软件能自动下单吗
what-it-does | 只能看美股日线数据吗，有没有分钟级的
what-it-does | 能不能在 Codex 里用，还是只支持 Claude Code
what-it-does | 支持期权和加密货币吗
what-it-does | 这东西到底能做到什么程度，有什么做不了的
privacy | 跑回测的时候数据会不会传到外面去
privacy | 能不能断网用，完全离线可以吗
privacy | 会不会记录我用了什么功能、问了什么问题
privacy | 除了我的电脑，还有哪些地方会收到我的数据
privacy | 我的持仓别人能看到吗
privacy | 你们收集我的使用数据吗
install | Windows 上怎么装
install | mac 能装吗，用 brew 怎么装
install | 怎么卸载干净
install | 装完怎么停掉服务
install | 在 Codex 里怎么装，跟 Claude Code 一样吗
install | 安装报错了，python 版本不对怎么办
getting-started | 第一次用该说什么
getting-started | 刚装好，接下来干啥
getting-started | 第一次运行会发生什么
getting-started | agent 能帮我做哪些事，会不会乱动我文件
getting-started | 一个正常的交易日是怎么用的
getting-started | 小白求教，怎么开始
upgrading | 新版本怎么升级
upgrading | 升级之后我以前的研究还在吗
upgrading | 新版本有问题能退回旧版本吗
upgrading | 升级完 Workbench 页面打不开了
upgrading | 更新要不要重新装一遍
upgrading | 升级会不会改掉我的设置
data-and-care | 数据文件存在哪个文件夹
data-and-care | 怎么备份，备份哪些东西
data-and-care | 换电脑了，数据怎么迁移过去
data-and-care | 占多少硬盘空间，磁盘快满了怎么办
data-and-care | 缓存能不能删，删了会怎样
data-and-care | 价格数据怎么更新到最新
third-party-and-data | 股价数据是从哪来的
third-party-and-data | SEC 的财报要花钱买吗
third-party-and-data | 用这个要花钱吗，一个月多少钱
release-notes | 这个版本有什么新东西
release-notes | 最新版更新了啥
release-notes | 更新日志在哪看
plugins | 我想加自己的数据源，怎么弄
plugins | 能不能自己写个因子插进去
plugins | 插件为什么被拒绝了
methods | 回测结果怎么判断好不好
methods | 你们怎么防止过拟合的
methods | 回测结果是怎么验证的，会不会自欺欺人
"""  # noqa: RUF001
"""What a newcomer asks of the product, half of it in Chinese, each after the page that answers it.
Its writer saw no page and no sentence the search reads."""


FRONT = [
    asked
    for page in ("README.md", "README.zh-CN.md")
    for asked in re.findall(
        r"^```text\n(.*(?:biggest gainers|a factor:|涨得最多的股票|一个因子).*)\n```$",
        (Path(__file__).parents[3] / page).read_text("utf-8"),
        re.MULTILINE,
    )
]


def _line(sentence: str, *before: str) -> int:
    return cli.main(
        [*before, "search", "docs", sentence], serve=lambda _line: pytest.fail("it started a Host")
    )


@pytest.fixture
def no_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALPHALATTICE_MODEL_STORE", str(tmp_path / "models"))


class _Meaning:
    """An encoder to which a text means the kinds its words are of."""

    kinds = ("cheap inexpensive bargain", "calm quiet still", "cap limit")

    def embed_query(self, text: str) -> np.ndarray:
        words = set(re.findall(r"[a-z]+", text))
        return np.array([len(words & set(kind.split())) + 0.01 for kind in self.kinds])

    def embed_passages(self, texts: Sequence[str]) -> np.ndarray:
        return np.array([self.embed_query(one) for one in texts]).reshape(-1, len(self.kinds))


RESEARCH_ROUTES = {
    "analyze table": [
        ("Which stocks fell out of this comparison?", "比较时哪些股票缺失了\uff1f"),
        (
            "Make a factor: how far a price stands above its lowest close in two years."
            " Do high scores go on to earn more?",
            "做一个因子\uff1a现价高出两年内最低收盘价多少\uff0c得分高的股票后来收益更高吗\uff1f",
        ),
        (
            "Which industry fills most of the highest score group?",
            "得分最高的一组主要来自哪个行业\uff1f",
        ),
        (
            "Which of these five banks tends to move first?",
            "这五家银行里\uff0c哪一家的走势通常领先\uff1f",
        ),
    ],
    "analyze look": [("Is Nvidia more volatile than usual?", "英伟达最近的波动比平时大吗\uff1f")],
    "portfolio risk": [
        (
            "How many different risks am I really taking in this book?",
            "现在的持仓风险集中在几个方向\uff1f",
        ),
    ],
}


@pytest.mark.proves("local_application.a_sentence_finds_its_command")
@pytest.mark.parametrize(
    ("store", "least"),
    [
        pytest.param("the run's", {"words and meaning": 95, "words alone": 85}, id="as-installed"),
        pytest.param("none", {"words alone": 85}, id="words-alone"),
    ],
)
def test_the_right_family_is_among_the_first_three(
    store: str, least: dict[str, int], request: pytest.FixtureRequest
) -> None:
    """Of a hundred sentences by a writer who saw none of those searched, ninety-five find a right
    family among the first three, and eighty-five where no model is installed, each in its room. A
    sentence for a step has the family of the command that does the whole beside the step's own."""
    if store == "none":
        request.getfixturevalue("no_model")
        # Pages, then tasks: each part of what is said is near by its own meaning, no word shared.
        said = [["cheap."], ["calm."], ["a cap."], ["still."], ["a bargain."]]
        meant = Passages(["prices"], _Meaning()).beside(said, ["read alone"], ["other"])
        for asked, page, task in (("inexpensive a", 1, 5), ("quiet a", 2, 4)):
            for places, found in ((range(1, 3), page), (range(3, 6), task)):
                near = meant._nearer(asked, places)
                assert max(near, key=near.__getitem__) == found
        for command, pairs in RESEARCH_ROUTES.items():
            for pair in pairs:
                for language, sentence in zip(("en", "zh"), pair, strict=True):
                    told = search_docs.answer(sentence, cli.needs)
                    commands = [row for one in told["found"] for row in one.get("commands", ())]
                    assert commands and commands[0]["command"] == f"alphalattice {command}", (
                        sentence,
                        commands,
                    )
                    card = command_cards.command_card(command, language=language)
                    assert card is not None and commands[0]["does"] == card["does"]
                    calls = [
                        {
                            part: said
                            for part, said in one.get("example", {}).items()
                            if part != "line"
                        }
                        for one in (commands[0], card)
                    ]
                    assert calls[0] == calls[1], command  # the card's own, filled for nobody

    exam = [line.split(" | ") for line in EXAM.splitlines()]
    assert (len(exam), len(FRONT)) == (100, 4)
    missed, ways = [], set()
    for families, asked in exam:
        told = search_docs.answer(asked, cli.needs)
        ways.add(told["searched_by"])
        assert len(json.dumps(told, ensure_ascii=False).encode()) <= WHOLE
        assert "page" not in (told["found"] or [{}])[0], asked
        if not {*families.split()} & {entry.get("family") for entry in told["found"]}:
            missed.append(asked)
    (way,) = ways
    assert len(exam) - len(missed) >= least[way], missed
    # The front pages' own research questions, word for word: none ends in knowledge alone.
    for asked in FRONT:
        told = search_docs.answer(asked, cli.needs)
        named = {one.get("family") for one in told["found"]} | {*told.get("more", ())}
        assert {"analyze", "study", "feature"} & named, asked


@pytest.mark.proves("local_application.a_task_leads_to_its_command_as_agents_say_it")
@pytest.mark.parametrize("store", ["the run's", "none"])
def test_one_name_asked_about_is_not_led_to_a_comparison(
    store: str, request: pytest.FixtureRequest
) -> None:
    """A comparison takes two names or more: what one stock has done is its own command's, by the
    commands told and by each call a method's answer carries."""
    if store == "none":
        request.getfixturevalue("no_model")
    for asked in (
        "What is the maximum drawdown of AAPL this year?",
        "maximum drawdown TSLA",
        "SPY total return since 2020",
        "\u82f1\u4f1f\u8fbe\u4eca\u5e74\u4ee5\u6765\u7684\u6700\u5927\u56de\u64a4",
    ):
        found = search_docs.answer(asked, cli.needs)["found"]
        told = [row["command"] for one in found for row in one.get("commands", ())]
        called = [
            use["command"] for one in found for use in one.get("given_by", ()) if "example" in use
        ]
        assert told[:1] == ["alphalattice analyze look"], (asked, told)
        assert "alphalattice analyze compare" not in called, asked


AGENTS_ASKED = Path(__file__).with_name("agents_asked.tsv")
"""What agents put to the search while they worked: whether the ranking was `tried` on it or it was
`kept` apart until that was done, what answers it and the sentence, word for word. The `own` are
questions about a number a company counts in its own way, which no table here holds."""


@pytest.mark.proves("local_application.a_task_leads_to_its_command_as_agents_say_it")
@pytest.mark.parametrize("store", ["the run's", "none"])
def test_what_an_agent_wrote_for_a_task_finds_its_command(
    store: str, request: pytest.FixtureRequest
) -> None:
    """Of 150 sentences 85 in a hundred are told what does the task, or the whole of it, and 75 are
    told it first, in the half tried on and in the half kept apart, with the model or by words
    alone; a command's bare name is answered by it alone."""
    if store == "none":
        request.getfixturevalue("no_model")

    def told(sentence: str) -> list[list[str]]:
        return [
            [row["command"].removeprefix("alphalattice ") for row in one.get("commands", ())]
            or [f"refusal:{one['refusal']}" if "refusal" in one else next(iter(one))]
            for one in search_docs.answer(sentence, cli.needs)["found"]
        ]

    def meets(wanted: list[str], names: list[str]) -> bool:
        return any(f"{name} ".startswith(f"{one} ") for one in wanted for name in names)

    count = dict.fromkeys(("tried", "kept", "own"), (0, 0, 0))
    from alphalattice.interface.local_application.cli_profile import RETIRED_COMMANDS

    for line in AGENTS_ASKED.read_text(encoding="utf-8").splitlines():
        half, wants, sentence = line.split("\t")
        if sentence.removeprefix("alphalattice ") in RETIRED_COMMANDS:
            continue  # retired exact-name probes are covered by the command refusal cases
        found = told(sentence)
        wanted = [name for one in wants.split(",") for name in (one, search_docs.whole_of(one))]
        if sentence.removeprefix("alphalattice ") in tool_lines.names():
            assert found == [[sentence.removeprefix("alphalattice ")]]
            continue
        shown = any(meets(wanted, one) for one in found)
        first = any(meets(wanted, one[:1]) for one in found[:1])
        count[half] = tuple(map(sum, zip(count[half], (1, shown, first), strict=True)))
    assert [whole for whole, _, _ in count.values()] == [70, 80, 13]
    for whole, shown, first in count.values():
        assert shown >= 0.85 * whole and first >= 0.75 * whole, count


@pytest.mark.proves("local_application.a_task_leads_to_its_command_as_agents_say_it")
@pytest.mark.parametrize("store", ["the run's", "none"])
def test_a_second_strategy_beside_the_first_is_found_and_never_led_to_a_stop(
    store: str, request: pytest.FixtureRequest
) -> None:
    """As a person and an agent said it: the start leads, though what should not stop is named."""
    if store == "none":
        request.getfixturevalue("no_model")
    for asked in (
        "\u628a\u521a\u624d\u90a3\u4e2a\u6700\u7a33 30 \u53ea\u7684\u7b56\u7565"
        "\u4e5f\u7528\u8d77\u6765\uff0c\u548c\u73b0\u5728\u7684\u4e00\u8d77\u8dd1\u3002",
        "\u518d\u52a0\u4e00\u4e2a\u7b56\u7565\uff0c\u539f\u6765\u90a3\u4e2a\u522b\u505c",
        "\u4e24\u4e2a\u7b56\u7565\u4e00\u8d77\u8dd1",
        "install a second strategy alongside the running drafted strategy without deactivating it",
        "Add a second strategy without stopping the first",
        "Can I have two strategies running at once?",
    ):
        first = search_docs.answer(asked, cli.needs)["found"][0]["commands"][0]["command"]
        assert first == "alphalattice strategy deploy", asked


@pytest.mark.proves("local_application.a_question_finds_what_is_known")
@pytest.mark.parametrize("store", ["the run's", "none"])
def test_a_research_question_finds_its_entry(store: str, request: pytest.FixtureRequest) -> None:
    """Each of twenty questions finds the entry that answers it, as the nearest one or by name
    among the next two, with the installed model or by words alone, as the server sends its
    answer and as the command line prints it."""

    def printed(body: dict[str, Any]) -> int:
        return len(json.dumps({"data": body, "timing": "x" * 200}))

    if store == "none":
        request.getfixturevalue("no_model")

    guide = search_docs.answer("What is the chance-score formula?", cli.needs)["found"][0]
    assert guide["method"] == "chance-score"
    assert guide["library_reference"]["kind"] == "guide"
    assert guide["library_reference"]["address"].startswith("https://scikit-learn.org/")
    assert guide["library_reference"]["excerpt"]

    api = search_docs.answer("What does scipy.stats.spearmanr measure?", cli.needs)["found"][0]
    assert api["method"] == "rank-correlation"
    assert api["assumes"]
    assert api["needs"] == method_told("rank-correlation")["needs"]
    assert api["library_reference"]["kind"] == "installed_api"
    assert api["library_reference"]["name"] == "scipy.stats.spearmanr"
    assert api["library_reference"]["excerpt"]

    asked = "When does cross-sectional residualization using numpy.linalg.lstsq fail?"
    shared = search_docs.answer(asked, cli.needs)["found"][0]
    assert shared["method"] == "cross-section-residual"
    assert shared["library_reference"]["name"] == "numpy.linalg.lstsq"
    assert shared["library_reference"]["excerpt"]
    declared = method_told("cross-section-residual")
    assert declared["fails"].keys() == {"when", "seen", "then"} and all(declared["fails"].values())
    assert (shared["fails"], shared["needs"]) == (declared["fails"], declared["needs"])

    def read(asked: str) -> list[list[dict[str, Any]]]:
        return [
            [row for row in told["found"] if {"knowledge", "method"} & {*row}]
            for told in (
                search_docs.answer(asked, cli.needs),
                search_docs.answer(asked, cli.needs, sent=printed),
            )
        ]

    def names(rows: list[dict[str, Any]]) -> set[str]:
        return {name for row in rows for name in (row.get("knowledge"), *row.get("also", ()))}

    questions = [line.split(" | ") for line in ASKED.splitlines()]
    assert len(questions) == 20
    for _, asked in questions:
        assert "page" not in search_docs.answer(asked, cli.needs)["found"][0], asked
    misses = [
        asked for name, asked in questions if any(name not in names(rows) for rows in read(asked))
    ]
    assert misses == []

    methods = list(batched(METHOD_EXAM.splitlines(), 3, strict=True))
    assert len(methods) == 150
    assert sum(label.startswith("held | ") for label, *_ in methods) == 75
    scores = {
        (partition, language): []
        for partition in ("development", "held")
        for language in ("en", "zh")
    }
    entries = search_docs.known_entries().keys()
    for label, english, chinese in methods:
        partition, names_expected = label.split(" | ")
        expected = set(names_expected.split())
        assert expected <= entries
        if len(expected) != 1 or not names_expected.startswith("method/"):
            continue
        for language, asked in (("en", english), ("zh", chinese)):
            found = [names(rows) for rows in read(asked)]
            scores[partition, language].append(all(expected & one for one in found))
    for cohort, hits in scores.items():
        assert hits and sum(hits) * 2 >= len(hits), (cohort, sum(hits), len(hits))

    for asked, name in (
        (
            "When should I use a paired t test or a block bootstrap for matched daily returns?",
            "method/choose-a-t-test-or-resampling",
        ),
        (
            "因子检验存在相关性\uff0c应怎样控制错误发现率\uff1f",
            "method/screen-with-false-discovery-control",
        ),
        (
            "How do I select the event window and estimation window for an earnings disclosure?",
            "method/define-the-event-counterfactual",
        ),
        (
            "差异不显著时\uff0c能否按事先设定的等效界值认定等效\uff1f",
            "method/read-the-interval-against-a-margin",
        ),
        (
            "Could I detect a spurious signal with a placebo event or a negative control?",
            "method/try-a-negative-control",
        ),
    ):
        for rows in read(asked):
            assert rows and rows[0].get("knowledge") == name, (asked, names(rows))
            assert all(rows[0].get(part) for part in ("instead", "fails", "against", "sources")), (
                asked
            )


RULES_ASKED = Path(__file__).with_name("rules_asked.tsv")
"""One question of each rule that left the agent's guide, by a writer who saw the rules and no page:
the sections or the commands that tell it, and the sentence."""


@pytest.mark.proves("local_application.a_question_about_the_product_finds_its_page")
@pytest.mark.parametrize(
    ("store", "least"),
    [
        pytest.param("the run's", {"words and meaning": 92, "words alone": 94}, id="as-installed"),
        pytest.param("none", {"words alone": 94}, id="words-alone"),
    ],
)
def test_a_question_about_the_product_is_told_its_page(
    store: str, least: dict[str, int], request: pytest.FixtureRequest
) -> None:
    """The page that answers a newcomer's question is told in no fewer of the 96 than before: the
    ranking was tried on them, so these are floors against a regression, no measure of others."""
    if store == "none":
        request.getfixturevalue("no_model")
    exam = [line.split(" | ", 1) for line in PRODUCT.splitlines()]
    assert len(exam) == 96
    missed, first, ways = [], 0, set()
    for page, asked in exam:
        told = search_docs.answer(asked, cli.needs)
        ways.add(told["searched_by"])
        whole = "question" in told["found"][0]  # has the room to be told in full
        room = WHOLE + whole * (search_docs.SETTLES_BYTES - search_docs.ANSWER_BYTES)
        assert len(json.dumps(told, ensure_ascii=False).encode()) <= room
        at = [f"/{page}/" in one.get("address", "") for one in told["found"]]
        first += at[:1] == [True]
        if not any(at):
            missed.append(asked)
    (way,) = ways
    assert len(exam) - len(missed) >= least[way], missed
    assert first >= least[way] - 5
    told = search_docs.answer("What does ALPHALATTICE_RETENTION_DAYS do?", cli.needs)["found"][0]
    assert "/docs/guide/handbook/" in told["address"] and "RETENTION_DAYS" in told["says"]
    # A rule that left the agent's guide is told among the three: of 199 questions, nine of ten.
    rules = [line.split("\t") for line in RULES_ASKED.read_text(encoding="utf-8").splitlines()]
    lost = []
    for places, asked in rules:
        three = search_docs.answer(asked, cli.needs)["found"][:3]
        lines = {one["command"] for each in three for one in each.get("commands", ())}
        named = {line.removeprefix("alphalattice ") for line in lines}
        if not (named | {each.get("address") for each in three}) & set(places.split(",")):
            lost.append(asked)
    assert len(rules) == 199 and len(lost) <= 24, lost


@pytest.mark.proves("local_application.a_lookup_takes_one_said_sentence")
@pytest.mark.parametrize(
    "asked",
    [
        pytest.param("", id="empty"),
        pytest.param("   ", id="blank"),
        pytest.param("x" * 513, id="too-long"),
    ],
)
def test_a_sentence_that_says_nothing_or_too_much_is_refused(
    asked: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """An empty sentence or one past 512 characters is refused with its admitted length."""
    with pytest.raises(SystemExit):
        _line(asked)
    answer = json.loads(capsys.readouterr().out)
    assert answer["failure_code"] == "local_client.usage_invalid"
    assert "1 to 512" in json.dumps(answer)


@pytest.mark.proves("local_application.a_lookup_adds_what_the_workspace_learned")
@pytest.mark.parametrize(
    "where",
    [
        pytest.param("served", id="served"),
        pytest.param("stopped", id="no-host"),
        pytest.param("nowhere", id="no-workspace"),
    ],
)
def test_a_line_adds_its_workspaces_lessons_and_starts_no_host(
    no_model: None,
    tmp_path: Path,
    fake_host: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    where: str,
) -> None:
    """A served workspace's own lessons follow the answer, each by its state; with no Host or no
    workspace the line answers the same without them, and none is started."""
    lessons = [{"lesson": f"成本 {n}", "state": "verified", "about": []} for n in range(3)]
    earlier = {"experience_id": "e0"}  # as a Host of an earlier release tells it
    first = {"lesson": "Not yet.", "state": "unverified", "about": []}
    hits = [
        earlier,
        {"experience_id": "e2", "lessons": [first, first]},
        {"experience_id": "e1", "lessons": lessons},
    ]
    fake_host.answer = {"status": "OK", "hits": hits}
    if where == "stopped":

        def absent(*_: Any, **__: Any) -> None:
            raise LocalResearchClientError("local_client.service_not_running")

        monkeypatch.setattr(client, "LocalResearchClient", absent)
    named = () if where == "nowhere" else ("--workspace", str(tmp_path))
    assert _line("what did we learn about costs", *named) == 0
    printed = capsys.readouterr().out
    answer = json.loads(printed)
    assert len(printed.encode()) <= WHOLE
    assert answer["outcome"] == "OK" and answer["data"]["found"]
    told = [{"lesson": f"成本 {n}", "state": "verified", "experience": "e1"} for n in (0, 1)]
    kept = told if where == "served" else None
    assert answer["data"].get("learned_here") == kept


@pytest.mark.proves("local_application.a_lookup_adds_what_the_workspace_learned")
def test_a_printed_line_fills_its_room_and_never_passes_it(
    no_model: None, tmp_path: Path, fake_host: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    """The longest lesson that is still told fills the line to exactly its room, counted with the
    longest elapsed time and the longest end of a line."""

    def line(size: int) -> tuple[bool, int]:
        lesson = {"lesson": "x" * size, "state": "verified"}
        fake_host.answer = {"hits": [{"experience_id": "e1", "lessons": [lesson]}]}
        assert _line("what did we learn about costs", "--workspace", str(tmp_path)) == 0
        printed = capsys.readouterr().out.rstrip("\n")
        took = json.loads(printed)["timing"]["elapsed_seconds"]
        longest = printed.replace(f'"elapsed_seconds": {took}', '"elapsed_seconds": 99999.999')
        return "learned_here" in json.loads(printed)["data"], len(f"{longest}\r\n".encode())

    told, left = 1, search_docs.ANSWER_BYTES
    while left - told > 1:
        middle = (told + left) // 2
        told, left = (middle, left) if line(middle)[0] else (told, middle)
    whole = search_docs.ANSWER_BYTES + len(json.dumps(search_docs.stands_here("en")))
    assert line(told) == (True, whole)
    assert line(left)[1] <= whole <= WHOLE


@pytest.mark.proves("local_application.a_sentence_finds_its_command")
@pytest.mark.parametrize("asked", ["first-use prepare", "first-use prepare --\u80a1\u7968"])
def test_the_longest_card_is_printed_within_the_room_of_a_bare_name(
    no_model: None, capsys: pytest.CaptureFixture[str], asked: str
) -> None:
    """The line counts its envelope, and gives up what cautions before any field."""
    assert _line(asked) == 0
    printed = capsys.readouterr().out
    assert search_docs.ANSWER_BYTES < len(printed.encode()) <= search_docs.NAMED_BYTES
    card = json.loads(printed)["data"]["found"][0]["commands"][0]
    assert card["needs"] and card["takes"] and card["example"]


class _Reached(BaseException):
    """The line's request was whole: its Host would have it now."""


@pytest.mark.proves("local_application.no_command_asks_for_more_than_lookup_names")
def test_no_command_asks_for_more_than_its_answer_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Each command's line, given exactly the inputs its answer names, reaches its Host or stops
    for another reason than an input; a command that asks for one more is named."""

    def reached(*_: Any, **__: Any) -> None:
        raise _Reached

    class Host:
        workspace, goal, timeout, workspace_purpose = tmp_path, None, 1.0, None

        def __init__(self, *_: Any, **__: Any) -> None: ...

        def __getattr__(self, _name: str) -> Any:
            return reached

    monkeypatch.setattr(client, "LocalResearchClient", Host)
    monkeypatch.setattr(example_host, "open_example", reached)  # it would stay open, in a browser
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", str(UUID(int=1)))
    monkeypatch.chdir(tmp_path)
    document = tmp_path / "document.json"
    document.write_text('{"operation": "STATUS"}', encoding="utf-8")
    offered = tmp_path / "answer.json"
    offered.write_text('{"next_requests": {"status": {"operation": "TASKS"}}}', encoding="utf-8")
    table = command_table()
    options = {flag(name): kinds for name, kinds in table["types"].items()}
    given = {
        "--action": "status",
        "--file": str(document),
        "--from": str(offered),
        "--dir": str(tmp_path / "new"),
        "--output": str(tmp_path / "output.json"),
        "--save-declaration": str(tmp_path / "declaration.yaml"),
        "--date": "2026-10-09",
        "<command>": "task show",
        "<name>": "my_idea",
    }
    values = {"array": "[]", "boolean": "true", "integer": "2", "number": "2", "object": "{}"}

    def value(need: str) -> str:
        kind = next((one for one in options.get(need, ()) if one in values), "")
        return given.get(need) or values.get(kind) or str(UUID(int=1))

    asked = {}
    for name, row in search_docs.commands(cli.needs).items():
        ways = [need.split(" or ") for need in row["needs"]]
        for way in range(max((len(one) for one in ways), default=1)):
            line = name.split()
            for one in ways:
                for need in one[min(way, len(one) - 1)].split():
                    line += value(need).split() if need[0] == "<" else [need, value(need)]
            with suppress(_Reached, SystemExit):
                cli.main(["--workspace", str(tmp_path), *line], serve=lambda _line: 0)
            printed = capsys.readouterr().out.strip()
            answer = json.loads(printed.splitlines()[-1]) if printed else {}
            if answer.get("outcome") == "INVALID_INPUT":
                asked[name] = (
                    answer["failure_code"],
                    answer.get("usage_error", {}).get("observed"),
                )
    # Two read what their input names, a model this folder has none of; no other stops at its input.
    assert asked.keys() == {"model check", "model scaffold"}, asked


@pytest.mark.proves("local_application.a_sentence_never_opens_an_example")
def test_the_name_of_an_example_or_a_graph_in_plain_words_is_searched(no_model: None) -> None:
    """Over every one: the reader is given what is near it, and never one of them opened for it."""
    names = (*search_docs.shapes(), *search_docs.graphs())
    assert len(names) == 26
    for name in names:
        asked = f"{name.replace('-', ' ').capitalize()}."
        told = search_docs.answer(asked, cli.needs)
        assert not [one for one in told["found"] if {"example", "graph"} & one.keys()], asked
        assert "searched_by" in told or told["found"][0].keys() & {"page", "commands"}, asked
    for asked in (
        "Is test-a-rule the one for my idea?",
        "The problem was broken down yesterday. Show NVDA's revenue.",
        "How do I take a problem like this apart?",
        "这类问题怎么拆解？",  # noqa: RUF001 - as people ask it
    ):  # and no words bring the library: its eight names stand beside every answer as a fact
        told = search_docs.answer(asked, cli.needs)
        assert "graphs" not in told and "graph" not in {key for one in told["found"] for key in one}
        assert [*told["task_graphs"]] == ["about", *search_docs.graphs()]


ABSENT = """\
economy | How fast did Portugal's economy grow in 2024?
industry | How many cars were registered in Norway last month?
rates | What does a ten-year German government bond yield?
commodity | Spot price of a barrel of Brent crude today
contract | How many days until the March copper futures contract expires?
index | At how many points did the Nikkei 225 close?
foreign | What revenue did Kweichow Moutai report for 2024?
text | Who signed Reddit's listing prospectus?
bars | Write a strategy on five-minute candles for Tesla
news | What price target do analysts have for Nike?
fund | What are the ten largest holdings of the QQQ fund?
economy | 去年西班牙的失业率是多少？
industry | 全国上个月新能源汽车销量多少辆？
rates | 十年期国债到期收益率现在多少？
contract | 沪铜三月合约的保证金比例是多少？
index | 上证指数昨天收于多少点？
foreign | 比亚迪去年的净利润是多少？
bars | 用十五分钟 K 线写一个突破策略
news | 分析师给特斯拉的目标价是多少？
here | How has Nike done this year?
here | What does Nike's 10-K say about its suppliers?
here | How much debt does Boeing carry?
here | Is my portfolio too risky?
here | Buy the twenty steadiest stocks each month and test it
here | Which did better, gold or bond funds?
here | 耐克今年涨了多少？
here | 波音的长期负债是多少？
here | 我的组合风险大吗？"""  # noqa: RUF001 - as people ask it


@pytest.mark.proves("local_application.a_question_for_what_is_not_here_is_told_so")
def test_a_question_for_what_is_not_built_in_is_told_so_first(no_model: None) -> None:
    """The kind it asks for with what comes nearest, in the first line of the answer; a question
    for what is here is told nothing of the kind."""
    told = []
    for line in ABSENT.splitlines():
        kind, _, asked = line.partition(" | ")
        kinds = search_docs.absent("zh" if asked[-1] > "z" or asked[0] > "z" else "en")
        said = search_docs.answer(asked, cli.needs).get("kind_asked")
        told.append((kind, next((name for name, one in kinds.items() if one.if_asked == said), "")))
    asked_for = [(kind, name) for kind, name in told if kind != "here"]
    assert (len(asked_for), sum(kind == name for kind, name in asked_for)) >= (19, 16)
    assert not [name for kind, name in told if kind == "here" and name]


DATA_ASK = search_docs.requests()["commands"]["data ask"]
FIGURES = """\
How much did Starbucks take in last fiscal year?
What was Netflix's net income in 2023?
How many shares does Costco have outstanding?
Has Pfizer's operating profit grown over the last three years?
How much debt does Boeing carry on its balance sheet?
What did Adobe spend on research and development last year?
Give me Caterpillar's gross profit by quarter for 2025.
What were Walmart's earnings per share in the latest quarter?
How much cash did Salesforce generate from operations in 2024?
Which paid more in dividends last year, Merck or AbbVie?
星巴克上个财年收入多少？
奈飞 2023 年净利润是多少？
波音账上有多少负债？
辉瑞近三年的营业利润有没有增长？
Adobe 去年研发花了多少钱？
卡特彼勒 2025 年每个季度的毛利分别是多少？
沃尔玛最近一季的每股收益是多少？
赛富时 2024 年经营现金流有多少？
好市多的总资产和股东权益各是多少？
默沙东去年回购了多少股票？"""  # noqa: RUF001 - as people ask it


@pytest.mark.proves("local_application.a_reported_figure_leads_to_the_command_that_reads_it")
def test_a_question_for_a_figure_a_company_reports_leads_to_its_command(no_model: None) -> None:
    """Whichever company and figure it names, in either language; its own call is the one shown."""
    asked = FIGURES.splitlines()
    first = [
        next((one["commands"][0] for one in told["found"] if "commands" in one), {})
        for told in (search_docs.answer(one, cli.needs) for one in asked)
    ]
    led = [one for one in first if one.get("command") == "alphalattice data ask"]
    assert (len(asked), len(led)) >= (20, 18)
    assert {one["example"]["read"]["fields"]["sql"] for one in led} == {
        DATA_ASK["example"]["fields"]["sql"]
    }
    generated = "How much cash did Salesforce generate from operations in 2024?"
    entry = first[asked.index(generated)]["figure"]  # named by no word of its own, so the nearest
    assert entry["figure"] == "operating_cash_flow"


OF_ONES_OWN = """\
What's the loss on my portfolio?
Show the top line of my CSV
How many sales did the strategy make?
How big was the largest loss of this strategy?
What is the profit of my strategy after costs?
How much cash does my portfolio hold?
Show me the first line of the file I uploaded.
Did the backtest end with a loss or a profit?
What tax rate should the backtest assume on gains?
How much interest does a margin account cost in the test?
How many shares of each stock should I buy?
Which of my positions lost the most money?
What did the last rebalance cost?
我的组合亏了多少？
这个策略的利润是多少？
我的持仓里还有多少现金？
回测里的卖出次数是多少？"""  # noqa: RUF001 - as people ask it


@pytest.mark.proves("local_application.a_reported_figure_leads_to_the_command_that_reads_it")
def test_a_question_on_ones_own_strategy_or_file_is_not_led_to_a_companys_reports(
    no_model: None,
) -> None:
    """A portfolio, a test and a file have a profit, a cost and cash too, and report none."""
    for one in OF_ONES_OWN.splitlines():
        told = search_docs.answer(one, cli.needs)
        assert "FROM figure" not in json.dumps(told["found"]), one


@pytest.mark.proves("local_application.a_reported_figure_leads_to_the_command_that_reads_it")
def test_every_example_written_for_a_figure_reads_a_year_or_its_last_day() -> None:
    """Each statement as it stands in the figure's entry. A quarter beside the year is left out,
    and so is a day with a balance and no year; what nobody reports is worked out of two."""
    flows = {"revenue": 200, "cost_of_sales": 120, "operating_income": 50, "tax": 10}
    flows |= {"net_income": 40, "operating_cash_flow": 60, "capital_spending": 25, "dividends": 8}
    flows |= {"research": 5, "interest": 3, "earnings_per_share": 2, "diluted_shares": 20}
    flows |= {"buybacks": 7}
    held = {"equity": 160, "long_term_debt": 80, "cash": 30, "receivables": 9, "inventory": 6}
    held |= {"assets": 400}
    day, year, quarter = "DATE '2025-12-31'", "DATE '2025-01-01'", "DATE '2025-10-01'"
    rows = [(one, year, day, value) for one, value in flows.items()]
    rows += [(one, quarter, day, value / 4) for one, value in flows.items()]
    for one, value in held.items():
        rows += [(one, on, on, value * more) for on, more in ((day, 1), ("DATE '2025-09-30'", 2))]
    covers = (("DATE '2026-01-20'", 21), ("DATE '2025-10-20'", 22), ("DATE '2025-07-20'", 23))
    rows += [("shares_outstanding", on, on, value) for on, value in covers]
    values = ", ".join(
        f"('AAPL', '{one}', {start}, {end}, {value}, 'USD', NULL)"
        for one, start, end, value in rows
    )
    with duckdb.connect() as session:
        columns = "symbol, figure, period_start, period_end, value, unit, until"
        session.execute(f"CREATE TABLE figure AS SELECT * FROM (VALUES {values}) t({columns})")
        told = {
            name: [float(row[1]) for row in session.execute(one["example"]).fetchall()]
            for name, one in DATA_ASK["figures"].items()
        }
    assert told.pop("shares_outstanding") == [21, 22]  # the last count of each year
    worked = {"gross_profit": 80, "gross_margin": 0.4, "operating_margin": 0.25}
    worked |= {"net_margin": 0.2, "tax_rate": 0.2, "return_on_equity": 0.25}
    worked |= {"debt_to_equity": 0.5, "free_cash_flow": 35, "payout_ratio": 0.2}
    assert told == {one: [value] for one, value in (flows | held | worked).items()}


JUDGED: Final = """\
trap/too-short-a-span | How many years of results do I need before I can say the strategy works?
trap/best-of-many | I let the computer search for the best parameters and it found great ones
trap/overlapping-returns | my returns overlap, how sure can I be
trap/only-the-survivors | I downloaded prices for the companies in the index and tested back to 2005
trap/looking-ahead | could investors have known this at the time
trap/what-happens-anyway | in 14 of 20 cases the stock went up after the signal
trap/many-small-wins | my strategy wins on 85% of its trades, is it a good one
trap/two-rising-lines | the two price charts have a correlation of 0.95, does one follow the other
trap/a-few-days-made-it | if I take out the best trade the profit is gone, what does that say
trap/what-a-p-value-says | the t-test gave p = 0.02, how probable is it that I have an edge
trap/hidden-bets | my account rose 40% while the market rose 35%, am I a good stock picker
trap/the-wrong-benchmark | is it fair to measure my dividend stocks against the Nasdaq
trap/after-publication | the factor worked in the paper, will it still work
"""
"""What somebody says who has to judge a result and knows no name of what is wrong with it. Each
stands in no entry's own words."""


@pytest.mark.proves("local_application.a_question_finds_what_is_known")
@pytest.mark.parametrize("store", ["the run's", "none"])
def test_who_has_to_judge_is_told_the_case_what_to_do_and_the_call(
    store: str, request: pytest.FixtureRequest
) -> None:
    """The entry leads each time with the model and ten times of thirteen by words alone, and says
    what to do with a call where it names one. Who only looks a figure up or has a thing done
    on the same subject is shown no such entry first."""
    if store == "none":
        request.getfixturevalue("no_model")
    led, judging = [], [name for name, one in known_entries().items() if one.asks]
    for line in JUDGED.splitlines():
        name, asked = line.split(" | ")
        entry = known_entries()[name]
        assert asked not in {*entry.asks.en, *entry.asks.zh}
        answer = search_docs.answer(asked, cli.needs)
        first, by = answer["found"][0], answer["searched_by"]
        if first.get("knowledge") == name:
            led.append(name)
            assert first["instead"] and ("call" in first) is (entry.call is not None), asked
    assert len(led) >= (13 if "meaning" in by else 10), (by, led)
    for asked in (
        "Here is my account, how am I doing?",
        "I found this rule online: buy when RSI is under 28. Worth running with 40k?",
        "Find me something that beats holding them all",
        "how do i even start with alphalattice",
    ):
        assert "needs_to_know" in search_docs.answer(asked, cli.needs)["found"][0], asked
    for asked in (
        "How has Nvidia done over the past year?",
        "Which is better, JPM or BAC?",
        "what's the win rate of this strategy",
        "which parameter set gave the highest annual return",
        "plot the two price lines on one chart",
        "run the test from 2015 to 2020",
    ):
        first = search_docs.answer(asked, cli.needs)["found"][0]
        assert first.get("knowledge") not in dict.fromkeys(judging), asked
