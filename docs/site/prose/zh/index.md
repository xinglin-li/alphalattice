---
title: AlphaLattice 是什么
description: 开源的智能体量化研究室。你在 Claude Code 或 Codex 里提出问题，智能体完成研究，结论和过程都留在你的电脑上。
---

# AlphaLattice 是什么

回测了同一策略的多个版本，怎样判断最好的版本是否显著领先？

智能体获取数据、编写策略，逐个版本回测。AlphaLattice 记录每一步，按检验次数调整临界值。工作台在对话旁的浏览器中打开，列出各版本的检验结果和判定依据。

![左侧是对话，右侧是 AlphaLattice 的检验结果。在 2017–2025 年的检验期内，八个版本均跑赢等权组合，判定均未通过。](assets/cover-zh-dark.webp){ .shot data-light="assets/cover-zh-light.webp" }

## 开始一项研究 {#start}

- [功能总览](guide/what-it-does.md)　能做什么，怎样提问，做到什么程度，以及现在做不到什么。
- [检验策略是否领先](guide/strategy-lead.md)　检验次数和回测区间怎样影响判定？
- [检验策略的增量](guide/spanning.md)　此前策略的组合能否解释这次的超额收益？
- [动量策略的八次检验](examples/momentum-trials.md)　逐个比较各版本，复算最终临界值。
