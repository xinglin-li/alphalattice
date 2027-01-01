# 数据来源与使用条款

## 数据来自哪里？ {#where-do-the-data-come-from}

AlphaLattice 使用下列来源。自行添加的插件适用其数据提供方的凭据要求及使用条款。下表所列方式均无需密钥。相关条款于 2026 年 12 月 29 日查阅。

<a id="yahoo-finance"></a>
<a id="market-history"></a>
<a id="wikipedia-membership"></a>
<a id="sec-edgar-filings"></a>

| 来源 | 内容与使用条款 |
| --- | --- |
| Yahoo Finance | 日行情、公司行动、行业分类及汇率。Yahoo 的条款对自动获取及商业再利用有限制，使用前请阅读[使用条款](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html)。用于业务时，请[接入已获授权的数据源](../../extend/data-source.md)。 |
| Market History | Yahoo Finance 暂时无法提供数据时，获取美股日收盘价。可用于内部研究及运营。可分享无法批量还原原始数据的衍生结果。标准许可不允许再分发原始数据。[Market History 使用条款](https://getmarkethistory.com/docs/terms) |
| 维基百科 | 指数的当前成分股。再利用条目文本适用相应许可，通常适用 CC BY-SA 4.0。提供 GFDL 许可时，可按该许可证使用。按所用许可注明出处。[维基媒体使用条款](https://foundation.wikimedia.org/wiki/Policy:Terms_of_Use) |
| 美国证监会（SEC） | EDGAR 的公开公告、公告目录及申报数据。SEC 允许访问和再利用 EDGAR 公开申报材料及其制作的内容。自动访问须遵守公平访问规则。[再利用规则](https://www.sec.gov/about/webmaster-frequently-asked-questions)及[访问规则](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) |
| 美联储 | 用于核对 Yahoo 汇率的 H.10 数据。除另有注明，美联储理事会网站的公开资料可复制及分发。理事会请使用者注明来源。[美联储网站条款](https://www.federalreserve.gov/disclaimer.htm) |
| 香港交易所 | 每手股数及股票印花税标志取自[证券名单](https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx)。请使用浏览器下载后提供。未提供工作簿时，名单仍可使用，按单股计算，并在结果中注明。 |
| Hugging Face | 本地公告检索所用的两个模型包。分别适用 MIT 和 Apache-2.0 许可证。参见[模型资料](../../reference/data-source-details.md#local-retrieval-models)及[第三方声明](https://github.com/xinglin-li/alphalattice/blob/main/NOTICE)。 |

<a id="network-and-installation"></a>
<a id="local-retrieval-models"></a>
<a id="cost-and-scope"></a>

## SEC 财报收费吗？每月需要付费吗？ {#do-i-pay-for-sec-filings-or-a-monthly-subscription}

SEC 公开披露文件及财务数据可免费查阅。AlphaLattice 及其内置数据和检索服务不收取月费。智能体应用可能另行收费。

地址、请求速率上限、模型版本及本地存储位置见[数据来源参考](../../reference/data-source-details.md)。请求发送的内容及关闭方法见[隐私](privacy.md)。

<a id="may-a-business-use-it"></a>

## 企业可以使用吗？ {#commercial-use}

可以。Apache 许可证第 2.0 版允许依照条款将 AlphaLattice 用于商业用途。数据的获取、再利用及再分发适用各来源的条款。使用前请确认相应条款涵盖预期用途。查询及导出时，可[接入已获授权的数据源](../../extend/data-source.md)以替代 Yahoo Finance。

## 软件许可证 {#software-license}

AlphaLattice 采用 [Apache 许可证第 2.0 版](https://github.com/xinglin-li/alphalattice/blob/main/LICENSE)。修改、再分发及应保留的声明以许可证正文为准。[第三方声明](https://github.com/xinglin-li/alphalattice/blob/main/NOTICE)列出所含的第三方材料及单独安装的模型许可证。
