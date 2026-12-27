# 扩展研究能力

## 选择扩展方式 {#source-owners-and-expected-changes}

只需新增因子表达式时，先看[公式因子](formula-factors.md)。要改评分过程、策略逻辑或请求契约，分别从模型、策略或工具入手。各类改动对应的目录见[改动应该放在哪里](where-a-change-goes.md)。

## 策略与模型 {#a-strategy-of-your-own}

先在本地工作区编写最小可用版本，核对所需的数据列、数据日期和运行范围。检验前写下假设和版本标签。策略文件通过检查后，用 [strategy judge](https://alphalattice.dev/docs/zh/reference/commands/strategy-judge.md) 运行检验或查看已有成绩单。阅读成绩单时，核对样本区间、对照组合和检验次数。

## 工具和外部数据 {#add-a-tool}

先声明输入、输出和允许的操作，再用最小样例离线验证。接入外部数据时，分别记录来源能提供哪些数据、工作区获准使用哪些数据。安装和授权步骤见[插件](plugins.md)。
