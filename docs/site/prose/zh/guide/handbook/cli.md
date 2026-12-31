# 使用命令行

格式是 `alphalattice <noun> <verb>`。智能体用同样的命令操作 AlphaLattice，你也可以自己在终端运行。

多数命令需要工作区的服务（Host）。服务负责执行工作区的任务，任务状态也保存在服务中。需要服务的命令发现没有服务应答时，会启动一个已初始化的工作区的服务；之后的命令复用它。

## 常用命令

| 你想做的事 | 命令 | 详见 |
|---|---|---|
| 用一句话找到命令 | `alphalattice search docs "这组持仓有多大风险"` | [用一句话找到命令](#ask-the-product-in-a-sentence) |
| 查看工作区的状态和下一步 | `alphalattice workspace show` | [让命令找到工作区](#workspace) |
| 在浏览器中打开工作台 | `alphalattice --workspace <workspace> workbench link` | [在浏览器中打开工作台](#open-the-workbench) |
| 看一个已完成的示例 | `alphalattice demo`（不需要工作区、服务、网络或智能体） | [打开已完成的示例](#the-example-workspace) |
| 让服务常驻 | `alphalattice serve --detach --resident` | [让服务在后台保持运行或自动停止](#background-host-residency) |
| 停止服务 | `alphalattice host stop` | [让服务在后台保持运行或自动停止](#background-host-residency) |
| 等待一项任务结束 | `alphalattice task show <id> --wait --max-wait 540` | [等待任务，并认识文档上限与单位](#waits-document-limits-and-units) |
| 读取保存的回答 | `alphalattice answer show --file "answer.json" --list-sections` | [保存回答，并从它继续](#saved-answers-and-live-continuations) |
| 设定策略的上限 | `alphalattice strategy set-limit --largest-name 0.1` | [设定每个策略都要遵守的上限](#keep-every-strategy-inside-your-own-limits) |
| 检查策略是否仍与历史相符 | `alphalattice strategy watch` | [检查运行中的策略是否仍与历史相符](#see-whether-it-still-does-as-its-history-did) |
| 查看或修改联网设置 | `alphalattice network show`，`alphalattice network set --enabled false` | [设定数据日期与联网授权](#dates-and-network-permission) |
| 查看并清理存储 | `alphalattice storage reclaim` | [查看并回收存储空间](#inspect-and-reclaim-storage) |
| 列出已安装的能力 | `alphalattice plugin list` | [查看与运行已安装的能力](#installed-capabilities) |

## 常用选项

下列选项在大多数命令中都可用。全局选项可以放在名词前，也可以放在动作后。

| 选项 | 作用 |
|---|---|
| `--workspace <dir>` | 指定工作区的文件夹。省略时，使用本会话绑定的工作区。 |
| `--data-root <dir>` | 只对这一条命令和它启动的服务生效，代替环境变量 `ALPHALATTICE_DATA_ROOT`。必须是绝对路径，首尾不能有空白。重复给出时，最后一个生效。 |
| `--view <视图>` | 输出视图：`compact`、`full` 或 `summary`。详见[保存回答，并从它继续](#saved-answers-and-live-continuations)。 |
| `--goal <id>` | 目标命令的目标 ID；或本次请求为之工作的目标（当智能体会话尚未选定目标时）。 |
| `--lang zh`（或 `--lang en`） | 说明文字的语言。选 `zh` 时，缺少的部分回退到英文；代码、字段名和授权不变。 |
| `--output <文件>` | 把完整回答保存为 JSON 或 YAML 文件。 |
| `--section <dotted-path>` | 只显示回答的一部分。 |
| `--from <answer.json>` | 按保存的回答重复读取，或从它继续下一步。 |
| `--list-sections` | 列出保存的回答中可用的区段。 |
| `--list-next` | 列出保存的回答中可执行的操作。 |
| `--choices <file>` | 提供模板中缺少的值。 |
| `--wait` | 等待任务结束。 |
| `--max-wait <秒>` | 限定等待的秒数。等待超时后，任务仍会继续。 |
| `--request-timeout <秒>` | 一次 HTTP 交换从连接到应答的时长上限，默认 120 秒。 |
| `--help` | 列出一条命令的全部选项。 |

## 指定工作区 {#workspace}

智能体会话在操作某个工作区后，会绑定到它，之后的命令可以省略 `--workspace`。自己在终端运行时，每条命令都要加上它，放在最前或最后都可以：

```powershell
alphalattice --workspace "<dir>" workspace show
alphalattice analyze look NVDA --help
```

没有写明时，命令会被拒绝，代码是 `local_client.workspace_unbound`。

```powershell
alphalattice workspace show
```

`workspace show` 会给出 `intents`。每个回答顶层的 `next_action` 和 `next_requests` 决定下一步；嵌套的提示只说明它所在的那一部分。返回的命令都是完整的请求，模板仍需填写 `choose` 字段。帮助和 `operation list` 只描述已安装的操作，不授予任何权限。

[命令参考](commands.md)按帮助分组列出操作表中的全部命令。CLI 的顶层帮助还列出常用路径和全部帮助分组。[入门说明](getting-started.md)介绍安装；[智能体指南](https://github.com/xinglin-li/alphalattice/blob/main/AGENTS.md)规定操作流程，以及哪些决定由你作出。

### 指定数据根目录

只给 `--workspace` 时，已有工作区使用它记录的数据根目录。如果显式的 `--data-root` 与之冲突，删掉它再重试。

### 在 Windows 的 Codex 中启动服务

- 在 Codex 打开的文件夹下新建工作区（例如 `workspaces/my-research`）时，命令默认使用该文件夹下的 `alphalattice-data`。显式给出的数据根目录优先。
- 其他未绑定的 Windows 启动，如果使用了重定向的沙箱配置文件，会要求你给出显式的数据根目录，并在能识别出普通用户位置时提供它。
- 显式或隐式的启动，都会在启动前被拒绝。回答会点名 MCP 工具 `serve_workspace` 及其参数（见[让 MCP 客户端调用 AlphaLattice](#mcp-over-stdio)）。服务就绪后，重试触发启动的那条操作。
- 回答中给出的命令使用你安全的启动前缀。带凭据的 uvx 命令行（例如带签名的包地址）不会重复给出，相应的建议改用环境中的 `alphalattice`。

## 设定研究的策略搜索

在传给 `goal open` 的文件中，可以声明研究目标的策略搜索：

| 字段 | 填写什么 |
|---|---|
| `search.versions` | 你计划尝试的版本数。 |
| `search.lead_that_matters` | 相对比较的年化领先，以百分点计。 |
| `search.ends_when` | 你的停止条件。 |
| `search.names`（可选） | 你计划检验的文件或哈希。 |

检验会报告剩余可尝试的版本数，以及尚未提供的指定文件。超过上限时，用 `strategy judge --search-overrun-reason` 给出理由。结束一个已有检验版本的搜索时，把确切的尝试 ID 写入提交内容的 `rests_on` 字段；如果结论不依赖任何一次尝试，写 `none`。

## 试用与中断后的恢复

对智能体说“给我看五分钟试用”，或者在你的项目中自己运行 `alphalattice tryout run`，即可在它自己的编号工作区中打开或继续试用。另一个工作区的服务持有数据根目录时，命令会报告 `data_layer.host_running`，并给出可用的下一步。

服务达到内存上限或中止时，下一个服务会通过 `recovery show` 保留被中断的任务。`recovery run` 把任务交还给它的工作进程时，`previous_stop` 给出先前的失败代码及其原因。

读回一个已发布的激活时内存耗尽，回复仍为 `ACTIVATED`。`manifest_readback` 或 `date_readback` 字段会指出被拒绝的分配。

## 用一句话找到命令 {#ask-the-product-in-a-sentence}

知道想做什么、却不知道命令时，直接把它说出来：

```powershell
alphalattice search docs "how much could I lose with these positions"
```

也可以用中文提问，例如 `alphalattice search docs "这组持仓一天最多可能亏多少"`。在对话里同样可以这样问：“哪条命令能看这组持仓的风险？直接帮我运行。”

回答最多列出三项，最接近的在前。它可能是：

- 文档中的一节；
- 一组命令；
- 某个拒绝的解决办法；
- 一条知识条目。

第一条命令附有必填的字段和一个可以直接使用的调用示例，其余命令各用一行说明。每条命令都说明会不会改动内容、由谁决定。每组命令说明它不回答什么，以及这类问题应当去哪里。为智能体编写的说明中如有一节讲到这一步怎样完成，它紧跟在最接近的一项之后，以英文给出。中文、英文和拒绝代码都可以用来查询。

直接用命令的名字查询，回答只有这一条命令：它接受的全部字段、一个示例、由谁决定，以及下一步。

```powershell
alphalattice search docs "strategy judge"
```

服务已在运行的工作区中，回答还会附上最多两条本工作区的经验，每条标明已验证或未验证。与知识条目并列时，附上的是同一主题的经验；其中被后续工作证实的那条，排在知识条目之前。

也可以按知识条目的名字查询：

```powershell
alphalattice search docs "trap/best-of-many"
```

### 询问产品本身

有关 AlphaLattice 的问题，例如“我的数据会被传出去吗”，会找到文档中回答它的那一节，语言与提问一致。文档随安装的版本提供，查询时不需要联网。`says` 是这一节的原文，`address` 是它的网址，`version` 是对应的版本。内容较长时，按 `rest_by_search` 继续查询：

```powershell
alphalattice search docs "https://alphalattice.dev/docs/zh/guide/handbook/privacy/#workspace-network-and-consent"
```

### 查看知识目录

产品附带一份[知识目录](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/knowledge/known.py)。其中的测试方法说明哪种测试适合某个问题、如何解读结果，以及结论在哪里止步。每条知识条目包含以下内容：

| 项目 | 内容 |
|---|---|
| 主张 | 这一条主张什么。 |
| 后果 | 忽略它会有什么后果。 |
| 做法 | 应该怎么做。 |
| 失效 | 它在哪里会失效，有哪些反对的证据。 |
| 来源 | 来源，以及核对的日期。 |
| `use` | 做这件事的命令。 |
| `see`、`also` | 其他条目。按条目名或因子名查询即可。 |

回答没有足够空间容纳整条中文条目时，它会以英文给出。与其他内容并列出现时，它可能只给出主张，以及这一主张所依据的测量或论文；也可能只给出名字，放在 `more` 中。按名字查询，即可读到全文。

### 查看数字是怎样算出的

数字的计算方法同样可以查询。按名字（例如 `loss_one_day_in_twenty`）、按方法的名称，或用自然的说法询问都可以。记录说明这个数字是什么、如何算出，包括代码所用的数值、论文、假设条件、失效的情形，以及那时该怎么做。

| 字段 | 内容 |
|---|---|
| `given_by` | 每条给出它的命令、在那里给出的字段，以及给出的时机。 |
| `word` | 询问工作台或报告中某个词的意思时（例如“无法判断是什么意思”），先用一句话说明含义，并列出显示它的页面。 |
| `worked_out_by` | 一个字段可以用多种方法算出时，列出每种方法、对应的命令，以及各自的使用时机。 |
| 公式与库对象 | 回答有足够空间时给出：公式（附各字母的含义）、库的对象，以及它的核对依据。空间不够时先省略。数字是什么，以及如何算出，始终保留。 |

查询不需要服务和工作区，不启动任何东西，不改动内容，也不向本机之外发送任何信息。它按词和含义搜索。检索模型安装之前，它只按词搜索；`searched_by` 说明用的是哪一种。

### 查看库的参考文档

查询返回方法记录时，`library_reference` 可以给出已安装的库的 API 文档中的一段，或该记录所指的上游指南的某一节。指南的引用会标明其来源版本；API 的引用会标明已安装的版本。

按 API 名称查询时，回答会保留方法的假设、失效条件、替代方案和前提，即使可用的空间会缩短库中的段落。按方法的名称或库对象的完整限定名查询即可。

## 打开已完成的示例 {#the-example-workspace}

`alphalattice demo` 在浏览器中打开一个已完成的示例工作区。它不需要工作区、服务、网络或智能体，也不写入任何文件夹。命令会打印链接。它在 30 分钟内没有读取，或你按下 Ctrl+C 后结束。`--no-browser` 只打印链接，`--port` 指定端口。

示例中的公司是真实的，它的数字根据显示当天的公开数据计算，全部内容都不构成投资建议。每月末的公司、标普 500 指数，以及策略可选的列表都会固定下来，因为背后的每日价格不属于我们可以转交的数据。策略自己的曲线是每日的。被截取的列表会说明保留了多少。

`alphalattice demo show` 完整打印示例的研究：提出的问题、每个尝试过的版本及其被放弃的原因、结论和经验。智能体在工作区的第一项研究之前，会把它当作范例阅读。它不能作为你自己研究的依据。

## 让服务在后台保持运行或自动停止 {#background-host-residency}

自 0.2.10 起，独立运行的服务在没有待办工作时，空闲 15 分钟后停止。在工作台中改动工作区的操作会让服务保持运行；只读取页面的操作不会。服务停止后，仍打开的页面保留它显示的内容，并说明如何重新打开工作台。

驻留的服务在不同空闲时长下的行为如下：

| 情形 | 服务的行为 |
|---|---|
| 驻留的服务空闲 2 分钟 | 释放工作区数据库连接和工作区写入者租约，下一个请求到达时重新打开。 |
| 空闲 30 分钟，或遇到内存压力 | 另外回收空闲的工作进程，并释放历史读取器、已验证内容的缓存和证据审查运行时。它们在下次使用时重新打开或重新填充。 |
| 驻留的服务在运行期间 | 始终保留数据根目录的租约。 |
| 与终端相连的服务 | 默认也会修剪，并继续提供服务。 |

### 设定是否常驻

要为某一次启动保持服务驻留，运行：

```powershell
alphalattice serve --detach --resident
```

| 设置 | 作用 |
|---|---|
| `alphalattice serve --detach --resident` | 只为这一次启动保持服务驻留。 |
| `ALPHALATTICE_HOST_RESIDENT=1` | 之后的启动（包括按需启动的服务）都保持驻留。 |
| `ALPHALATTICE_HOST_RESIDENT=0` | 使用空闲停止。 |
| `--no-resident` | 只为这一次启动使用空闲停止。 |
| 其他值 | 服务启动时被拒绝。 |

这些选择在新服务启动时生效。

### 停止服务

`alphalattice host stop` 开始一个 30 秒的关闭窗口。回复说明服务正在停止时，会列出仍在收尾的任务。服务不能及时给出这份列表时，命令可能拒绝，并说明服务仍持有该工作区的工作。

服务被迫关闭时，它会尝试停止子进程，然后退出。服务日志记录仍在运行的内容、它无法读取的任务，以及它能否确认子进程已经停止。下一个服务会恢复它能够接续的任务；仍需处理的任务，用 `recovery show` 检查。

会启动服务的命令会复用当前版本已在为该工作区服务的那个服务。若旧版本的服务拒绝停止，命令会报告这次拒绝。关闭期间，命令会等待服务的写入者租约，即使服务的发现信息已经消失。若到了截止时间租约仍被持有，拒绝说明会让你在服务完全停止后重试。若另一个工作区持有数据根目录，命令会报告那个服务，并让它继续运行。不启动服务的命令只读取已有的服务。

## 在浏览器中打开工作台 {#open-the-workbench}

在服务已经运行的工作区上执行 `alphalattice --workspace <workspace> workbench link`，然后打开回答中的 `workbench.launch_url`。

- 每个链接只能打开一次；在已打开工作台的浏览器中可以再次打开。
- 需要另一个链接时，再次运行命令。
- 会话已绑定时，可以省略 `--workspace`。
- 这条提示显示在回答中，不写入 `--output` 保存的文件。

`alphalattice workbench show` 说明工作台上打开了什么：每个页面的名称，页面上打开的工作、尝试、任务、策略或公司及其 ID，以及读取它们的命令。最近使用的页面排在最前。策略持有的公司附上页面给出的原因。你说“它”或“这一个”时，智能体会运行这条命令。

页面会把它的地址发给你电脑上的服务，但从不发送你在页面上输入的内容。服务只把地址保存在内存中，不写入任何文件。

`alphalattice workbench open <id>` 在页面上显示一条记录：

- 工作、尝试、任务或策略，给出它的 ID；策略也可以给出名称。
- 页面持有某家公司时，加上 `--company NVDA`。
- 浏览器的后退按钮返回你之前所在的位置。在输入或对话框打开时，页面会在顶部用一行提供这条记录。
命令创建的任务和发布的结果都会显示在工作台中。

## 让 MCP 客户端调用 AlphaLattice {#mcp-over-stdio}

把 MCP 客户端配置为启动已安装的 `alphalattice-mcp` 命令，并带上 `--workspace <dir>`。若省略该参数，则使用当前智能体会话的绑定。在安装路径已加入环境变量的 shell 中，例如：

```text
alphalattice-mcp --workspace /path/to/workspace
```

AlphaLattice 插件通过 uv 启动这个服务器，安装前不需要任何额外步骤：

- 服务器立即连接，列出它的工具，并下载、安装与该回答对应的发行版。
- 此间发出且未给出时限的调用最多等待 45 秒。发行版仍在下载时，回答会说明已到达多少 MB，并要求你再次发出同一调用。
- 下载失败时，只要会话仍然打开，就会重试。
- 之后的会话从 uv 的缓存启动，不需要网络。

### 哪些调用需要应用的批准

| 情形 | 是否需要应用批准 | 说明 |
|---|---|---|
| 专门子智能体发出的调用 | 不接受批准，会被拒绝 | 子智能体总是通过 CLI 发送请求。在后台运行的子智能体无法请你批准 MCP 工具。 |
| Codex 会话中，审查的专门角色提交答复（`bundle_submit`） | 不需要 | 服务写入答复文件。 |
| 首次使用的主智能体自己的后续步骤：`first-use prepare`、`strategy-book controls`、`strategy-book review`、`review continue` | 不需要 | 在所有应用中都通过 `wait_task` 进行。 |
| Codex 中的 `run` 和 `committee_submit` | 不需要 | 与它们在终端中的情况相同。`tools/list` 只告诉 Codex，它们是附加的、本地的操作。 |
| 只有你本人能给出的同意：对网络、数据决定、投入运行的策略、清除存储 | 仍由你决定 | 智能体若不附上你本人的话，AlphaLattice 会拒绝，无论是工具还是命令。 |
| 首次使用主会话的请求 | 只限该次首次使用自己的审查 | 服务只接受它。 |

### 服务器提供的十五个工具

服务器为每个应用提供相同的十五个工具：

| 工具 | 用途 |
|---|---|
| `search_docs` | 询问有关 AlphaLattice 的任何问题，查找对某个需求的命令，或某个拒绝的解决办法。命令自身的词语给出它的字段、由谁决定和调用示例。 |
| `read`、`run` | 用于任何命令，按它的词语和字段调用。`read` 用于读取，`run` 用于启动、记录、改动或导出。 |
| `wait_task` | 等待一项任务，或执行回答给出的多步请求中的一步。 |
| `look`、`compare`、`relate`、`foretell` | 关于公司和持仓的问题。 |
| `data_ask` | 任何一条 SELECT 语句能得到的数字。 |
| `workspace_show`、`goal_show`、`research_update_show` | 查看工作区、目标或数据更新的状态。 |
| `bundle_submit`、`committee_submit` | 提交专门角色的回答，或投委会成员的意见。 |
| `serve_workspace` | 启动工作区的服务。 |

`alphalattice study show <id>` 等同于 `read`，参数为 `{"command": "study show", "fields": {"task_id": "<id>"}}`。

- 调用发送的内容与其命令的那一行所发送的相同，被拒绝的情形也相同。
- 回答中的后续步骤也是调用，列在 `next_requests` 之下。`to_give` 说明还需要填写什么，以及由你还是由当事人来提供。
- 写法略有出入、含义只有一种的调用照常执行：命令前带有 `alphalattice`，字段用了选项的名称或连字符，列表写成 `NVDA,KO`，策略文件写成路径。含义不止一种，或需要猜测你说过什么的调用，会被拒绝。
- 因写法被拒绝时，回答会说明这条命令的用途并给出一个可用的示例，指出这次有误的字段；能够确定改法时，还会给出改好的同一次调用，留出需要填写的位置。你的原话和你的同意始终留空，不会代填。
- 工具调用直接带上文件的全部内容，由智能体写进对应的字段；在终端中，先存成文件，再用 `--file` 传入。
- 调用没有指明可识别的命令时，回答会列出同类命令，并给出一个 `search_docs` 请求。想看某条命令的完整说明和请求格式，用 `read` 调用 `{"command":"schema show","fields":{"operation_name":"experience record"}}`。
- 指定了 `workspace` 的调用，在那里运行、等待并读回回答。每次等待和请求都在其 `deadline_seconds` 内结束。

需要终端的操作会被拒绝，并给出要在终端输入的命令：

- 安装；
- 在 Windows 的 Codex 之外启动服务；
- `demo`、`script run`、`backup restore`、`plugin library`、`problem report`、`tryout run`；
- 命令行读写的文件；
- 超过 540 秒的等待。

上一版本为首次使用的各命令列出的工具，仍会得到回答。

对你提出的问题，仍以它自己的措辞提出，并原样转达，与 CLI 的回答一致。服务器使用工作区已有的服务，并把产品的拒绝作为工具结果返回，附上原始代码和可用的后续步骤。被阻止或取消的任务仍可读取。
服务器的标准输出只承载 MCP 消息，诊断信息写到标准错误。关闭客户端的输入会结束这个标准输入输出会话，并释放任何待处理的服务读取连接。任务状态保存在服务中。

### 在 Windows 的 Codex 中启动工作区

- `serve_workspace` 在 Codex 打开的文件夹内启动或复用工作区的服务，并返回启动命令。其他应用会拿到启动它的命令行。
- Codex 在回合之外运行 MCP 服务器，而回合中的每条命令都在沙箱内运行。因此 Codex 会话中自己的 `serve` 会在启动前被拒绝，并点名这个工具及其参数。
- 服务器选择数据根目录的方式与 CLI 相同。它启动的服务随 Codex 会话结束。
- 从源码检出运行时，已在提供服务的工作区返回 `ALREADY_SERVING` 及其工作台链接。
- 若服务器因为安装位于项目之内而拒绝启动，在你自己的终端中运行回复中的命令。
- 首次使用打开后，不指定工作区的工具为首次使用所记录的工作区提供服务。首次使用未完成时，无论是这里还是通过 `serve` 开始新工作区，都会改为启动那个已记录的工作区。回答中的 `first_use` 给出它的日期，以及继续它的命令。首次使用完成后，指定另一个工作区的启动会被拒绝，并给出已记录工作区的启动方式。
- `serve --new-research` 无论如何都会启动单独的研究。
- `serve --use-this-copy` 把一个复制出来的文件夹设为工作区，以取代它的原文件夹。只有在你同意时才使用它。
- 发行版文件夹的声明写明了它的两个运行时文件及其 sha256。它的首次启动会在首次回答之后下载这些文件的锁定集合，与插件的做法相同。
- 文件改动或缺失时，什么都不会启动，每次调用都会得到原因。
- 从发行版文件夹进行的首次使用会检查该发行版自己的启动器。若检查失败，回复会说明启动器及原因。
- 项目的 Codex 设置会使第一个回合等待服务器。若 Codex 仍未列出 `serve_workspace`，说明它没有启动服务器：请在该文件夹中打开新会话，并在那里发出请求。
- 插件的服务器不需要信任；由项目自身配置设置的服务器，只在受信任的文件夹中启动。
- 若以上两条都已做到，服务器仍无法启动：检查网络，然后打开另一个会话。

### 通过普通 MCP 工具运行组合研究

1. 调用 `run`，命令为 `strategy-book run`，参数为 `spec`。服务接受工作后，保存返回的 `task_id`。对于完全相同的重复请求，会返回其 `result_hash`。
2. 以该 ID 调用 `wait_task`，并给出 `deadline_seconds`（最多 540），即客户端工具超时之前剩余的时间。该工具的等待会短于这个截止时间，并返回服务的最新状态。发送了进度令牌的客户端，会在服务开始并核验工作时收到进度。
3. 超时或断开连接之后，对命令 `task show` 执行 `read`，并使用同一个 ID，查看保留的任务。若要请求取消，对 `task cancel` 执行 `run`。如果服务已停止，先读取 `task show` 查看该任务，再重试 `wait_task`。

### 批准数据问题的补救

用 `issue list` 查找被阻塞的准备工作的具体补救选项。服务提供授权时，`resolve_data_issue` 会返回 `PENDING_APPROVAL`，以及专属于该工作区、由你执行的 `issue delegate` 命令。

1. 用被阻塞准备工作的 `task_id` 申请批准。
2. 你授予后，以返回的 `data_issue_grant_hash` 作为唯一的任务选择器，重复同一选择。
3. 服务会核验授权，并在精确重试时复用决定回执。

在 MCP 客户端中批准一个工具，只授权调用该工具。数据决定则通过 AlphaLattice 本身作出。

若 `wait_task` 或 `resolve_data_issue` 报告 `local_client.workspace_absent`，并提供 `next_requests.retry.mcp_tool`，就用它给出的全部参数调用该工具。重试会保留原来的截止时间或任务选择器，并加上服务器在此项目中找到的工作区。

### 读取大型工具回复

大型工具回复的摘要最多为 8 KiB，并附有 `resource_uri`。在接收它的工作区中，用 `resources/read` 读取该 URI。资源就是原始保存的 JSON 回答，包括它的 UTF-8 字节。

- 运行中的 `step` 打印它的命令会打印的内容，并以这种方式给出完整回答。
- 在不读取资源的应用中，`read` 只给出一部分：命令 `answer show`，`file` 为 `resource_uri`，`section` 为 `omitted_sections` 所列的路径。
- 标准输入输出会话保留最近的八个结果资源，会话结束时它们即失效。

## 看懂回答与拒绝 {#answers-and-refusals}

回答的信封包含 `operation`、`outcome`、`status`、`data`、`failure_code`、`detail`、`next_requests`、`next_commands`、`next_templates`、计时和上下文。观测到时，`session_launches` 统计本会话的 CLI 启动次数，包括帮助和模式的读取。`data` 包含所有者的回答或它的显示版本。

`network_use` 以及活动记录如何记下授权，见[工作区的网络与同意](privacy.md#workspace-network-and-consent)。

拒绝会给出代码、解释和允许的后续步骤。保留其中的引用，并遵循那条后续步骤。

| 结果（`outcome`） | 退出码 | 含义 |
|---|---:|---|
| `OK` | 0 | 读取返回的状态和结果。 |
| `INVALID_INPUT` | 1 | 按指出的请求或声明更正。 |
| `REFUSED` | 2 | 读取允许的后续步骤，或由你作出的决定。 |
| `PENDING` | 3 | 跟进已接受的工作或它的决定。 |
| `NO_HOST` | 4 | 服务没有应答。按回答中指出的恢复方法处理。如果它提供启动和重试，就用它指定的启动器和工作区；如果它提供读取任务，就查看已经发出的工作。 |
| `NO_ANSWER` | 5 | 服务在运行，但回答没有在命令的等待时间内返回。运行 `next_command`：它会读取或继续同一项工作。带键的提交要按原样、用同一个键和同一个回答文件再发一次。 |

被接受的 `bundle submit` 以 `OK`（0）退出。它的 `task_lifecycle` 和给出的任务读取，会报告审查仍在继续进行；`--wait` 可以跟踪这项任务。

分析师和投委会的包（bundle）说明文件 README 使用运行服务的那个安装中经过验证的命令。受管角色的授权与 `bundle` 命令一致。

声明会向已安装的所有者提出请求：

- `@path` 按字段类型读取文本、YAML 或 JSON；`@@` 表示字面的 `@`。
- 布尔值只能是 `true` 或 `false`。重复的 YAML 键和无效的布尔值会被拒绝。
- 已存在的输出路径受保护。例外是没有已获准任务的已保存 JSON/YAML 拒绝记录：重试会替换它，并打印 `output_note`。
- HTML 是报告，不是可以续接的文件。

### 以 HTTP 读取本地服务的拒绝 {#local-host-http-refusals}

HTTP 客户端发送 `Accept: application/problem+json`，即可按 [RFC 9457 问题格式](https://www.rfc-editor.org/rfc/rfc9457.html)收到已登记的拒绝。

| 字段 | 含义 |
|---|---|
| `status` | 与 HTTP 响应的状态一致。 |
| `category`、`reason` | 说明是哪一种拒绝。 |
| `legacy_answer` | 完整的原始回答，包括它的后续步骤。 |

- 已有 HTTP 错误状态的拒绝，保留该状态。
- 没有这一选择加入的请求、成功的任务读取，以及被接受的取消请求，都使用普通的 JSON 响应。
- 服务达到应用容量上限时，会以 HTTP 503 和原因 `local_web.ingress_full` 拒绝新的普通请求。该请求没有执行，待当前请求完成后再重试。停止和取消请求在普通位置被占满时仍可进入。
- 工作台选择加入，并使用原始拒绝的措辞和后续步骤。若某项改动因会话过期被拒绝，工作台会更新会话，并在再次发送之前请你确认。

## 保存回答，并从它继续 {#saved-answers-and-live-continuations}

`--output` 以 JSON 或 YAML 保存完整的所有者回答，两种视图都适用。保存的字段位于文件根部：读取 `position`，而不是 `data.position`。

与所有者的值只有一处不同：导出的报告或已完成的目标中含有页面时，回答会写作 `{"file": "<path>"}`，页面就是同目录下的那个文件。`--view full` 打印的内容相同，`--from` 可以像读取其他回答一样读取它。无法写入的页面会被按名称拒绝。

```powershell
alphalattice analyze compare JPM BAC --since 2023-12-22 --output "compare.json"
alphalattice answer show --file "compare.json" --list-sections
alphalattice answer show --file "compare.json" --section sentence
```

紧凑输出以 `status`、`next_action` 和 `next_command` 开头，原始字段保留在 `data` 和保存的回答中。`--save-declaration` 写出一份可编辑的声明。

### 三种视图各做什么

| 视图 | 行为 |
|---|---|
| `compact` | 省略的路径在 `omitted_sections` 中注明。`--section <dotted-path>` 选择其中一部分显示。`--output` 仍保存完整回答。 |
| `full` | 保留普通回答的完整正文。目标的时间画像仍以紧凑格式显示，并用 `--output` 保存完整正文。 |
| `summary` | 与 `compact` 一样是有界视图，打印长度有上限，见[查看目标各阶段的耗时](#goal-time-profiles)。 |

长工作流会在标准错误中报告请求的步骤。任务等待通过 `current_stage` 报告变化，不增加请求。首次使用会完整保留它的步骤行，并在知道审查路线时尽早说明该路线及其后续步骤。标准输出始终只有一个回答信封。

通过管道输出的中文回答，在 macOS、Linux、Git Bash，以及控制台输出代码页为 65001 的 Windows 中，使用原样的 UTF-8。其他 Windows 管道使用 JSON 转义。紧凑视图的长度上限按 CLI 写出的字节数计算。

更新有发布记录时，紧凑的更新回读保留它的 `summary`：正数权重持仓的数量，以及最多五个主要持仓。其余部分在 `omitted_sections` 中注明，可用 `--section` 读取。

拒绝的 `error_info` 在两种有界视图中都保留其类别、原因和文字。字段违规项放不下时，前面的会完整显示；`field_violations_left` 统计其余的数量，并给出它们的 `--section` 路径。

### 在本地读取保存的完整回答

以下命令不需要工作区、会话或服务：

```powershell
alphalattice answer show --file "<workspace>/output/<session>/answer.json" --list-sections
alphalattice answer show --file "<workspace>/output/<session>/answer.json" --section position
alphalattice answer show --file "<workspace>/output/<session>/answer.yaml" --section result.items.3:6
```

- 快照标记为 `HISTORICAL_SAVED_ANSWER_NOT_REVERIFIED`，并附上它的来源文件。它不做任何新的核验，也从不执行保存的请求。
- 不带区段选项时，原始回答放在 `answer` 之下。两种视图都会完整打印所选的内容，附带引用和声明的单位。
- 本地读取有效时以 `OK` 退出，即使保存的回答记录了被拒绝或待定的工作。
- `--output` 保存完整的快照读取；`--format yaml` 选择 YAML。
- 输入是导出器的 JSON 兼容树，最大 4 MiB。打印的信封、紧凑显示、HTML、YAML 别名、循环引用和非有限数字都是无效的。
- 未知的区段路径返回 `INVALID_INPUT`，并列出可用的区段。

### 从保存的回答继续下一步

`--from answer.json` 按完整的选择重复保存的读取，包括某一天或某一页。明确给出的非目标选择标志优先；不同的任务或目标会被拒绝。对于下一步操作，它采用给出的请求、草案的计划或指定的任务。明确给出的值填充尚未确定的选项，已绑定的字段保持不变。

- `--list-next` 列出可执行的操作。
- `--choices choices.yaml` 提供缺少的值。
- 打印出的模板把每个占位符作为一个参数加引号。运行前，填写所指出的选项，并让每个值保持为一个参数。
- 对于部分填写的对象，保留所示的字段，并添加模板指出的字段。

### 引用与命令怎样显示

紧凑视图把签发的引用缩短为十二个字符，由工作区解析。带标签的 BLAKE3 引用保留 `blake3:` 前缀和十二个十六进制字符。有歧义或未知的引用会被拒绝，并列出候选项。创作者给出的标识符、路径和命令保持完整。`--view full`、`--output` 和 `--from` 保留完整的引用。

运行返回的 PowerShell 命令时，按打印的原样运行，包括引号和调用运算符。含双引号的请求，通过标准输入以 JSON 形式交给 `request --file -`。

### 目标提交被标为 INCOMPLETE 时怎么办

`goal submit` 返回 `INCOMPLETE` 时，读取 `missing`，了解需要更正的项目。

- 若结果与标准相冲突，采用已记录的回答所要求的结果；或更正标准的回答，并说明为什么某项标准没有达到。
- 对已检验策略文件的研究，目标引用该研究自己的尝试。因此即使没有任何尝试通过，也可以完成，并把相应的标准标为 `NOT_MET`。
- `goal show` 返回已封存提交中记录的结果。没有结论的未解决目标，报告 `QUESTION_OPEN`。

在 Claude Code 中，`data.native_observation` 指出一次无法送达的主智能体用量读数。目标提交保留它自己的状态和退出码。

## 查看目标各阶段的耗时 {#goal-time-profiles}

用 `goal profile <goal>` 读取目标记录的计时和覆盖情况。

目标的画像报告已记录的请求、任务阶段、区间重叠和覆盖空白。跟随目标的画像读取，并用 `--output` 保存完整的画像。缺少的观测保持为未观测；未归属的耗时不是智能体的时间。画像不给出关键路径，因为步骤之间的因果链接没有被记录。这些诊断的范围，见 [0.2.3 版本说明](https://alphalattice.dev/docs/guide/handbook/release-notes/#023)。

读取可选用 `summary`、`compact` 和 `full`。在 `summary` 和 `compact` 这两种有界视图中，命令的完整打印（进度行和信封合计）不超过 29,000 字节。`strategy-book controls` 的回答，不超过 12,000 字节。

| 命令 | 打印上限 |
|---|---|
| 智能体据此行动的命令：`first-use prepare`、`road run`、`review continue`、`research-update show`、`research-update plan`、`research-update run`、`goal submit`、`goal show`、`committee open`、`committee wait`、`activity wait`、`task show` | 4,000 字节（含进度）。其中工作进展的前 1,500 字节，你被问的问题、下一条命令和少量事实。 |
| `committee open` 和 `wait` 的消息 | 整段打印，另外最多 12,000 字节。它给出的等待会读取超过此长度的消息。 |

`goal submit` 和 `first-use prepare` 给出的回答，没有命令会再次读取：不带 `--output` 时，工作区 `output/answers` 下的同一个文件只保留最新的一份。

超出配额的进度，在一行 `WITHHELD` 中报告。首次使用会在该行中按类别统计被省略的详细行数。

- 信封保留空间，附上 `full_answer` 指针或 `output_file`。
- `omitted_sections` 列出 `data` 中被省略的每一部分，用 `--section <path>` 读取。`data` 本身表示整个回答。
- `omitted_left` 统计这些命令之外仍被省略的数量。`next_page` 统计剩下的提供项，并给出列出它们的选项。
- `--view full` 超出上述限制，打印完整回答。它的标准输出已被弃用，建议改用摘要和保存的回答（见 [0.2.4 版本说明](https://alphalattice.dev/docs/guide/handbook/release-notes/#024)）。

## 查看并回收存储空间 {#inspect-and-reclaim-storage}

`alphalattice task show <task> --section storage` 按类别显示数据根目录的已分配字节数，以及当前工作区可以回收多少字节。它还列出服务在启动时已删除的任务临时目录，以及被保留下来的目录：有活动进程仍在使用的，和无法确认所有权或无法删除的。

加上 `--wait` 时，若跟踪在等待预算内结束，存储信息由回答的服务读取。等待达到上限，或失去了服务时，请在服务可用时单独读取存储部分。

在终端运行 `alphalattice storage reclaim`，可以查看工作区精确的清理计划，并确认一次。在非交互会话中，用 `alphalattice storage reclaim --output "<workspace>/output/<session>/cleanup.json"` 把计划保存为文件。人批准该计划之后，用下面的命令执行：

`alphalattice storage reclaim --confirm <plan-hash> --asked "QUESTION_AS_ASKED" --person-said "YES_AS_SAID"`

- `<plan-hash>` 填完整的 `plan_hash`；`--asked` 填提出的问题原文；`--person-said` 填你本人对该问题的原话。
- 你还没有回答这个问题时，它保持未决，并会再次提出。
- 服务在删除任何内容之前，会检查计划是否仍然合格。回答中的 `deleted_paths` 统计已删除的路径数。
- 计划中的 `missing_workspaces` 列出文件夹已缺失超过三十天的每个工作区，各有自己的 `plan_hash` 和问题。逐个询问，并用同样的方式确认。在终端中，命令会逐个提问，回答中的 `missing_workspaces` 说明每个问题的结果。
- 未经确认的工作区，其结果和备份保持不动。见[存储与工作区维护](data-and-care.md#storage)。

## 让另一个策略投入运行 {#put-another-strategy-to-work}

一个策略运行时，`strategy activate` 会被拒绝。另一个策略要通过一个问题才能开始。例如，`alphalattice strategy deploy my-strategy` 会提出一个问题，说明：什么会开始，什么会停止，从哪个会话开始，每日计划如何运行，以及该策略自己的运行结果如何。

已安装的策略在正在运行的策略的位置开始运行；已检验的策略文件也可以与它并排开始。在你同意之前，什么都不会开始。你可以在页面上作答，也可以由智能体用 `--person-said` 转达你的话，并带上该问题的 `--question-id`。如果问题陈述的任何内容在此期间有了变化，什么都不会开始，问题会按当前状态重新提出。

同意之后，已安装的策略从它自己已审查的持仓开始，在已经运行的服务中启动，已启用的每日计划随之转到它上面。新策略准备好之前，旧策略继续运行；启动被拒绝时，什么都不改变。

- 旧策略已经作出的决定，仍以它自己的名字结算，它的记录仍可读取。
- 用旧名字再次运行同一条命令，旧策略会重新运行。

旧策略重新开始时，有两种情形：

| 情形 | 结果 |
|---|---|
| 断档不超过一年，且仍在其模型最后一个交易日之内 | 在自己的记录中继续。之后补算的交易日标为未按时完成，永远不计入前向记录。 |
| 超过上述范围，或有更新的已审查持仓 | 从该持仓开始一条新的记录。 |

问题会说明是哪一种情形，之后要补算多少交易日，以及大约需要几分钟。

同一条命令也接受已检验策略文件的名字。例如，`strategy deploy my-idea` 对应 `strategies/my-idea.py`。[投入运行](extending.md#put-it-to-work) 说明这一问题还增加了什么：检验时保留下来的一年数据，即被检验的交易日之后的价格。这一年的数据在你同意时打开，之后该文件才接替它所替换的策略运行。

一个工作区同时运行两个策略时，两个都会保留。问题会询问让出位置的是哪一个，你的回答中用 `--in-place-of` 指明。对于策略文件，回答可以改为 `--beside`，此时什么都不会被替换。

`alphalattice strategy deactivate` 会停止正在运行的策略。在策略重新投入运行之前，不会有每日更新。

### 检查运行中的策略是否仍与历史相符 {#see-whether-it-still-does-as-its-history-did}

`alphalattice strategy watch` 说明每个运行中的策略，是否仍与投入运行之前的历史相符。`--package <package>` 按日显示其中一个策略。

| `state` | 含义 |
|---|---|
| `USUAL` | 没有迹象表明它已经改变。 |
| `BELOW_ITS_HISTORY` | 它的落后幅度超出了自身波动所能解释的范围。`below_since` 是这段落后开始的那一天。 |
| `TOO_FEW_DAYS` | 计入的交易日还不足 20 天。 |
| `NOT_READABLE` | `reason` 说明缺少什么。 |

- **每个数字都已扣除成本，并与其对照的基准并列：** 已安装的策略对照含股息的标普 500 指数，策略文件对照它自己的成分列表。
- **`usual` 是其历史所预期的范围。** 同类的新策略中有八成，在任何一天都落在范围之内。健康的策略偶尔也会超出范围，因此某一天超出范围本身不构成警报。
- **警报会累加每天的落后幅度。** 一年之内，健康的策略中约有十分之一会触发它。策略补回落后之后，警报重新静默。
- **只计入已决定、已审查并按时结算的交易日。** `days` 说明还有多少其他交易日，以及原因。

工作台的 **策略** 页面显示同样的结果：每个运行中的策略及其状态，你打开的那一个可以逐日查看它是否在范围之内。**总览** 会指出低于其历史的策略。

对照的基准在策略投入运行的那一天确定，之后的交易日不会改变它。策略的包或文件改变之后，检查会重新开始。这项检查只读取结果：它不会停止任何策略，也不会向你提问。

### 设定每个策略都要遵守的上限 {#keep-every-strategy-inside-your-own-limits}

<a id="limits"></a>

你可以一次说明一个策略最多能承担多大的风险，运行中的每个策略都会守在这个范围之内。共有四项上限，设定之前都不生效。例如，你对智能体说“单只股票不要超过 10%”，它会运行 `alphalattice strategy set-limit --largest-name 0.1`，该命令会请你确认。

| 选项 | 限制什么 |
|---|---|
| `--largest-name` | 一家公司最多能占的比例。 |
| `--largest-sector` | 同一行业的公司合计最多能占的比例。 |
| `--traded-a-day` | 一天之内最多能增持多少，以及最多能减持多少。 |
| `--deepest-fall` | 持仓从最高值起最多能下跌的幅度。 |

- **每项都是某个策略自身持仓的比例：** 0.1 即 10%。两个运行中的策略各自都受其约束，无论是已安装的策略还是策略文件。策略自己设有更窄的上限时，保留它自己的上限。
- **不会为满足上限而减持。** 已超过上限的持仓不再增持，不能增持的部分保留为现金。公司所属行业未知时，它算作一个单独的行业。
- **超过最大回撤之后，策略只减持。** 这一判断在已结算的交易日上作出，并扣除成本。你说可以恢复时，执行 `strategy set-limit --open-again <id>`，策略才会重新增持，其最高值从那一天起重新计算。
- **上限从下一次计划起生效。** 已经决定的那一天，仍按当时的上限执行；已经检验的过去保持原样。记分卡会显示每项上限在其中有多少天本可以得到满足。
- **智能体可以自行收紧上限。** 设定、放宽，或用 `--remove <limit>` 取消上限，都需要你的同意。

`alphalattice strategy limits` 显示这四项及其最后一次变更，与工作台的 **设置** 一致。某一天触发上限时，当天的交易旁边会注明是哪一项、按公司和比例做了什么改动，以及之后如何处理。

## 在页面上回答智能体的问题 {#questions-the-person-can-answer-on-the-page}

打开的工作台会在 **总览** 的 **由你决定** 下，显示智能体提出的每个问题，选项为按钮。智能体会引导你去那里，而不是再问一遍。对话中给出的回答同样算数。

第一个回答生效。之后的另一个回答会被拒绝，并附上第一个回答的选择、位置和时间。记录只显示回答来自哪个位置，不显示是谁作出的。对网络的“否”一直有效，直到你自己改动这项设置。

如果你在对话中对网络说了“否”，由智能体用 `alphalattice decision answer --decision <id> --answer decline --person-said "NO_AS_SAID" --asked "QUESTION_AS_ASKED"` 转达。

工作台打开时，提出问题的回答还提供 `alphalattice decision wait --decision <id>`。它在你从任一位置作出回答时返回，或在 110 秒后返回。智能体的当前回合结束后，你说继续，它会再次运行这条命令。工作台关闭时，它立即返回，问题改为在对话中提出。

## 在一组公司的公告中查找说法 {#find-what-a-list-of-companies-says-in-its-filings}

用你自己的话问智能体。它把问题改写成公告中可能出现的短语，写入文件，然后交给 SEC 自己的全文检索，检索范围为 2001 年以来的公告。下面三个问题，各附其文件，以及截至 2026 年 12 月 24 日公告给出的结果。

| 问题 | 结果 |
|---|---|
| 本季度哪些标普 500 公司说它们缺少劳动力？ | 59 家公司。 |
| 其中哪些是第一次这样说？ | 只有苹果一家，见其 11 月 3 日的年报。其余公司此前已经这样说过，并附上了相应的公告。判断“第一次”时，要列出公司可能在更早时使用过的每一种说法。 |
| 这十二家零售商中，哪些在新闻稿中上调了展望？ | Ulta Beauty（12 月 3 日）和沃尔玛（11 月 19 日）。检索找的是词，而不是含义：其余公司可能用了未列入的说法，检索不会找到它。 |

第一个问题对应的文件：

```yaml
phrases: [labor shortage, labor shortages]
companies: SP500            # or NASDAQ100, DJIA, or a list of up to 520 tickers
filed_from: 2026-10-01
filed_to: 2026-12-23
```

第二个问题对应的文件，多了 `first_since`：

```yaml
phrases: [labor shortage, labor shortages, shortage of labor, shortages of labor]
companies: SP500
filed_from: 2026-10-01
filed_to: 2026-12-23
first_since: 2001-01-01
```

第三个问题对应的文件：

```yaml
phrases: [raises fiscal, raises outlook, raises guidance, raising its full year]
companies: [BBY, BURL, COST, DG, DLTR, HD, LOW, ROST, TGT, TJX, ULTA, WMT]
filed_from: 2026-10-01
filed_to: 2026-12-23
forms: [8-K]                # else 10-K and 10-Q
press_releases: true        # an 8-K's exhibits count too
```

`alphalattice evidence search --file "<workspace>/output/<session>/question.yaml"` 为找到的每份公告给出公司、表格、日期和链接，并列出它无法代为说明的公司。它读取 SEC 的全文索引，以及每份公告的首部（按 SEC 受理的那一小时），但不打开任何一份的正文。回答中的 `open` 请求随后最多打开其中 25 份。

`evidence quote` 用 `--search` 接收搜索的 id。`--file` 指向一个文件，文件中每份公告的值都写 `null`：

```yaml
0000320193-26-000026: null
```

回答会显示含有该短语的句子。把 `null` 换成一句话之后，同一条命令会把这家公司列入名单（每家只列一次），并附上引用它的每份公告。只有那份公告中逐字包含的词，才会被列入。

两者都需要工作区的网络，以及你对 SEC 公告的同意，并且会占用工作区的预算。被中止的搜索，在同一问题再次提出时会继续。上面的公司只是命令的示例，不构成投资建议。

## 设定数据日期与联网授权 {#dates-and-network-permission}

<a id="network"></a>

```powershell
alphalattice research-update plan --package <package> --date <date> --output "<workspace>/output/<session>/update-plan.json"
```

`--date` 指定持仓的进入交易日，不是形成日，也不是最后下载的日期。未被拒绝的计划回答包含 `positions_for.trade_date`、`positions_for.as_of_session`、`positions_for.as_of_close_at` 和 `reading`：在该交易日开盘时进入的持仓，按前一个交易日的收盘决定。

- 不带 `--date` 时，计划使用最近一次完成的形成收盘之后的下一个交易日。
- 无效或不可用的日期会返回各自的拒绝，并给出可行的下一步。
- `--date` 和 `--through` 不能同时使用。

`alphalattice network show` 读取当前生效的设置。`alphalattice network set --enabled true` 和 `alphalattice network set --enabled false` 在你的决定或有效的首次使用授权之下修改它。

| 来源 | 优先级 |
|---|---|
| 运营方的离线开关，或研究运行时的离线保留 | 最高，压过以下两者。 |
| 你的设置 | 高于首次使用的授权。 |
| 首次使用的授权 | 最低。 |

### 回答首次开通的问题

首次开通只提出一个问题，即 `ask_now`：是否允许 AlphaLattice 每天为工作区更新，并由最多三个助手阅读公告。在不启动助手的应用中，问题会说明同一个智能体自己阅读。

- 问题的 `relay` 排在最前。在紧凑视图中，它优先于后续内容。
- 若它单独也放不下，标记会指明已保存的回答，或用 `--view full` 完整读取。
- 工作台打开时，概览会显示这个问题，因此 `ask_now` 为空。智能体用一句话引导你去那里，然后继续。`if_answered_here` 为对话中的回答保留同样的提示和转达内容。
- 工作台关闭时，用 `prompt`（给读中文的人用 `prompt_zh`）通过原生的提问工具提问。

只转达你对该问题的原话。你没有回答时，问题保持未决，并会再次提出。任一回答都是一条命令：`decision answer --decision <id> --answer approve --person-said "<their words>"`，或 `decline`。

你回答“是”时，服务按以下顺序记录问题中所列的内容：

1. 公告的 SEC 预算：`evidence-consent set --per-issuer 3`；
2. 由谁阅读：`analyst-reads set --mode SUBAGENTS --bundles 512`，在不启动助手的应用中用 `IN_SESSION`；
3. 网络：`network set --enabled true`。

网络放在最后，因为它的记录表明问题已经作出回答。中途停止时，同一个问题会再次提出；重复回答“是”，只补上仍缺的部分。之前选定的由谁阅读，会保留。

首次使用结束之后（已报告、已放弃，或超过时限，并且其更新与审查都已结束），服务会依据这个“是”，为正在运行的策略自动开启每日更新。结束首次使用的回答会在 `daily_update` 中说明这一点。这一步只做一次。你自己设置或关闭过的计划，保持你最后的选择。

你的停止命令 `network set --enabled false` 也会关闭这个“是”开启的每日更新；网络重新开启时，不会把它开回。这三条命令仍要逐条获得同意，每条都带上 `--question-code network.daily_updates`。

回答“否”不改变任何设置。本次首次使用仍按其自身的授权完成，其审查会询问由谁阅读。

你回答“是”但改动了其中一部分时，先转达“是”，再转达那一部分。`yes_but` 中是让阅读留在智能体手中的命令；`evidence-consent set` 用来改预算。网络保持离线时，开通说明会指出“是”为何要等待。

### 转达回答的规则

- 每个问题带有 `question_id`，每次转达都要用 `--question-id` 指明。使用已登记代码却没有它的转达会被拒绝（`person_confirmation.question_id_required`）。
- 服务只接受对本次会话中提出、且仍未关闭的问题的回答。它在同一步中结清该问题，并把你展示过的原文（`--asked`）与登记的文字一并记录。
- 同一次“是”的各条命令属于同一个回答，每条只被接受一次，无论每条带的是完整回答，还是它所涉及的那一部分。同一回答在仍有效时再次发送，会读回当前设置。
- 对已回答问题的其他回答，或服务从未提出过的问题的回答，会被拒绝（`person_confirmation.question_answered`、`person_confirmation.question_not_issued`），设置保持原值。
- 已回答的问题不再出现在开通说明中，审查在其限制之内使用已记录的阅读选择。

`alphalattice evidence-consent show` 读取来源预算。`alphalattice evidence-consent set --per-issuer 10` 以所需的授权修改它。未写 `--documents` 和 `--bytes` 时，保留当前的总量上限；更宽的预算需要你来决定。见[工作区网络、同意与撤销](privacy.md#workspace-network-and-consent)。

## 设定每日投委会 {#the-daily-committee}

要为某个持仓的流动性读数声明资金，运行 `alphalattice automation set --package <package> --capital-usd 1000000`。用 `--capital-usd 0` 清除它。`automation show` 显示已保存的值。新一轮投委会开启时，它按当时可知的 20 个交易日平均日成交额（ADV20）的 20% 估算交易天数。读数会列出缺少 ADV20 的持仓，更早的几轮保持原来的记录。

首次使用会召集它自己的投委会，之后的日子不再召集，直到你请求为止。`alphalattice committee ask-daily` 随后返回问题。你同意后，发送：

```powershell
alphalattice committee daily --enabled true --person-said "Yes, convene it." --question-code committee.daily --question-id <id>
```

- 使用所提出问题的 ID，只转达你对该问题的原话。你没有回答时，问题保持未决，并会再次提出。
- 你回答不同意，就设置 `--enabled false`。该设置适用于之后的日期。
- 要更改它，运行 `alphalattice committee ask-daily`，向你提出返回的问题，并用新的问题 ID 转达你的新回答。对旧 ID 的第二次回答会被拒绝。

回答会因情形不同而给出不同的后续步骤：

| 情形 | 回答提供 |
|---|---|
| 首次使用的审查发布之后 | `CONVENE_THE_COMMITTEE`。这一轮收盘后，目标完成。报告提供完成的选项。 |
| 之后的某一天，已有一轮 | 继续进行到它的报告。 |
| 每日设置关闭，且没有一轮 | 会话有未完成的目标时提供 `COMPLETE_THE_GOAL`，依目标读取步骤完成，并在最终消息中附上组合经理的观点。没有未完成的目标时，`GIVE_THE_PM_VIEW` 直接交付该观点。 |
| 设置尚未回答 | 同时把投委会列为可选项。 |

你可以用 `alphalattice committee open --update <task>` 请求在某个特定日期召集。`alphalattice workspace show` 以 `committee_daily` 显示该设置。

## 查看与运行已安装的能力 {#installed-capabilities}

用 `strategy new` 和 `strategy check` 写你自己的策略；用 `strategy days` 导出它会得到的交易日；用 `strategy judge` 把它与自己的名单并排检验（[你自己的策略](extending.md#a-strategy-of-your-own)）。用 `model new` 和 `model check` 写模型，用 `model judge` 查看它的分数对之后发生的事排序得如何（[你自己的模型](extending.md#a-model-of-your-own)）。

用[插件作者指南](plugins.md)，以 `plugin new` 搭建脚手架，用 `plugin verify` 检查，然后对一个自定义因子[启用精确的指纹并确认其效果](plugins.md#enable-and-approve)。

`alphalattice plugin list` 列出每个已安装的能力，包括它的插件、效果、状态和输入结构。这些都从清单中读取，不运行任何插件代码。`plugins.toml` 启用、但服务无法运行的能力，以 `refused` 状态列出，并附上原因代码。

`alphalattice plugin run factor.session_dollar_volume --params "@params.json"` 运行一项能力，并给出它的回执。该命令还会把能力输入结构中的每个字符串、整数、数字或布尔参数（或它们的数组）作为自己的选项接收，选项可在 `--help` 中查看。其他参数放在 `--params` 对象中，可以是行内 JSON，也可以是以 `@` 开头的文件。

服务会在任何运行之前，按名称拒绝以下情况：

- 它不列出的能力；
- 输入结构拒绝的参数：缺少、类型错误，或未声明；
- 写入账本的能力；
- 工作区插件。

工作区的自定义因子，在你同意记录其结果之后，才通过研究运行。工作台的 **插件** 页面显示同一份列表，以及根据输入结构生成的运行表单。

## 让分析师阅读并完成审查 {#how-a-reviews-analysts-are-read}

审查由一条路线（road）完成。服务运行持仓、准备证据、生成分析师的包、接收它们的答复、生成首席风险官（CRO）的包，并发布结论本身；调用会在路线的下一个检查点给出回答。

### 启动审查

用新的或空的包目录启动 `strategy-book review`。为某个持仓和更新发起、而该持仓已有开放路线的调用，会加入那条路线。

- 路线保留自己的分析师包文件夹，无论 `--dir` 指向哪里。
- 加入的调用中，`--cro-dir` 仍可设置或更改 CRO 包文件夹，直到路线在其分析步骤中接收它。
- 按检查点的 `analyst_packs` 和 `cro_bundle` 路径继续。
- 若记录的来源不足，而官方获取需要同意，审查会在开始准备之前给出同意的步骤。

首次使用的路线因名单不同而不同：

- 纳斯达克 100 上的首次使用，启动一个策略文件。它没有历史持仓，路线在当日更新时开始，并为每个持仓做简报。
- 大名单上的首次使用，路线由服务在已激活的持仓激活时启动，并在更新获准后把当日更新交给它。它在更新运行或被保留的同时，为该持仓准备证据。

当日的持仓和证据准备就绪后，路线同时提供持仓和当日的分析师包。对于同一上市和公告已被覆盖的日期，它沿用已有的阅读结果。在首席风险官判断当日持仓之前，它会为仍需要的阅读准备简报。

路线只读取策略激活所指定的持仓（否则返回 `road.subject_not_activated`）。若某发行人当日以持仓未持有的上市形式出现，或有新的公告，就整体重新阅读，绝不部分沿用。

### 按检查点行事

在 `JUDGEMENT` 阶段，按 `checkpoint.next_action` 执行：

| `checkpoint.next_action` | 你要做什么 |
|---|---|
| `JUDGEMENT` | 按 `checkpoint.next_action` 执行。 |
| `DISPATCH_ANALYSTS` | 为 `checkpoint.analyst_packs` 中的每个包启动一个全新的分析师，按顺序，同时最多三个在运行。每完成一个，启动下一个。每个分析师依次完整阅读其包中的分析包，并分别提交每个分析包自己的答复。 |
| `READ_EACH_BUNDLE_HERE` | 在本会话中完整阅读每个分析包，并按其路径提交答复。 |
| `DISPATCH_CRO` | 用 `checkpoint.cro_bundle` 启动首席风险官（CRO）。 |
| `PERSON_DECISION` | 向你提出一个问题。 |
| `ENDED` | 给出已发布的审查，以及它的 `next_action` 和 `next_requests`。下面两种情形除外。 |

`ENDED` 有两种情形，什么都没有发布：

| `outcome` | 结果 |
|---|---|
| `REFUSED_AT_START` | 只提供 `replan`，即重新计划（见下文）。 |
| `REFUSED` | 提供 `review`，即继续运行的那次启动。它得到的准备是为某一天做的，而同一次更新中的后一天已将其取代。 |

一次更新产生了多天的持仓时，审查以最新的一天为准。路线的第一个答复会指明该天，以及被它取代的那些天。

### 证据停止审查时

证据使持仓审查停止时，命令会给出所有者的 `status`、`failure_code`，以及任何提出的下一步。通用的 `road run` 报告 `REFUSED`，并在 `checkpoint` 中包含所有者的回答。

路线所等待的阻塞任务（例如没有网络时的证据安装），会立即以 `REFUSED` 应答，并给出其 `failure_code`。它的 `next_requests` 指明须先完成的步骤：先用 `network` 查看你允许联网的方式，然后运行，它会再尝试该步骤一次。

更新被中断时，`next_requests` 最先列出 `road run`：它会恢复该更新，待更新结束后继续。更新因其他原因停止时，`next_requests` 列出更新自己的下一步；`road run` 则列在 `next_templates` 下，并注明要等什么。

| 代码 | 含义与做法 |
|---|---|
| `road.subject_not_activated` | 路线读取的持仓不是策略激活所指定的。 |
| `road.caller_step_owed` | 运行指定的检查点仍在等待调用方自己的步骤。只列出仍欠的步骤；每个仍缺的回答以 `answer_<n>` 列出，从其文件夹发送。 |
| `road.input_used` | 该输入已被路线接收，`checkpoint` 指明所用的那一个。 |
| `research_update.binding_changed` | 首次使用的更新，其计划在开始之前已被工作区超越。 |
| `REFUSED_AT_START` | 路线结束，`next_requests` 只提供 `replan`，即重新计划更新。新更新的审查是另一条路线。 |

### 提交答复，并继续路线

每位读者的回答，都按路线接受的形式到达路线。

- `JUDGEMENT` 的回答，其 `next_requests` 给出运行请求 `alphalattice road run --road-id <road> --road-checkpoint <n>`。它会在下一个检查点作出回答，前提是被保留的问题已有结论，或这些回答已经到齐。
- 路线调用只在服务接下来移动路线时等待。
- 对于其他检查点，`--decision @<file>` 记录调用方提供的决定。
- 分析师的阅读问题，在所提供的转达被接受后推进。
- 运行在有界的请求中读取，跨越服务重启，直到 `--max-wait` 为止；只有那时才会回答 `STILL_RUNNING`。

`alphalattice road propose` 列出路线的步骤。`alphalattice road cancel <road>` 结束路线，并请求其运行中的任务在安全点停止。已完成的步骤保留，供之后的路线使用。

`review continue` 发送该路线文件夹中仍欠的答复，然后继续路线。对于所选工作区中的独立收集，它会提交答复，并跟进到它们的下一步。其 `remaining_bundles` 字段统计仍在提供中的分析师包。在打开答复之前，CLI 会检查所选工作区的已密封包绑定，或请求其服务确认该文件夹。

`strategy-book review --cro-dir` 在启动路线的调用上，或加入路线的调用上，指定 CRO 包文件夹，直到路线在其分析步骤中接收它为止。否则，它放在路线自己的包文件夹旁，即启动路线的那次调用的 `--dir`。路线一旦接收了它，就会拒绝另一个文件夹（`road.input_used`，其 `checkpoint` 指明所用的那一个）。

如果 `review continue` 提示某个已接受的首次使用答复从未到达其审查，并且已不在其文件夹中，请先执行它给出的 `cancel` 请求，再执行 `review` 请求。新的审查使用工作区中已保存的数据。

移动或复制一个带有未结审查的工作区时，选择该工作区，并使用其新位置上的审查文件夹。再次准备同一个包时，保留它的原始引用。对于 Analyst 或 CRO 的包，若服务已从一个副本收到答复，它会拒绝之后从另一个副本提交的答复（`agent_bundle.answer_settled`），并让你把回执交给你的 lead。

当开放路线持有某次更新时，从较早的审查文件夹，或从该更新的独立包中运行 `review continue`，会提供这条开放路线。没有持有的路线时，它读取已结束路线的最终结果。若该路线已发布审查，命令会读取那份确切的审查，并给出它的后续步骤。

### 选择阅读方式

开通的问题不写分析包的数量：它的转达记录的是答复所涵盖的上限。审查到达 `RELAY_FIRST_USE_ANSWERS` 时，会等待开通问题的回答；概览显示该问题时，回答提供其 `decision wait`。

| 情形 | 阅读方式 |
|---|---|
| 合计 300,000 字节以内 | 在本会话中阅读。若你为首次使用选择了这种方式，而其审查超过此大小，智能体会向你说明停止的原因，并保留你的选择。 |
| 超过 300,000 字节 | 提供子代理；在不启动助手的应用中，同一个智能体自己阅读各个包，不论大小。 |
| 独立审查需要阅读决定 | 在 `ask_now` 中给出包的大小和估计分钟数（代码 `review.analyst_reads`）。 |

使用所提供的 `alphalattice analyst-reads set` 命令，带上所选的 `--mode`、所示的 `--bundles` 数量，以及问题（`--asked`），并使用 `--question-code review.analyst_reads`。在 `--person-said` 中，只转达你对该问题的原话。你没有回答时，问题保持未决，并会再次提出。保留所提供的 `--question-id`，以及转达中的原问题。

- 摘要回复接受了某个审查路线的子代理同意时，会给出分析师包、包列表和原生的调用方式。从该回复启动分析师。
- 若派发列表超出摘要的限制，用 `alphalattice answer show --file "<workspace>/output/<session>/answer.json" --section checkpoint.analyst_packs` 查看。把示例路径替换为 `full_answer.file` 中的实际路径。
- 在本会话阅读，或需要完整回复时，执行路线提供的 `road run` 命令，或在包目录中使用 `review continue`。
- 独立的选择待定期间，路线保留它的问题和转达命令。
- 子代理同意覆盖同一审查，只要包的数量和估计阅读时间都在已发出的限制之内。不同的审查，或超出任一限制的改动，会附带一个新问题，说明改变了什么。

`alphalattice analyst-reads show` 读取常设设置。

## 等待任务，并认识文档上限与单位 {#waits-document-limits-and-units}

`--wait` 跟随指定的任务，直到它完成、作出决定、被推迟、出现事故，或达到 `--max-wait` 为止。达到上限时，工作会继续进行。

| 任务的状态 | 退出结果 |
|---|---|
| 仍在进行，或在等待决定 | `PENDING` |
| 被阻塞，或被取消 | `REFUSED` |
| 已完成，且未被拒绝 | `OK` |

- 被推迟的任务，给出其重试时间和恢复方式。
- 若跟随过程失去了前台服务，它以当前任务的读取命令结束。
- 对于分离运行的服务，跟随会在启动器的就绪窗口内重新连接。较短的 `--max-wait` 仍会在其上限处结束。
- 若重连窗口先结束，按需重启服务，并运行给出的命令来读取同一个任务，然后再重新提交。

`--request-timeout` 限定一次 HTTP 交换从连接到应答的时长。被中断的交换会报告它所连服务已记录的中止或内存停止。回执无法确认是哪个服务时，回答会标记投递不确定。重新提交工作之前，先读取给出的任务或任务列表。智能体命令的每次请求，都会用掉其 `--max-wait` 的时间，包括为 `--notify codex-queue` 读取的活动（Activity）。

### 五分钟试用

在项目中运行 `alphalattice tryout run`，可以打开或继续其五分钟试用。试用的列表是整个纳斯达克 100，与 QQQ 基金 2026-09-30 公告中所持的一致。它随版本发布，只有在发布新版本时才会变化。

- 试用下载这些股票约 13 个月的价格。价格到位后，命令对每只股票自己的价格应用随产品附带的示例规则，即 12 减 1 动量规则，并由高到低排名。它不准备特征面板，也不比较行业。
- 价格太少而无法排序的股票（例如交易开始较晚者）会被排除。`unranked` 在排名旁边列出它，审查的范围也会说明这一点。
- 试用只保存一次排名，附上规则的配方，以及每只股票所读取的价格和公司行为的哈希。再次打开试用时，显示的是同一份排名，审查也读取它。
- 智能体带着你的原话（`--sentence`）发送时，该命令还会打开试用工作区的网络，给出默认的 SEC 预算，并启动价格下载。要求试用的句子，把这些下载交给智能体，仅限该试用工作区，直到试用结束或过了一天。届时它打开的内容随之关闭。你事先关闭的网络保持关闭。
- 其他句子（例如关于试用的一个问题）不开通网络，也不开始下载；试用目标仍会被记录，随后由智能体询问你。

试用的相关代码：

| 代码 | 含义 |
|---|---|
| `tryout.rule_unreadable` | 规则无法读取。 |
| `tryout.prices_not_ready` | 价格尚未到位，回答给出准备计划。 |
| `product_host.evidence_task_adapter_absent` | 新试用中，试用旁边的 `evidence` 请求先返回它，并附带一个 `install` 请求，列出排名最高的八只股票。按原样发送这个请求，然后再次发送 `evidence`。 |

试用旁边的 `evidence` 请求审查其排名最高的八只股票。

### 准备首次使用，并读取它的后续任务

`first-use prepare` 以纳斯达克 100 开始；`--list large` 以标普 500、纳斯达克 100 和道琼斯工业平均指数合并后、经质量筛选的公司开始，并使用已训练的模型。重新接手的首次使用保留其名单。不带 `--dir` 时，路线继续，并在 `output/first-use/review` 中准备审查。

大名单上，过去的日期基于[今天的公司](extending.md#a-strategy-of-your-own)读取。因此，一个本应通过的结果会显示为未定。模型与因子研究在两个名单上都读取今天的成员。

纳斯达克 100 上完成第一批持仓之后，服务在空闲时，把该名单较早的价格作为一项任务（`years_behind`）读取。之后它按每天自己的成员，检验第一个策略文件。

- 该任务只请求价格，在首次使用 24 小时的授权下进行；之后则在你对网络的同意下进行。
- 它让位于其他工作，并在重启之后或来源响应之后继续，不会重复询问任何公司。
- `network set --enabled false` 或取消该任务，都会终止它。尚未写入的公司不会被保留。
- 若某公司在首次检验之前拆股，第二个任务会重新读取该公司，检验等待它完成。

记分卡的 `priced` 按年给出成员交易日中有价格的比例，并在某些日子没有价格的每家公司旁标注 `without`。有价格的日子不足 85% 的年份，不予检验。那些早期日子的行业不明，因此会学习的策略文件返回 `strategy_judge.learns_without_sectors`。

### 让智能体命令等待任务

`first-use prepare` 和 `strategy build` 这两个智能体命令，会跟随它们启动的每个任务直到结束。`strategy-book review`、`review continue` 和 `road run` 则等待审查路线的下一个检查点。

| 应用 | 做法 |
|---|---|
| Claude Code | 在前台运行等待或智能体命令，并带上 `--max-wait 540`（Bash 调用的 `timeout` 设为 600000）。回答首先给出步骤，按它打印的内容行事。新的首次使用会在其准备被接收后立即回答一次，给出 `ASK_THE_PERSON_THEN_RUN_THE_CONTINUATION`：智能体向你提出它的一个问题，并在你回答之后运行打印出的继续命令。服务同时在后台准备数据。 |
| Codex | 带上 `--notify codex-queue`，命令立即返回，服务保留其通知。 |

在两种应用中，首次使用达到上限时，用新的 `--output` 运行回答打印出的继续命令。

在 Codex 中，通知在以下情形给出继续命令：

- 任务结束、需要决定，或被推迟；
- `strategy build` 在其风险研究首次提供策略控制时；
- 审查路线到达下一个检查点时。

此外：

- 智能体一分钟内未向服务发出请求之后，通知才发出一次。智能体自己读到的新消息，不会发出通知。
- 服务在注册唤醒之前，会检查其 Codex 主目录能否读取该线程。注册返回 `local_client.codex_thread_not_found` 或 `local_client.codex_unreachable` 时，在前台运行 `activity wait`，或从该线程的 Codex 主目录启动服务后再次注册。
- 投递失败会出现在任务活动中，并在线程的下一次请求中以 `wake_delivery` 出现，可用任务读取查看。
- 处于活动的 Codex 目标之下，应在回合内等待，不要使用 `--notify codex-queue`。Codex 可能在排队的通知被取走之前就开始该目标的下一个回合，这是 Codex 自身的行为，服务无法控制。

`strategy build` 的继续命令，为该构建启动的每项研究带有一个 `--study`。这个字段属于继续命令本身，不是需要你选择的内容。构建的结果之后超出允许的时间时，回答保留结果，并在 `outcomes_unread` 中列出结果未被读取的研究，每项附上其 STATUS 读取。

跟随一个任务之前，客户端会先打印它的 id 和可执行的 `read`，位于阶段进度之前。工具窗口结束时，发送该 `read` 即可恢复等待。使用结构化的 `--output` 时，准入会先保存为 `output_file`，并被最终回答取代；不带它则不保存任何文件。保存失败不会撤销准入。

请求文档的上限为 128 KiB；`--from` 最多读取 4 MiB。文档被拒绝时，回答会给出 `document_location` 和适用的大小限制。

按 `metric_units` 路径声明的单位读取组合指标。未知的部分会列出可用的路径。[研究流程](research-flows.md)说明结果的主张，[隐私](privacy.md)说明观察到的使用情况。

### 导出会话的设置

`alphalattice session exporters --workspace W` 为正在运行的服务打印原生导出器的设置：Claude Code 的项目环境，以及 Codex 的用户配置行。只有在你同意时，才加上 `--configure-claude`，把该环境合并进已准入项目的本地 Claude Code 设置；其他设置保留不动。

Codex 的用户配置总是打印，从不写入。这些设置包含服务的本地身份验证令牌，请妥善保密，并在服务重启后重新生成。端点只接受本机回环地址的导出，并在存储之前删除提示词、工具和选择加入的内容。

`session bind --usage off` 停止该会话的数据接收和用量读取。缺失的导出保持为未计量。
