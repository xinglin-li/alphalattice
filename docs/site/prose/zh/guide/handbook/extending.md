# 扩展研究能力

## 选择最小的扩展入口 {#source-owners-and-expected-changes}

只需要新的因子表达式时，从[公式因子](formula-factors.md)开始。要改评分过程、策略逻辑或请求契约，再选择对应的模型、策略或工具入口。目录边界见[改动应该放在哪里](where-a-change-goes.md)。

## 策略与模型 {#a-strategy-of-your-own}

先在本地工作区建立最小版本，检查它需要的列、数据日期和运行范围。策略文件经过检查后，可用 [strategy judge](https://alphalattice.dev/docs/zh/reference/commands/strategy-judge.md)读取检验。把假设和标签写在试验前，再读成绩单的样本区间、对照和试验次数。

## 工具和外部数据 {#add-a-tool}

先声明输入、输出和行为边界，再补最小的离线验证。对外部数据，需要分别记录来源能提供什么以及工作区允许使用什么。涉及插件安装和授权时，参见[插件](plugins.md)。
