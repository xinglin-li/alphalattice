# 扩展工作区

可在自己的工作区接入数据源、添加因子、编写策略或添加模型。请在已完成设置的工作区文件夹内运行示例。如果示例名称已使用，请另取名称。

## 如何接入数据源？ {#how-do-i-add-a-data-source}

「把我电脑上的 prices.csv 接进来」

接入后可查询或导出价格。以下命令可创建并检查示例数据源。

```powershell
alphalattice --workspace . plugin new ex-p --kind data
alphalattice --workspace . plugin verify ex-p
```

重放已保存的样例响应后，检查结果显示 `PASSED`。

接入自己的提供方时，可按[接入数据源](../../extend/data-source.md)中的步骤配置、核对并启用该来源。

## 如何添加因子？ {#how-do-i-add-a-factor}

「做一个因子：最近一个月的成交额除以过去一年的成交额，看它能不能预测下个月的收益」

以下命令先写下步骤，再算出这个指标并用之后的收益检验，适用于任意名单。

```powershell
$rows = 'SELECT symbol, day, sector, close, volume FROM price'
$ask = '[{"do":"sort","by":"ts_sum(close*volume, 21) / ts_sum(close*volume, 252)","outcome":"after_21"}]'
Set-Content steps.json $ask
alphalattice --workspace . analyze table $rows --steps '@steps.json'
```

结果会说明该指标的排名与下个月收益的排名是否一致，能否用随机波动解释，以及结论有哪些局限。

如果希望每日更新时都计算这个因子，可将它加入工作区。以下命令可创建并检查示例因子。

```powershell
alphalattice --workspace . plugin new ex-f --kind factor
alphalattice --workspace . plugin verify ex-f
```

示例因子通过检查后，结果显示 `PASSED`。

可按[添加因子](../../extend/factor.md)中的步骤，检验该指标能否预测后续收益。

## 如何编写自己的策略？ {#a-strategy-of-your-own}

「按我说的规则写一条策略：名单里的股票都按同样的权重持有」

可得到适用于该名单的策略文件。以下命令可创建并检查该文件。

```powershell
alphalattice --workspace . strategy new ex-strategy
alphalattice --workspace . strategy check ex-strategy
```

检查结果显示 `PASSED`，并汇总 12 个样例交易日的持仓情况。

可先按[添加策略](../../extend/strategy.md)修改交易规则，再[检验该策略](../../research/strategy.md)。如需同时检验多个候选版本，参见[比较策略版本](../../research/versions.md)。

## 如何添加模型？ {#a-model-of-your-own}

「用这些因子训练一个模型，预测下个月的收益」

可得到按因子为股票评分的模型。以下命令可创建并检查示例模型。

```powershell
alphalattice --workspace . model new ex-model
alphalattice --workspace . model check ex-model
```

检查结果显示 `PASSED`，并列出样例交易日获得评分的股票数量。

可按[添加模型](../../extend/model.md)中的步骤修改评分规则，再以随后实现的收益核对评分。

## 自行接入的数据适用哪些条款？ {#what-terms-apply-to-my-data-source}

请先确认提供方允许预期的访问、使用及导出方式。启用数据源前，请核对该来源会访问的网站。如果需要密钥，请在自己的电脑上输入。产品内置来源的条款见[数据来源与使用条款](third-party-and-data.md)。

如需检验已有的股票评分，可提供[评分文件](../../extend/data-source.md#scores)。

<a id="source-owners-and-expected-changes"></a>
<a id="start-from-a-tables-column"></a>
<a id="let-it-learn-from-past-days"></a>
<a id="research-its-days-with-your-own-tools"></a>
<a id="judge-it-on-another-list"></a>
<a id="hong-kong-names"></a>
<a id="judge-it-beside-its-own-list"></a>
<a id="judge-several-versions-at-once"></a>
<a id="put-it-to-work"></a>
<a id="workspace-limits-on-paper-trades"></a>
<a id="add-a-tool"></a>
<a id="a-record-of-a-method"></a>
<a id="formula-extension"></a>
<a id="alpha-model-extension"></a>

## 完整参考资料在哪里？ {#where-is-the-full-reference}

文件格式、策略与模型接口、名单选择、上限及内置扩展见[工作区扩展参考](../../reference/extending-workspace.md)。上述检查使用样例验证文件可以运行。需评估表现时，可用历史数据进行策略或模型检验。
