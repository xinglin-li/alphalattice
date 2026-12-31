# 安排并跟进研究

可在此选择研究路径、核查结果依据，并决定如何处理已经完成的研究。

<a id="choose-the-research-question"></a>

## 应从哪类研究开始？ {#where-do-i-start}

先明确结果将用于哪项判断。

- 如需检验某项信号能否预测后续收益，请进行[因子检验](https://alphalattice.dev/docs/zh/research/factors/)。如需比较整套交易规则，请[检验策略版本](https://alphalattice.dev/docs/zh/research/versions/)。
- 如只需了解公司资料或价格，可先[查询数据](https://alphalattice.dev/docs/zh/ask/which/)。如需自行编写分析，请参阅[用脚本做研究](https://alphalattice.dev/docs/zh/research/scripts/)。

<a id="from-signal-to-positions"></a>

## 如何从信号得到一组持仓？ {#how-does-a-signal-become-a-set-of-positions}

1. 确定研究名单、评估日期和持有期限。因子检验可选择未来 1、5 或 21 个交易日。
2. 检验因子，核查证据是否足以支持下一步建模。随后查看模型在未参与训练的日期上的表现。
3. 选择候选模型及配置规则，生成持仓。若配置规则依赖风险估计，应采用基于相同输入的风险研究。
4. [复核持仓](https://alphalattice.dev/docs/zh/positions/review/)，查阅相关公司的披露及复核发现的风险。

<a id="read-an-installed-strategys-book-and-positions"></a>
如需复核已安装策略的当日或历史持仓，请参阅[持仓复核命令](commands.md#strategy-book-review)。

<a id="change-what-your-agents-are-told"></a>

## 如何修改专员的指令？ {#can-i-change-what-an-agent-is-told}

可在对话中向智能体说明所需的调整。

```text
请首席风险官进一步核查公司的客户集中度。
```

个人指令自下一次对话起生效，升级会保留这些指令。可在[团队](https://alphalattice.dev/docs/zh/record/team/)中打开相应专员，查看现行指令、历史版本及各版本对应的研究。

<a id="follow-up"></a>

## 如何跟进已经完成的研究？ {#how-do-i-follow-up-on-earlier-work}

可在[经验与研究方向](https://alphalattice.dev/docs/zh/record/lessons/)中查阅经验或设定长期偏好。如需采纳、重做或弃用某项结果，请打开[评估](https://alphalattice.dev/docs/zh/record/evaluation/)。如需切换对话，请参阅[在其他应用中继续研究](https://alphalattice.dev/docs/zh/record/go-on/)。
