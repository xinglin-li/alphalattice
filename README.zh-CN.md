# AlphaLattice

[English](README.md) | 简体中文

[![许可证](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.14-3776AB.svg)](docs/public-source/getting-started.md)
[![uv](https://img.shields.io/badge/uv-locked-261230.svg)](docs/public-source/getting-started.md)
[![Mentioned in Awesome](https://awesome.re/mentioned-badge.svg)](https://github.com/wilsonfreitas/awesome-quant)

**提出指定日期的研究组合请求，在同一工作区查看持仓、来源证据和已记录的审阅。**

![示例运行（example run）：从已记录的请求、活动进展到指定日期的研究持仓，采用剪辑后的画面顺序。](docs/assets/readme/sentence-to-result.gif)

*示例运行（example run）使用合成数据：请求查看已有结果、活动记录与指定日期的持仓，画面经过裁切和剪辑。*

告诉你的 Claude Code 或 Codex 代理，你想研究什么。代理通过 AlphaLattice 运行量化研究、核查来源证据，再把结果交给研究委员会讨论。你可以在编程应用的内置浏览器中查看进展和结果。

研究计算遵循每项结果声明的信息截止时间。市场名单使用当前上市公司，报告会说明由此带来的幸存者偏差，以及历史行业和价格记录的局限。验证运行会检查前视偏差。委员会可以不认可某项结果。AlphaLattice 在本地运行，并且开源。

## 0.2.15.2：现已提供

**当前版本为 0.2.15.2。** 它照顾的是刚开始用的人：首次使用做到一半，下次打开会接着做完；报告一打开，先说你最该知道的事。可以直接打开 0.2.15.1、0.2.15、0.2.14 或 0.2.13 的数据根目录和研究工作区。

[0.2.15.2 发行说明（英文）](docs/public-source/release-notes.md#02152)

<a id="two-ways-to-use-alphalattice"></a>

## AlphaLattice 的两种使用方式

1. **首次使用：在新文件夹中开始。** 把上面的研究意图，或 `Positions for <date>, reviewed.`，发给 Claude Code 或 Codex 代理。代理准备数据和策略，生成指定日期的研究仓位，再完成审阅、委员会讨论和报告。

   代理会问一次：是否允许 AlphaLattice 为每日更新持续开启这个工作区的网络，用于获取市场数据和默认预算内的 SEC 文件（每家发行主体 3 份、每份至多 10 MB，总计 600 份、总体积 3 GB）。首次使用无需等待你的回答即可继续。同意后，许可持续有效，直到你要求停止；联网时会作出披露，自动更新也不例外。活动记录可用时会记录联网情况，观测缺口也会注明。

   首次使用会召开该日期的投资委员会，待讨论结束后再完成目标。代理还会问今后的每日更新是否要召开委员会。你可以在对话中决定或更改设置，例如说 "Stop convening the committee on daily updates." 在你回答前，后续更新会给出组合经理对已审阅仓位的看法，并提供召开委员会的选项。关闭这项设置后，尚未召开委员会的后续日期默认给出组合经理的看法。你仍可以要求在某个日期召开，已经召开的委员会也会继续到报告。首次使用可以在等待你回答这项设置时继续。

2. **每日更新：在同一文件夹中开启新会话。** 发送 `Positions for <next session>, reviewed.` 代理使用已安装的策略和你持续有效的联网许可，更新数据并生成该交易日经过审阅的研究仓位，遵循你的每日委员会设置。它在首次使用的工作区中继续，因此换一个较晚的日期不会再启动一次首次使用；只有属于你的决定才会向你提问。如果首次使用还没做完，这次会话会先为它自己的日期做完。

## 查看一次示例运行

![某日报告的首屏：结论为通过，三只持仓有异议；下面依次是要留意的持仓、谁提出异议、占比最大和变动最大的持仓，以及已查的比例。](docs/assets/readme/report-1280-zh.png)

*示例运行（example run）使用合成数据：公司均为虚构，报告打开就先给出结论。*

![英文工作台的示例首页，显示指定日期的研究持仓及其来源。](docs/assets/readme/home-1280.png)

*示例运行（example run）使用合成数据：首页集中显示持仓日期与结果的来源。*

![英文工作台中已保存的风险研究，显示输入区间与诊断结果。](docs/assets/readme/research-1280.png)

*示例运行（example run）使用合成数据：已保存的风险研究显示其输入区间与诊断结果。*

![英文工作台中示例研究工作区的历史视图。](docs/assets/readme/activity-1280.png)

*示例运行（example run）使用合成数据：历史视图列出已记录的任务与更新。*

<details>
<summary>在较窄窗口中查看同一次示例运行</summary>

![示例首页在 900 像素宽浏览器窗口中的布局。](docs/assets/readme/home-900.png)

*示例运行（example run）使用合成数据，浏览器窗口宽度为 900 像素。*

</details>

## 安装并启动

在选定的目录中执行这条 PowerShell 命令，它会[从 PyPI 安装 0.2.15.2](https://pypi.org/project/alphalattice/0.2.15.2/)。

```powershell
if (-not (Get-Command uvx -ErrorAction SilentlyContinue)) { throw 'Install uv / 安装 uv https://docs.astral.sh/uv/getting-started/installation/' } else { & { $priorRoot = $env:ALPHALATTICE_DATA_ROOT; try { $env:ALPHALATTICE_DATA_ROOT = Join-Path $PWD.Path 'alphalattice-data'; uvx --isolated --python 3.14 --from alphalattice==0.2.15.2 --with-requirements https://github.com/xinglin-li/alphalattice/releases/download/v0.2.15.2/alphalattice-runtime-requirements.txt --overrides https://github.com/xinglin-li/alphalattice/releases/download/v0.2.15.2/alphalattice-runtime-overrides.txt alphalattice --workspace ./alphalattice-workspace serve --no-browser } finally { $env:ALPHALATTICE_DATA_ROOT = $priorRoot } } }
```

[安装并启动](docs/public-source/install.md)提供 macOS 和 Linux 命令及 Claude Code 插件的用法。
你也可以把本仓库链接和研究意图交给智能体。

<a id="before-you-start"></a>

## 开始之前

- **uv：** 请先[安装 uv](https://docs.astral.sh/uv/getting-started/installation/)。上面的命令通过 uv 启动 AlphaLattice，首次运行时会下载 Python 3.14 和固定版本的发布包，需要联网。
- **环境：** Windows 是受支持的平台。0.2.15.2 源码检出和安装包使用 Python 3.14、uv 和锁定依赖，配合 Claude Code 或 Codex。在 Linux 和 macOS 上，CI 检查安装和离线首次使用；其他使用场景尚无保证。在 macOS 上，请安装 OpenMP 运行库：

  ```bash
  brew install libomp
  ```
- **时间：** [0.2.15 发行说明（英文）](docs/public-source/release-notes.md#0215)记录了同一台 Windows 台式机上的实跑结果。首次使用到投委会报告，Claude Code（Haiku）用时 **28.6 分钟**，代理使用费为 **$1.62**；Codex（GPT-6 Luna）用时 **40.9 分钟**，费用为 **$0.34**。次日 Daily 从启动到报告完成，Claude Code 用时 **12.3 分钟**，费用为 **$0.50**；Codex 用时 **12.6 分钟**，费用为 **$0.07**。两种工具各运行一次。
- **磁盘和内存：** 首次使用会控制在 Host 的 **10 GB** 内存预算以内；0.2.15 实测中采样到的峰值为 **7.44 GB**。请为安装工具、数据根目录和工作区预留磁盘空间，并给操作系统和编程应用留出内存。
- **依赖包下载：** 锁定的检索依赖包在首次使用的联网许可下安装，包括软件包缓存为空的机器。该许可涵盖安装，无需另问一次下载问题。
- **代理费用：** Claude Code 或 Codex 的使用权限和用量费用独立于 AlphaLattice，具体以提供商条款为准。

安装、下载和各步骤所需的权限，见[入门指南](docs/public-source/getting-started.md)和[设置流程](.agents/skills/alphalattice-research/references/operating.md)。

## 升级

从 0.2.15.1、0.2.15、0.2.14 或 0.2.13 升级到 0.2.15.2 可以原地进行。自 0.2.10 起内部摘要使用带前缀的 BLAKE3，因此更早版本的数据根目录、工作区和备份会被拒绝打开或恢复。请保留原版本，以便读取这些记录。具体步骤见 [0.2.10 升级指南（英文）](docs/public-source/upgrading.md#start-with-fresh-data-on-0210)。

自 0.2.10 起，后台 Host 在没有待处理工作时，空闲 15 分钟后会停止。单次启动可加 `--resident` 使其常驻，也可设置 `ALPHALATTICE_HOST_RESIDENT=1`，让以后启动的 Host 常驻。详见 [Host 常驻设置（英文）](docs/public-source/cli.md#background-host-residency)。

从 0.2.15.1、0.2.15、0.2.14 或 0.2.13 升级时，请按[原地升级步骤（英文）](docs/public-source/upgrading.md#upgrade-from-02151)停止旧版 Host，再用同一个数据根目录和工作区启动 0.2.15.2。
从 0.2.10 之前的版本升级，请使用新的数据根目录和新的工作区；原数据根目录、工作区和备份请与原版本一起保留，原版本仍可读取它们。
如果命令拒绝且按提示仍无法解决，先用 `alphalattice problem report --output "<workspace>/output/<session>/report.json"` 生成报告，检查后再提交 GitHub issue。代理发送前会先征得你的同意。

<a id="why-alphalattice"></a>

## 为什么使用 AlphaLattice

- **完整的研究流程。** 数据准备、量化研究、组合构建、证据审阅和委员会讨论都在同一工作区中进行，最后形成交付报告。证据审阅在各个检查点之间由 Host 自行推进，只有在需要分派给专家的任务、需要你决定的问题或审阅已发布时，才会回到你的代理。
- **可以核查的证据。** 查看组合审阅所用的来源段落、信息截止时间和审阅覆盖范围。
- **可以追溯的分歧。** 异议、限制和委员会最终裁定保留在记录与报告中。
- **能从你的纠正中学习的代理。** 目标完成后，代理会提议记录这次工作的经验。你的纠正按原话保留，并注明原因和应用方式。这些笔记存放在你自己的 `.alphalattice/user/` 层中，版本升级不会覆盖。下一次会话开始前会先读取它们。
- **可扩展的因子和模型。** 通过注册表和经过检查的[扩展流程](docs/public-source/extending.md)，加入因子与 Alpha 模型。

<a id="a-worked-example"></a>

## 一个完整示例

一次已完成的运行要求从公开数据构建经过审阅的 Trend Rebound 策略，并给出 2026-09-11 的研究仓位。

1. **研究。** 代理准备公开来源数据，运行策略的模型研究和风险研究。
2. **指定日期的仓位。** 构建组合，交付所要求日期的研究仓位及风险评估。
3. **证据审阅。** 证据分析师阅读准备好的、在信息截止时间前可获得的来源材料，首席风险官（CRO）评估他们的发现。
4. **委员会讨论。** Alpha、Risk、CRO 和主导代理讨论该日期的结果，保留异议与主导代理的裁定。
5. **报告。** 交付内容汇集仓位、风险、审阅覆盖范围、引用和成员的已记录意见。

报告同时保留了结果与保留意见：审阅覆盖的是通过来源检查、且在截止时间前可获得的文件；成员指出了预测支持、流动性和容量证据的限制。

<a id="historical-research-views"></a>

### 历史研究视图

**账簿（book）**是记录了持仓与结果的研究组合。对于已安装的策略，它记录的是策略的历史重放。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/research-performance-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/research-performance-light.png">
  <img src="docs/images/research-performance-light.png" alt="Trend Rebound Book 从 2023-10-02 到 2026-09-08 的历史研究表现。" width="1280">
</picture>

*Trend Rebound Book 在 2023-10-02 至 2026-09-08 期间的历史研究表现，来自策略重放。*

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/research-positions-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/research-positions-light.png">
  <img src="docs/images/research-positions-light.png" alt="Trend Rebound Book 在 2026-09-08 的历史行业敞口和重放持仓。" width="1280">
</picture>

*2026-09-08 的行业敞口和历史重放权重。*

**Rebound Return Book** 和 **Trend Rebound Book** 是已安装的策略：可以直接使用的策略定义，激活后能够生成指定日期的仓位。它们与探索性研究的组合不同。[研究流程](docs/public-source/research-flows.md)介绍了这两条路径。

请阅读每项结果的信息截止时间、覆盖范围与使用限制。如果输入来自当前成分股快照，较早时期的成分以最初那组证券回填，后续增删则遵循已记录的观测。这并不是对历史指数成分的完整重建。查看表现时，也应一并阅读报告中的幸存者偏差限制、行业回填和历史来源可用性说明。

<a id="follow-the-work"></a>

## 查看工作进展

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/research-conversation-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/research-conversation-light.png">
  <img src="docs/images/research-conversation-light.png" alt="较早一次运行的会话对话，显示证据审阅的分派、回答和已接受的提交。" width="1280">
</picture>

*较早一次运行中记录的证据审阅分派、回答与接收结果。*

- **工作台。** Host 已在运行时，执行 `alphalattice --workspace <workspace> workbench link` 可获取新的单次浏览器链接。在**目标**中查看时间线、对话和结果，在**历史**中查看保存的研究与审阅，在**团队**中查看会话和用量。审阅页面说明哪些检查通过、还缺什么，以及结果可以如何使用。
- **首次使用的授权。** 你的一句话会打开一个目标，并从打开起的 24 小时内授权代理执行特定步骤：准备数据、按已声明的规则处理数据问题、开启准备所需的网络、在默认预算内设置证据审阅，并激活策略已完成的账簿。代理会报告每项操作。
- **授权何时结束。** 首次使用的委托在目标提交被接受、目标被放弃或 24 小时到期时结束。仅由这项委托开启的网络也随之关闭。独立的持续许可见 [AlphaLattice 的两种使用方式](#two-ways-to-use-alphalattice)。
- **你的控制权。** 通过代理或在**组合**页面停止策略。停止目标与取消任务是不同的控制操作。指南列出了[只有你能作出的决定](AGENTS.md#what-only-a-person-decides)。
- **Host 边界。** 代理安装 AlphaLattice 后，在同一会话中继续。专家的工具限制通过各自的指令生效；源代码检出目录中的会话还会加载宿主的项目配置。在 Claude Code 中用 `cd <checkout>; claude`，或在 Codex 中用 `codex -C <checkout>` 启动会话，并按[代理指南](AGENTS.md)完成宿主设置与检查。
- **语言。** 工作台提供英文和中文。CLI 的详细信息可使用 `--lang zh`，例如 `alphalattice workspace show --lang zh`，缺少中文时回退到英文。

<a id="guides-and-care"></a>

## 指南与维护

| 指南 | 内容 |
| --- | --- |
| [入门](docs/public-source/getting-started.md) | 安装和首次使用前的准备。 |
| [CLI](docs/public-source/cli.md) | 阅读回答，继续保存的请求。 |
| [研究流程](docs/public-source/research-flows.md) | 研究、组合与审阅的完整路径，以及如何[检索和记录研究经验](docs/public-source/research-flows.md#reuse-lessons-from-research)。 |
| [代理](docs/public-source/agents.md) | 目标、会话与专家工作。 |
| [扩展](docs/public-source/extending.md) | 开发并检查因子和模型。 |
| [数据与维护](docs/public-source/data-and-care.md) | 更新、检查、备份与恢复工作区。 |
| [隐私](docs/public-source/privacy.md) | 用量记录的内容、如何关闭读取，以及如何配置可选的追踪导出。 |
| [下载与数据条款](docs/public-source/third-party-and-data.md) | 模型和数据来源的条款。 |

[指南索引](docs/public-source/README.md)链接了其他参考页面。

通过[备份并恢复](docs/public-source/data-and-care.md)到新目录，保留已保存的记录及其完整性检查。每个数据根只运行一个 Host；第二个会按名称被拒绝，[存储（英文）](docs/public-source/data-and-care.md#storage)说明接下来怎么做。[隐私说明](docs/public-source/privacy.md)介绍用量记录及其开关。

<a id="this-release-and-where-it-is-going"></a>

## 本次发布与后续方向

**当前版本为 0.2.15.2。** [0.2.15.2 发行说明（英文）](docs/public-source/release-notes.md#02152)

每个次版本提前规划范围；发行说明列出已运行的检查、已测工作负载和仍未证明的限制，期间的补丁让当前版本更顺畅。各版本借鉴已在其他地方得到验证的方法，并按 AlphaLattice 自身的规则调整：按日期限定的输入、封存的结果，以及你的决定权。

后续 0.2.x 补丁按顺序如下。每个补丁只有一个主题，并按既定预算公布实测的时间、磁盘和内存：

- **0.2.16：为 0.3 打基础。** 记录每天的仓位和评审，等结果出来再补记，为每日监督做好准备。

后续次版本：

- **0.3 每日监督："watch my strategy; tell me only what matters."**
  - 在每日数据健康检查之上，采用 Alphalens 的因子监测术语：IC、衰减和换手率。
  - 用 CUSUM 和 EWMA 控制图标记漂移，没有异常的日子保持安静。
  - 每天最多一份摘要。
  - 按 GIPS 原则，保留按发布时原样记录的前向仓位，与回测分开。
  - 用命中率和 Brier score 评估代理判断。
  - 每日运行由操作系统自身的调度器安排。
- **0.4 代理研究："search for a better model, honestly."**
  - 自动搜索之前先建立过拟合防护：每项结果报告尝试次数、经折减的夏普比率、回测过拟合概率，并使用锁定的留出集及按时间排序、带清除区间的验证。
  - 随后使用 Optuna 搜索、采用 scikit-learn 估计器形式的模型，以及按 101 Formulaic Alphas 命名的特征。
- **0.5 你自己的策略："use my tickers and schedule; add my risk model or data
  source."** 扩展通过注册表加入。风险方法采用 `sklearn.covariance` 的形式，数据来源采用类似 Airbyte 的连接器契约：spec、check、discover、read。
- **更远期的提议：**
  - 按当时已知版本提供的宏观数据（ALFRED vintages）、按向 SEC 提交时的数据读取的公司基本面，以及经许可获取的新闻；
  - 基于类似 CRSP 的数据模型，开展不受幸存者偏差影响的研究；
  - 用风险预算和层次风险平价，将多个策略组成一个组合；
  - 在你的边界内，以 Black-Litterman 形式作出委员会调整；只有前向记录表明委员会带来价值时才构建；
  - 保持所有面向代理的接口可用的稳定版 1.0；
  - 日内执行日程。

下一个次版本的预览会先进入 `next` 分支。欢迎通过 [issue](https://github.com/xinglin-li/alphalattice/issues) 告诉我们你的需要：0.5 之后的方向由实际使用 AlphaLattice 的人的请求决定。

<a id="tell-us-where-you-got-stuck"></a>

## 告诉我们你在哪里遇到了问题

[提交 issue](https://github.com/xinglin-li/alphalattice/issues)，附上运行的命令、预期行为和收到的回答。请隐去私人数据与凭据。欢迎贡献代码：较大的改动请先开 issue 讨论范围，第一次提交 PR 时需在线签署贡献者协议，详见 [CONTRIBUTING](CONTRIBUTING.md)。安全漏洞请按 [SECURITY](SECURITY.md) 的说明私下报告。

<a id="about"></a>

## 关于

Last checked: 2026-12-22 against 0.2.15.2 at develop `a694bb399a472e9a47a148291780dd2413a8bd55`

[设计原则](docs/public-source/design-principles.md)解释了代理、软件和用户如何分工。

由 Xinglin Li 创建并维护：[LinkedIn](https://www.linkedin.com/in/xinglin-li-381571139/) 或 [xinglin789@outlook.com](mailto:xinglin789@outlook.com)。项目决策和贡献署名见[治理说明](GOVERNANCE.md)，贡献协议与流程见[贡献指南](CONTRIBUTING.md)。

<a id="verify-a-source-checkout"></a>

## 验证源代码检出目录

运行 `uv sync --locked --all-extras` 后，在运行[公开检查](CONTRIBUTING.md)前，使用 `uv run python scripts/build_local_web_ui.py --product` 构建 Local Web。测试会在会话开始时检查构建产物，缺失或过期时构建一次；构建失败则测试运行失败。

<a id="development-history"></a>

## 开发历史

AlphaLattice 自 2026-08-06 起进行私有开发。公开提交承载从该开发仓库导出的已交付变更，发布版本则交付相应的版本成果。

<a id="disclaimer"></a>

## 免责声明

AlphaLattice 生成研究结果，不生成订单，也不执行交易。历史研究不是投资建议，也不承诺未来收益。完成审阅只表示发现和限制已被记录，不构成交易推荐，也不保证科学有效性。

软件采用 [Apache-2.0](LICENSE) 许可证；[NOTICE](NOTICE) 记录第三方材料。获取的数据和下载的模型包仍适用各自的[条款](docs/public-source/third-party-and-data.md)。软件许可证不授予数据许可。代理的使用权限与用量费用以提供商条款为准。
