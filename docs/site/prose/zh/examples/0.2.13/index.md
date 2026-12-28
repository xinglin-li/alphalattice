# 0.2.13 的两次首次使用

两次实测都从空目录开始，联网生成 2026 年 12 月 8 日的持仓和委员会报告。下表的耗时和费用仅适用于本次测试的候选版本和所用应用。

| 应用 | 生成委员会报告的用时 | 智能体用量费用 |
| --- | ---: | ---: |
| Claude Code（Claude Haiku） | 33.5 分钟 | 1.61 美元 |
| Codex（GPT-6 Luna） | 64.8 分钟 | 0.61 美元 |

阅读报告时，先核对持仓生效日和委员会结论，再查看风险限制、发行人资料和待核实事项。历史持仓仅供研究参考。

这次 0.2.13 实测中，GPT-6 Luna 在次日更新时仍启用了用户已拒绝的每日委员会，还将组合复核覆盖率报为 99%，而风险记录显示为 61%。

[Codex 的持仓与审核摘要](https://alphalattice.dev/docs/zh/examples/0.2.13/positions-2026-12-08.md) · [Claude Code 的报告](https://alphalattice.dev/examples/0.2.13/claude-code-haiku.html)
