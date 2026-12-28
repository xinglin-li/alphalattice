# 数据来源

列明 AlphaLattice 读取的数据、接入方式和最近一次核验结果。


| 来源与覆盖 | 访问条件与起始命令 | 最近核验 |
| --- | --- | --- |
| <strong id="source-yahoo-finance">Yahoo Finance 行情</strong><br>美股日线行情、拆股与分红。<br>美国股票及 ETF<br>因证券而异 | 无需 API 密钥<br>适配器使用无需订阅的接口<br>[来源条款](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html)<br>`alphalattice data take --names AAPL --fields close`<br>按提示确认工作区的联网权限。 | 2026-12-27 · 通过 |
| <strong id="source-sec-edgar">SEC EDGAR 公告</strong><br>上市公司公告原文与全文检索。<br>在美国证券交易委员会提交文件的境内外发行人<br>因发行人及文件类型而异。XBRL 申报要求始于 2009 年。 | 无需 API 密钥<br>公开申报文件免收访问费<br>[来源条款](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)<br>`alphalattice evidence search --file "question.yaml"`<br>先准备申报文件检索问题，再按提示确认实时访问权限。 | 2026-12-27 · 通过 |
| <strong id="source-openbb">OpenBB</strong><br>所选供应商的价格、拆股、分红及时间序列。<br>取决于供应商和数据模型<br>因供应商和序列而异 | 视供应商而定<br>取决于供应商和订阅方案<br>[来源条款](https://alphalattice.dev/docs/zh/guide/handbook/plugins/#terms-for-files-and-endpoints)<br>`alphalattice plugin new my-prices --kind data`<br>在插件中声明 OpenBB 供应商、数据模型和所需软件包。 | 未核验 |
| <strong id="source-akshare">AKShare</strong><br>沪深京股票日线行情、拆股及分红。<br>中国内地股票<br>因证券和上游数据源而异 | 内置适配器无需密钥<br>适配器不配置订阅，数据使用以源站条款为准。<br>[来源条款](https://alphalattice.dev/docs/zh/guide/handbook/plugins/#terms-for-files-and-endpoints)<br>`alphalattice plugin new my-prices --kind data`<br>在数据源插件中声明 AKShare。 | 未核验 |
| <strong id="source-ccxt">CCXT</strong><br>所选交易所的日开盘价、最高价、最低价、收盘价和成交量。<br>所选交易所的加密资产交易对<br>因交易所和交易对而异 | 此处使用的公开行情无需密钥<br>视交易所数据条款而定<br>[来源条款](https://alphalattice.dev/docs/zh/guide/handbook/plugins/#terms-for-files-and-endpoints)<br>`alphalattice plugin new my-prices --kind data`<br>在插件中声明 CCXT 并指定交易所。 | 未核验 |
| <strong id="source-local-file">本地文件</strong><br>已记录的日线行情、拆股、分配，以及文件提供的复权收盘价。<br>已准备工作区的市场配置<br>各文件中最早的交易日 | 无需密钥<br>读取本地文件不收费<br>[来源条款](https://alphalattice.dev/docs/zh/guide/handbook/plugins/#terms-for-files-and-endpoints)<br>`alphalattice serve --no-browser --detach`<br>启动工作区 Host 前，在 market-bars/ 中按证券代码放入独立文件。 | 未核验 |
| <strong id="source-own-endpoint">自有数据接口</strong><br>插件所声明的价格、公司行动或时间序列。<br>以数据源声明为准<br>以数据源声明为准 | 按声明域名的要求配置<br>视数据供应商而定<br>[来源条款](https://alphalattice.dev/docs/zh/guide/handbook/plugins/#terms-for-files-and-endpoints)<br>`alphalattice plugin new my-prices --kind data`<br>在插件中声明接口地址及返回格式。 | 未核验 |


核验采用小样本。覆盖范围和访问条件以来源方条款为准。

## 接入数据来源

按[数据源插件模板](plugins.md#add-a-source-of-data)声明覆盖范围及访问条件。提交样本后验证插件。

## 待补充的数据来源

- 指数发布方的历史档案可补充按日期记录的成分股变更。
- 经济指标发布档案可提供首次公布时可见的数值。
- 美国以外的官方披露渠道可提供公司报告及申报日期。
