# 数据来源与安装参考

AlphaLattice 采用 Apache-2.0 许可证。软件、模型和数据各自保留其条款。[NOTICE](https://github.com/xinglin-li/alphalattice/blob/main/NOTICE) 列出所含的材料，以及单独安装的模型许可证。

## 公司可以使用吗 {#commercial-use}

可以。Apache-2.0 许可证允许任何人把 AlphaLattice 用于商业用途，也可以修改和再分发，不收费用，但须保留许可证和其中的声明。许可证不包含数据的使用权：Yahoo Finance 等每个来源都有自己的条款，不一定允许商业使用，请先阅读。

## 网络与安装 {#network-and-installation}

[智能体指南](https://github.com/xinglin-li/alphalattice/blob/main/AGENTS.md)规定首次使用的授权，以及[由你决定的事项](https://github.com/xinglin-li/alphalattice/blob/main/AGENTS.md#what-only-a-person-decides)。

- 取数默认关闭。[点名提问](../guide/handbook/privacy.md#a-question-that-names-its-companies)时例外：只为这一次提问读取所点名称的公开数据。设置 `ALPHALATTICE_NETWORK_DISABLED=1` 会强制离线。
- 计算始终不联网。
- 安装时的 `--network` 同意与工作区的授权彼此独立，上述覆盖设置仍会使下载保持离线。
- 本地导入只接受已持有且固定版本的文件。

每个对外请求都有超时时间，并有针对各数据源的 HTTPS 主机清单。请求经过重定向时，连接前会先检查新的目的地。该清单涵盖 Yahoo Finance、Market History、维基百科、SEC EDGAR、美联储 H.10 汇率及 Hugging Face 的文件分发主机。对外网络关闭时，产品的本地服务（Host）仍可访问。

## 本地检索模型 {#local-retrieval-models}

证据检索运行在服务的检索存储之上。它使用两个模型包：一个静态编码器，和一个英文重排序器。

安装命令（`--install retrieval-store`）会从 `https://huggingface.co/<repository>/resolve/<revision>/<file>` 下载两个模型包的固定版本文件，并核对哈希值。安装只针对检索存储，早先配方的名称会被拒绝。

| 仓库 | 固定版本 | 预计字节数 | 许可证 |
| --- | --- | ---: | --- |
| `hotchpotch/bekko-static-embedding-v1` | `c18167b8f244c1bc6de21ce9b710bac8a29c4615` | 108,305,839 | MIT |
| `cross-encoder/ettin-reranker-17m-v1` | `9e4aa35321a6dd1a43ca313f500c4b4f7cfb5cc6` | 20,976,635 | Apache-2.0 |

- 已通过验证的模型包会被复用。中断的安装会从已暂存的文件继续。
- 在 Windows 上，默认存储位置为 `%LOCALAPPDATA%/AlphaLattice/models`。`ALPHALATTICE_MODEL_STORE` 或 `--store` 可以改变这个位置。
- 模型包安装到哪个存储，会记在数据根目录的 `model-store.json` 中。任何由服务提供的会话都可以写这个文件，因此之后的运行无需环境变量也能找到它。
- 较早版本写在用户主目录中的指针（`~/.alphalattice/model-store.json`），以及更早的平台存储指针，在数据根目录没有记录时仍会被读取。

工作区共享已链接的模型包文件。锁定版本的 Python 软件包在安装时装入，并保留各自的许可证。

## Yahoo Finance 行情 {#yahoo-finance}

美股配置使用 `yfinance`、美元（USD）、`XNYS_XNAS` 日历，以及日线价格（连同其公司行动），用于当前股票池的研究。

| 取得的内容 | 提供方调用 | 时机 |
| --- | --- | --- |
| 为准入的上市证券取得日线 OHLCV、复权收盘价观测值和公司行动。当该提供方持有其他美股上市代码的数据时，同一提供方也会响应对这些代码的请求。 | `yfinance.Ticker(...).history(...)` 提供观测值和复权历史。 | 服务在准备和维护期间取数，或在被请求某个缺少价格的代码时取数。工作区必须允许联网。 |
| SPY 的价格和复权历史提供市场基准。 | 市场基准的维护程序使用同一提供方。 | 在维护中刷新 SPY 基准时才取数。 |
| 当前板块标签使用 `sector` 和 `sectorKey`。 | `yfinance.Ticker(...).get_info()` 提供这些标签。 | 板块参考缺失或到了刷新时间时才取数。 |

自动获取及商业再利用适用 [Yahoo 的条款](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html)。用于业务时，请[接入已获授权的数据源](../extend/data-source.md)。观测值保存在你的工作区中。

板块标签是当前的观测值，而不是历史的 GICS。当前的成员名单和历史回补，都不能构成无幸存者偏差、按当时可知（point in time）的股票池。

港股半日市（12 月 24 日、12 月 31 日和春节前一天）当天，Yahoo 的收盘价取自收盘竞价之前，可能与交易所公布的收盘价不同。我们核对了两个半日市的 11 个收盘价，其中 9 个不同，最多相差 0.7%；10 个普通交易日的 100 个收盘价则全部一致。回答涉及这样的日期时会列出。

## Market History 行情 {#market-history}

Yahoo Finance 暂时无法回答美股价格问题时，Host 会向 `getmarkethistory.com` 发送所问的证券代码，不发送其他内容。与 Yahoo 一样，点名提问即可；关闭联网后不会发送。

这项请求无需密钥，最多读取最近 100 个交易日的行情。Host 会把收盘价单独保存。收盘价取常规交易时段的最后一笔成交，可能与官方收盘价相差零点几个百分点，次日上午提供。[Market History 的数据条款](https://getmarkethistory.com/docs/can-i/) 允许保存数据并用于个人研究。原始数据不可转发。

## 维基百科指数成分股 {#wikipedia-membership}

准备和到期的维护，会使用 `httpx` 获取三张当前表格的并集。就绪检查只读取，不获取任何内容。

| 指数 | 来源 |
| --- | --- |
| S&P 500 | [List of S&P 500 companies](https://en.wikipedia.org/wiki/List_of_S%26P_500_companies) |
| NASDAQ-100 | [List of NASDAQ-100 companies](https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies) |
| DJIA | [List of Dow Jones Industrial Average companies](https://en.wikipedia.org/wiki/List_of_Dow_Jones_Industrial_Average_companies) |

五分钟试用不获取任何成员名单。它的名单随发行版附带：完整的 Nasdaq-100 成分，即 [Invesco QQQ Trust 2026-09-30 的 Form NPORT-P](https://www.sec.gov/Archives/edgar/data/1067839/000106783926000035/0001067839-26-000035-index.html) 中列明的每一笔普通股持仓。该文件于 2026-11-30 起公开。文件中的证券不含代码，因此代码按证券名称和类别匹配。

记录保存 URL、获取时间、响应哈希值和成员资格证据。维基百科的文字采用 CC BY-SA 4.0 与 GFDL 许可。再利用时，须以来源链接向作者署名。所获取的成员名单及其 URL 仅保留在本地，不再分发。

## 美国证监会 EDGAR 公告 {#sec-edgar-filings}

已准入的实时证据使用 `httpx` 读取以下地址：`https://www.sec.gov/files/company_tickers.json`，`https://data.sec.gov/submissions/CIK<10-digit-CIK>.json`，以及 `https://www.sec.gov/Archives/edgar/data/` 下选定的正文。

- 之后的每次审阅先按公司编号和日期查询 SEC 自己的全文检索，确认哪些公司在上次读取公告列表后提交过公告，并只读取这些公司的列表。
- 公告检索（`evidence search`）读取同一全文检索 `https://efts.sec.gov/LATEST/search-index`。地址中含有你问题的短语、日期和公司编号，并读取每份找到的公告的标题部分。`evidence quote` 最多读取其中 25 份。点名一家公司时，同一命令读取该公司最多三份公告的正文；点明年份时，读取这些年份的年报，最多五份。此时不读取标题部分。
- 明确的 XBRL 请求使用 `https://data.sec.gov/api/xbrl/companyfacts/CIK<10-digit-CIK>.json`。

公司改设新的母公司或迁册后，会以新编号申报，更早的年份仍留在旧编号下。安装包附有[这类变更的清单](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/evidence/alternative_evidence/sources/issuer-successions.json)，逐条列明日期和 SEC 公告。公司的财务数据、报告和公告检索都按清单衔接：埃克森美孚 2026 年 7 月以前的年份仍归它自己。清单取自 SEC 代码表中最大的 1,500 家公司，未收录的变更会使该公司缺少更早的年份。每日公告审阅会读取公司在 30 天窗口内用过的每个编号。

请求使用[项目声明的 SEC 联系方式](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/evidence/alternative_evidence/sources/sec-contact.json)。需要不同联系方式的运维人员，可将 `SEC_USER_AGENT` 设为含 `@` 的联系方式。

向 SEC 的请求每秒最多发起五次，两次发起之间至少间隔 0.2 秒；该限速按每个主机计算，同一进程中的所有客户端共用。另外适用响应与尝试次数的上限、对 429 及服务器错误的延迟重试，以及允许路径的检查。

实时准入需要数据源的同意和工作区的网络授权。点名问到公司披露的内容时，读取 SEC 的公告目录和财务数据文件；问到公告中怎么说时，还会读取所引用的少数几份公告的正文，仅用于本次回答。否则，Evidence 离线使用其已记录的包。复用的公告无需重新获取。一次审查采用在读取截止日之前已被 SEC 接受的公告。AlphaLattice 不向用户提供的官方文件授予任何许可。

## 费用与范围 {#cost-and-scope}

内置的取数和检索不使用付费数据源或托管模型服务。产品的各条路径都没有计费环节。访问 Claude Code 或 Codex 与此无关，另行处理。[管理数据与工作区](../guide/handbook/data-and-care.md)说明存储与恢复。

## 美联储 H.10 汇率 {#federal-reserve-h10}

本产品使用美联储理事会的[每日 H.10 汇率](https://www.federalreserve.gov/releases/h10/)核对 Yahoo 汇率。CSV 由理事会的[数据下载系统](https://www.federalreserve.gov/datadownload/Choose.aspx?rel=H10)提供，无需密钥。[理事会网站版权规则](https://www.federalreserve.gov/disclaimer.htm)要求注明来源，并另行处理标注为第三方提供的资料。

## 香港交易所上市资料 {#hong-kong-exchanges-and-clearing}

本产品从你提供的工作簿读取港股每手股数及股票印花税标志。请在浏览器中打开[证券名单](https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx)，将下载的工作簿保存为工作区内的 `data/ListOfSecurities.xlsx`。每日更新和独立数据更新均从本机读取当前工作区的文件。若成交当日的已记录条款没有提供每手股数，结果会注明按单股计算并计收股票印花税。若更新无法打开工作簿，请在 Excel 中关闭它后重试。若更新提示工作簿无效，请更换文件。
