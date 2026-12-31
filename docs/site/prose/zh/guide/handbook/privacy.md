# 隐私

## 我的数据会传出本机吗？ {#is-my-data-sent-anywhere}

AlphaLattice 不向开发者发送任何内容。工作区、行情、研究记录和备份保存在本机。智能体应用单独连接其模型。数据源仅接收获取公开数据所需的请求信息。

本机已有最新数据时，AlphaLattice 无需向数据源发出请求。研究计算期间以及关闭工作区联网后，也不会向数据源发出请求。

当 AlphaLattice 的本地服务正在为这个文件夹运行时，如果终端命令要按名称或模式结束程序，Claude Code 中的 AlphaLattice 插件会先请你确认。这类命令可能停止本地服务、正在运行的工作以及你的其他程序。确认由 Claude Code 自己显示。钩子只在本机读取命令，按进程 ID 指定的命令仍由应用按原有权限处理。钩子出错时，应用的权限规则继续生效。此版本仅在 Claude Code 中提供这一确认。

<a id="workspace-network-and-consent"></a>
<a id="a-question-that-names-its-companies"></a>
<a id="what-it-still-asks"></a>
<a id="what-changed-in-0331"></a>
<a id="optional-trace-export"></a>

## 哪些内容会发送，何时发送？ {#what-leaves-my-computer-and-when}

- **提问与所读取的资料。** 对话时，智能体应用将这些内容发送至其模型。可在应用设置中关闭。
- **公开数据请求。** 点名查询或授权后，请求发送至[数据源](third-party-and-data.md)。关闭工作区联网可停止发送。
- **程序文件下载。** 安装或升级时，从[安装来源](#connection-host-names)下载程序文件。停止安装或升级即可取消下载。
- **模型文件下载。** 首次使用获准后，从 Hugging Face 下载模型。可在下载开始前关闭工作区联网。
- **追踪数据与指标。** 配置导出后，数据发送至指定接收端。移除接收端点并重启工作区服务可停止导出。

<a id="connection-host-names"></a>

<details>
<summary>主机名称</summary>

- 数据源。Yahoo Finance 使用 finance.yahoo.com、query1.finance.yahoo.com、query2.finance.yahoo.com、fc.yahoo.com、guce.yahoo.com 和 consent.yahoo.com。Market History 使用 getmarkethistory.com。维基百科使用 en.wikipedia.org。SEC EDGAR 使用 www.sec.gov、data.sec.gov 和 efts.sec.gov。美联储 H.10 汇率使用 www.federalreserve.gov。
- 程序文件。alphalattice.dev 提供安装程序。GitHub（github.com）和 PyPI（pypi.org）提供发行文件与软件包。系统尚未安装 uv 时，安装程序从 astral.sh 获取 uv，并提供 docs.astral.sh 上的帮助。
- 模型文件。Hugging Face 使用 huggingface.co，并通过 hf.co 域名下的主机分发文件。

</details>

自行添加的插件访问你为其授权的数据源。工作区开始下载模型之前关闭联网，可阻止该次下载。单独安装模型须另行授权联网。

公开数据请求可包含证券代码、公司名称、日期及搜索词。从 0.3.3.1 起，点名公司、基金或指数，即同意为本次回答获取相关公开数据。此前拒绝联网或已关闭联网的设置继续有效。一次提问涉及的公司中，如果有超过 20 家在本机没有行情，本次不会获取这些公司的行情。回答与活动记录会说明获取内容及依据。同意在本次回答结束时失效。

行情来自 Yahoo Finance。该来源暂时无法提供数据时，仅向 Market History 发送美股证券代码以取得日收盘价。

点名公司的提问可读取该公司的 SEC 财务数据及公告目录，也可读取该公司最多五份公告的正文，用于引用原文；正文不会保存。其他读取公告的情形，例如审阅或检索整份名单，须另行取得同意。

首次使用、每日更新、准备整份股票池、在首次使用之外下载模型、使用自有或需要密钥的数据源，以及导出或分享你的资料，均须先取得同意。参见[授权原文和试用规则](../../reference/telemetry-configuration.md#workspace-network-and-consent)。

<a id="native-export-and-readings"></a>

<a id="what-does-my-agent-app-see"></a>

## 别人能看到我的持仓和研究数据吗？ {#who-can-see-my-portfolio-and-research-data}

可访问工作区文件的人可以查看你的持仓。智能体应用可将你的提问、工具输出及为回答而读取的研究资料发送给其模型，其中可能包括持仓。传输适用该应用的隐私条款。应用也可自行搜索网页。AlphaLattice 的联网设置控制本产品访问数据源的行为。如需控制应用发送的内容，请在该应用中设置。

<a id="what-is-kept-of-your-agents-usage"></a>
<a id="separate-launch-counter"></a>

<a id="what-stays-here-and-for-how-long"></a>

## 会记录我用了什么功能、问了什么问题吗？ {#does-alphalattice-record-what-i-ask-or-what-i-use}

AlphaLattice 的原生会话用量读取从不读取或存储会话提示词或工具文本。工作区保留数值型用量、时间和归属信息。关闭读取后，此前的用量与活动记录仍可查看。具体字段及设置见[会话用量与独立启动计数器](../../reference/telemetry-configuration.md#native-export-and-readings)。

本地命令历史按输入类型保留适用的内容。脚本与其输出随关联研究保留。没有关联研究时，默认保留七天。保存范围设有上限，并移除凭据。详见[本地历史与导出设置](../../reference/telemetry-configuration.md#optional-trace-export)及[本地数据与备份](data-and-care.md)。

<a id="turn-the-network-off"></a>
<a id="privacy-controls"></a>

## 如何关闭？ {#how-do-i-turn-it-off}

1. **数据请求与每日更新。** 可在**设置**中关闭工作区联网，或对智能体说「关闭 AlphaLattice 的网络」。SEC 数据的获取将在下一次请求前停止，首次使用时开启的每日更新也会关闭。正在取数的更新会完成当前阶段，取消相应任务可停止。已保存在本机的数据仍可使用。
2. **会话用量读取。** 可在**设置**中关闭工作区的**用量读取**。此项默认开启。仅需关闭本次会话时，可使用[会话设置](../../reference/telemetry-configuration.md#privacy-controls)。应用自身的会话存储由应用控制。
3. **追踪数据导出。** 如已配置导出，请移除接收端点并重启工作区服务。设置项见[导出参考](../../reference/telemetry-configuration.md#optional-trace-export)。智能体应用的模型连接及网页搜索由该应用设置。
