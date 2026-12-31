# 隐私

## 我的数据会传出本机吗？ {#is-my-data-sent-anywhere}

工作区、行情、研究记录和备份默认保存在本机，AlphaLattice 不向开发者发送任何使用统计。可能离开本机的内容如下：

| 内容 | 接收方 | 时机 | 是否先问 | 如何停止 |
| --- | --- | --- | --- | --- |
| 你的提问和智能体读到的资料，可能包括持仓 | 智能体应用的模型服务商，与本产品无关 | 使用应用时 | 由应用决定 | 应用的设置（如有） |
| 证券代码；发给 Yahoo 的还有日期 | Yahoo Finance；部分取数失败时，美股改用 Market History | 点名的公司、基金或指数在本机没有行情，或行情已过期；检验或启用的策略文件写有这样的代码 | 点名即同意，仅限本次回答；策略文件须工作区联网已开启 | 关闭联网 |
| 公司编号、日期和搜索词 | SEC | 询问公告或财务数据，或进行审阅 | 点名一家公司即同意，仅限本次回答；审阅或检索整份名单须先前已同意，如每日更新的同意 | 关闭联网 |
| 整份股票池的证券代码，以及读取指数成分公开页面的请求 | 证券代码发给 Yahoo Finance，页面请求发给维基百科 | 准备股票池 | 是 | 关闭联网 |
| 股票池和持仓公司的行情与公告请求，以及读取指数成分页面的请求 | Yahoo Finance、维基百科、SEC | 首次使用，以及此后每天；短时试用，最长 24 小时 | 问一次；要求试用即同意 | 关闭联网 |
| 下载模型文件的请求 | Hugging Face | 首次使用，或为工作区安装模型包 | 是 | 下载开始前关闭联网 |
| 下载程序文件的请求 | 本产品网站、GitHub、PyPI、astral.sh | 安装或升级，或插件启动时本机尚无对应版本；规划数据源所需的程序库 | 由你启动；规划程序库使用工作区联网，安装前会问 | 停止安装程序或关闭应用；程序库则关闭联网 |
| 追踪明细和指标；开启内容采集后还有内容 | 你指定的接收端 | 配置追踪导出之后 | 由你配置 | 移除接收端点，并重启工作区服务 |
| 打开网页的请求 | 链接指向的网站 | 你打开链接时 | 由你打开 | 不打开即可 |

“关闭联网”指**设置**中的工作区联网开关。关闭后，工作区不再发出新的数据请求，已经发出的无法撤回。

<a id="workspace-network-and-consent"></a>
<a id="a-question-that-names-its-companies"></a>
<a id="what-it-still-asks"></a>
<a id="what-changed-in-0331"></a>
<a id="optional-trace-export"></a>

## 哪些内容会发送，何时发送？ {#what-leaves-my-computer-and-when}

所问行情在本机已是最新时，不会向数据源发送任何请求。询问公司的公告或财务数据时，可能会向 SEC 查询是否有更新。同意读取公告后，获取一家公司的行情时也会查看它的公告。

数据源会知道查询了哪些公司，其中可能有你持有的公司，也能看到你的网络地址。持有多少不会发送。SEC 还会收到一个联系地址，默认是本产品的地址。

除点名的公司外，还可能获取用作对比的 SPY、SEC 的公司名录，以及 Yahoo 和美联储的汇率。点名的公司中若有超过 20 家缺少最新行情，则一家也不获取。

点名公司所给的同意随本次回答结束，不会保存。此前拒绝过联网，或已关闭联网的，以该设置为准。回答会列明获取了什么、依据谁的同意。失败的请求也可能已经发出。

引用公司原文时，最多打开该公司三份公告；若指定年份，则每年一份年报，最多五年。引文写在回答中，这类查询不保存公告全文。

研究的计算过程不发送任何内容。

自行添加的数据源在启用前会列出它访问的网站；需要密钥的，密钥只发给该数据源。连接的数据库会收到登录信息和查询语句。自行单独安装模型时，须另行许可联网，不受工作区开关控制。AlphaLattice 之外的程序也不受它控制。

见[各项同意的原文](../../reference/telemetry-configuration.md#workspace-network-and-consent)和[各数据源的条款](third-party-and-data.md)。

<a id="connection-host-names"></a>

<details>
<summary>主机名称</summary>

- 数据源。Yahoo Finance 使用 finance.yahoo.com、query1.finance.yahoo.com、query2.finance.yahoo.com、fc.yahoo.com、guce.yahoo.com 和 consent.yahoo.com。Market History 使用 getmarkethistory.com。维基百科使用 en.wikipedia.org。SEC 使用 www.sec.gov、data.sec.gov 和 efts.sec.gov。美联储使用 www.federalreserve.gov。
- 程序文件。alphalattice.dev 提供安装程序。GitHub（github.com）和 PyPI（pypi.org）提供发行文件与软件包，下载时可能转到它们自己的文件服务器。系统没有 uv 时，安装程序从 astral.sh 获取，并提供 docs.astral.sh 上的帮助。
- 模型文件。Hugging Face 使用 huggingface.co、hf.co 及其子域名。

</details>

<a id="native-export-and-readings"></a>

<a id="what-does-my-agent-app-see"></a>

## 别人能看到我的持仓和研究数据吗？ {#who-can-see-my-portfolio-and-research-data}

能打开工作区、数据或备份文件的人，都能看到其中的持仓。智能体应用可把读到的内容发送给其模型服务商，适用该应用的条款，也可能自行搜索网页。AlphaLattice 的联网开关管不到这两件事。

<a id="what-is-kept-of-your-agents-usage"></a>
<a id="separate-launch-counter"></a>

<a id="what-stays-here-and-for-how-long"></a>

## 会记录我用了什么功能、问了什么问题吗？ {#does-alphalattice-record-what-i-ask-or-what-i-use}

会，记录存放在本机。配置了追踪导出的，部分内容还会发送给你指定的接收端。

- **用量。** 应用报告用量时，AlphaLattice 保留数值、时间和所属会话，并在保存之前丢弃提示词和工具文本。见[记录的字段与独立启动计数器](../../reference/telemetry-configuration.md#native-export-and-readings)。
- **命令。** 本地历史保留 AlphaLattice 命令的输入，其中可能有你写下的话。
- **脚本。** 脚本及其输出的开头和结尾随所属研究保留；没有所属研究的，默认七天后可被清理。识别出的凭据会被移除。
- **终端命令。** 在 Claude Code 中，AlphaLattice 正在为这个文件夹运行时，插件识别出会按名称或模式结束程序的命令时，会先请你确认。命令只在本机读取，不会保存。

另见[本地历史与导出设置](../../reference/telemetry-configuration.md#optional-trace-export)和[本地数据与备份](data-and-care.md)。

<a id="turn-the-network-off"></a>
<a id="privacy-controls"></a>

## 如何关闭？ {#how-do-i-turn-it-off}

1. **数据请求与每日更新。** 可在**设置**中关闭工作区联网，或对智能体说「关闭 AlphaLattice 的网络」。此后不再发出新的请求，包括对 SEC 的请求；首次使用时开启的每日更新也随之关闭。如需结束正在进行的更新，请取消相应任务。本机已有的数据仍可使用。
2. **会话用量读取。** 可在**设置**中关闭工作区的**用量读取**。此项默认开启，关闭后此前的记录仍然保留。只对一次会话关闭时，使用[会话设置](../../reference/telemetry-configuration.md#privacy-controls)。
3. **追踪数据导出。** 移除[接收端点](../../reference/telemetry-configuration.md#optional-trace-export)并重启工作区服务。
