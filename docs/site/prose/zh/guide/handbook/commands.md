<!-- Generated from the CLI parser and the command registry. -->
# 命令清单

列出全部命令，按用途分组。平时直接对智能体提要求即可，它会选用合适的命令；想自己在终端中运行，或想了解智能体能做什么时，再查这一页。

每条命令前加 `alphalattice`。通用选项和保存回答的方法见[使用命令行](cli.md)，参数的类型和范围用 `--help` 查看。示例取自一个使用合成数据的离线工作区。

## 按用途查找 {#find-a-command}

- 查看、查询和导出市场数据 — [data show](#data-show) → [data ask](#data-ask) → [data take](#data-take)
- 分析价格、相关性与可能的结果 — [analyze look](#analyze-look) → [analyze compare](#analyze-compare) → [analyze relate](#analyze-relate) → [analyze foretell](#analyze-foretell) → [analyze table](#analyze-table)
- 编写、评估和跟踪策略 — [strategy new](#strategy-new) → [strategy check](#strategy-check) → [strategy judge](#strategy-judge) → [strategy watch](#strategy-watch)
- 查看组合风险 — [portfolio risk](#portfolio-risk)
- 查找已保存的研究记录 — [record list](#record-list) → [record show](#record-show)
- 确认当前工作区 — [workspace show](#workspace-show)

## 通用选项 {#global-options}

- `-h`, `--help` — 显示帮助并退出。
- `--workspace` — 工作区所在的文件夹。省略时，使用当前智能体会话绑定的工作区（`session bind`）。
- `--data-root` — 这条命令和它启动的服务使用的数据根目录。省略时使用 ALPHALATTICE_DATA_ROOT；仍未设置时，使用应用数据文件夹。
- `--view` — 读取有长度上限的摘要，并指出完整回答的位置。
- `--request-timeout` — 限定一次请求从连接到应答的时长。
- `--goal` — 在目标命令中指明目标 ID；在其他命令中，如果没有智能体会话认领目标，指明这次请求属于哪个目标。
- `--lang` — 回答说明使用的语言。代码和后续操作的名称保持英文。

## 共用选项 {#shared-options}

以下选项由多条命令共用，怎样填写可用 `--help` 查看。

`--basis`、`--chance`、`--change`、`--changed-from`、`--choices`、`--citation-entity`、`--citation-page`、`--citation-unit`、`--considered`、`--cursor`、`--detail`、`--evidence-hash`、`--expected`、`--from-workspace`、`--handoff`、`--hypothesis`、`--idea`、`--known-at`、`--label`、`--lesson`、`--lifecycle`、`--list-next`、`--new-research`、`--next-from`、`--option`、`--option-hash`、`--part`、`--question-code`、`--question-id`、`--read-at`、`--recovery-task-hash`、`--recovery-task-id`、`--repeat`、`--review`、`--road-id`、`--road-inputs`、`--search-overrun-reason`、`--session-id`、`--since`、`--source`、`--through`、`--tried-in-scripts`、`--tryout-ranking`、`--unit`、`--until-offered`、`--update-publication`、`--vary`、`--view-entity-id`、`--view-topic`、`--wait`、`--wait-seconds`。

## 全部命令 {#all-commands}

## 开始并跟踪工作 {#start-and-follow-the-work}

### activity list

读取活动流的一页内容，并列出受监视任务的状态。可用 `--after`、`--limit` 和 `--watch` 指定起点、每页条数和监视范围。

- 可选：`--after`、`--limit`、`--watch`。

### activity notify

让服务（Host）向一个 Codex 线程排入一行消息，写明要读取的确切内容。任务结束、需要你决定、被推迟，或首次给出所等待的请求时触发。命令立即返回，唤醒请求保存在任务日志中，跨轮次和重启仍然有效。

- 必填：`--task`、`--read`、`--thread`。
- 可选：`--until-offered`、`--wake-codex-path`。

### activity recent

按智能体会话和目标分组，列出最新的请求，每条附其要读取的内容。

- 可选：`--limit`。

### activity refusals

统计最近若干天（默认 30 天）内的拒绝次数，按出现频次从高到低排列，便于找出最常被拒绝的操作。

- 可选：`--days`。

### activity wait

等待一个任务或某个目标下的工作结束，或等到需要你决定为止。`--max-wait` 设定最长等待时间，至多一小时。

- 接受的参数：`--output`、`--task`、`--max-wait`、`--notify`、`--each-stage`、`--section`。

### data ask

对 `data show` 列出的视图执行一条只读 SELECT 查询，最多返回 1,000 行。被拒绝的语句会说明该如何修改。

- 必填：`<statement>`。

- 适用情形 — 用一条只读 SQL 查询价格、因子值、公司、名单和公告，结果行数有限。
- 其他情形 — 若需将完整结果写入文件，请用 data take。
- 后续步骤 — 用 data take 导出同一查询的结果。

**示例**

```sh
alphalattice data ask 'SELECT symbol, count(*) AS sessions FROM price GROUP BY symbol ORDER BY symbol'
```

**回答节选**

```json
{
  "columns": [
    "symbol",
    "sessions"
  ],
  "rows": [
    [
      "EXA",
      783
    ],
    [
      "EXB",
      783
    ],
    [
      "SPY",
      783
    ]
  ]
}
```

### data fetch

从 Yahoo 获取最多 20 家公司的日线价格、拆股和分红数据，受工作区网络设置约束。这些公司都不属于工作区内任何指数成分列表，可按代码或名称指定。你同意使用 SEC 文件后，还会获取各公司的公告和带日期的财务数据。已持有的数据不会重复索取。

- 必填：`<companies>`。

### data show

列出数据查询可以读取的内容：价格、公司、指数成分列表和公告的视图。每个视图列出各列的说明、覆盖的时间跨度、行数和已提交过的查询，并列出历史记录的视图。用它查看工作区提供哪些视图和字段。

没有专用参数。

- 适用情形 — 查看工作区提供的市场数据视图与字段。
- 其他情形 — 若已确定视图并需要查询记录，请用 data ask。
- 后续步骤 — 选定返回结果中的视图后，用 data ask 查询。

**示例**

```sh
alphalattice data show
```

**回答节选**

```json
{
  "market.price.columns.close": "The last price of the market day, in the given quote unit. Share prices are split-adjusted before dividends.",
  "market.price.columns.day": "The trading day.",
  "market.price.columns.symbol": "The symbol the share trades under today, or last did, for all its days. Where another company has it now, the earlier one is named by it and its number, as SGEN.US8125781026."
}
```

### data take

把价格、公司、名单或公告的整张表写入一个 CSV 文件；加上 `--as parquet` 则写入 Parquet 文件。内容可以来自一条 SELECT 查询的结果，也可以是 `--names` 或 `--list` 指定的公司，并按指定的字段和日期范围导出。

- 可选：`--as`。
- `--fields`, `--first-day`, `--last-day`. 这些选项仅适用于按公司或名单导出。
- `<statement>`, `--names`, `--list`. 请从 SELECT 语句、公司名称或名单中任选一种输入。

- 适用情形 — 将市场数据查询结果写入 CSV 或 Parquet。
- 其他情形 — 导出前可用 data ask 检查少量结果。
- 后续步骤 — 打开命令返回的文件。

**示例**

```sh
alphalattice data take "SELECT symbol, day, close FROM price WHERE symbol = 'EXA' ORDER BY day LIMIT 3"
```

**回答节选**

```json
{
  "first_day": "2023-06-16",
  "last_day": "2023-06-21",
  "rows": 3
}
```

### decision answer

记录你对智能体所提问题的回答，或对待定插件启用的决定。转达此回答的智能体须在 `--person-said` 中给出你的原话。

- 必填：`--answer`、`--decision`。
- 可选：`--person-said`。

### decision list

列出所有等待你决定的事项，每项附带处理它的请求。

- 可选：`--decision`、`--wait-seconds`。

### decision wait

等待你回答一个问题，最多两分钟。你在打开的工作台上回答，或由智能体转达后，命令立即返回。

- 接受的参数：`--output`、`--decision`、`--section`。

### first-use prepare

按你的原话和指定日期开始首次使用，并在授权范围内准备数据。给出 `--dir` 时，还会构建策略、运行并启用持仓、完成当日更新，再把审查材料写入该文件夹。每个任务都跟踪到结束，遇到第一处需要停下的地方就返回。回答会写明该日期对应的交易日和首次使用的全部步骤。

- 接受的参数：`--output`、`--sentence`、`--date`、`--list`、`--new-research`、`--dir`、`--package`、`--update`、`--as-of`、`--preparation`、`--max-wait`、`--notify`。

### goal abandon

把尚未结束的目标标记为已放弃，并记录原因。

- 必填：`--reason`。
- 可选：`<goal>`。

### goal attach

在目标的某一阶段附上一个精确的读取结果，作为证据。

- 必填：`--reason`、`--file`。
- 可选：`--revision`、`<goal>`。

### goal continue

返回一份草稿，用于延续与该目标相关的研究。只生成草稿，不做规划，也不运行任何内容。

- 必填：`--revision`、`--task`。
- 可选：`--binding`、`--input`。

### goal export

把目标已验证的记录，连同其指明的持仓交付记录，导出为 JSON、YAML 或 HTML。

- 可选：`--revision`、`<goal>`。

### goal list

按最新优先列出目标，可分页查看，也可只列出某一智能体会话的目标。

- 可选：`--session-id`、`--cursor`、`--limit`、`--page-size`、`--page-token`、`--task`。

### goal narrative

显示目标已保存的修订版本，按记录原样呈现，不重新验证其证据。

- 可选：`--revision`、`<goal>`、`--seen`、`--wait-seconds`。

### goal note

在目标记录中添加一条决定、结论或尚待验证的假设。

- 必填：`--reason`、`--file`。
- 可选：`--revision`、`<goal>`、`--person-said`。

### goal open

依据声明文件打开目标，并把本智能体会话绑定到该目标。新目标的编号由服务生成；指定 `goal_id` 时，只能打开已有的目标。

- 必填：`--file`。
- 可选：`--reason`、`--from-step`、`<goal>`、`--opening-asks`、`--sentence`。

### goal profile

读取目标已记录的各阶段耗时及覆盖情况。

- 可选：`--revision`、`<goal>`。

### goal reference

由该引用所属的模块，核验已保存目标的某一修订版本中指定的一项引用。

- 必填：`--revision`、`--reference`。

### goal revise

依据附有原因的声明文件，修订一个尚未结束的目标。若目标的宗旨已改变，此前的证据将被标记为事后证据（post hoc）。

- 必填：`--reason`、`--file`。
- 可选：`--revision`、`<goal>`。

### goal schema

打印目标声明、引用、备注和提交文件的格式，并附一份初始声明模板。

没有专用参数。

### goal show

显示目标的最新修订版本，或指定的修订版本，并在每项引用的所属模块中重新核验。

- 可选：`--revision`、`<goal>`。

### goal submit

提交完成文件。服务将目标封存为已完成，或列出仍缺少的内容。

- 必填：`--file`。
- 可选：`--revision`、`<goal>`。

### goal take

继续在其他应用或更早的对话中开始的研究。不指定编号时，列出可以继续的研究；指定编号（或其末八位字符）时，把本智能体会话绑定到该研究，并说明已完成、已失败和尚待完成的部分。

- 可选：`--goal`、`<id>`。

### recovery list

列出所有未完成的任务：各自是否仍在运行、所处阶段、保留的工作、事件，以及允许的恢复方式。

没有专用参数。

### recovery run

恢复需要恢复的任务；或在产物修复后，重试被阻塞的研究。

- 必填：`<task>`。
- 可选：`--expected`。

### recovery show

显示使某个任务中止的原因、仍然有效的部分，以及其所属模块允许的恢复方式。

- 必填：`<task>`。

### reflection read

读取一个已结束问题的已记录摘要。`--goal`、`--road-id`、`--task` 三者只能指定一个。

- 从以下几组参数中选一组：(`--goal`) 或 (`--road-id`) 或 (`--task`)。

### road cancel

把一条流程标记为已取消（CANCELLED），并请其正在运行的步骤所属任务在安全点停止。已完成的步骤保留，供之后的流程使用。

- 必填：`<road-id>`。

### road propose

显示一条已注册流程在这些输入下的结果：其步骤、各步骤的类别与操作，以及已获批准时的流程编号。给出文件包文件夹时，显示其简报所指定的流程，以及该流程仍在等待的答复。

- 必填：`<road>`。
- 可选：`--dir`、`--road-inputs`。

### road run

批准或加入一条流程，并在服务上依次执行。它在下一个检查点（JUDGEMENT、PERSON_DECISION、REFUSED 或 ENDED）返回结果。未发送决定时，会越过 `--road-checkpoint` 指定的那个检查点继续执行；若到达 `--max-wait` 仍未结束，则返回 STILL_RUNNING。

- 可选：`--road`、`--road-checkpoint`、`--road-decision`、`--road-id`、`--road-inputs`、`--wait-seconds`、`--thread`。

### session bind

请工作区的服务（Host）把当前智能体会话绑定到所在项目。绑定后，该会话和它的子智能体执行命令时可以省略 --workspace。钩子是否受信任、之后的子智能体能否被观察，另行检查。

- 接受的参数：`--output`、`--usage`。

### session exporters

显示智能体应用向当前服务导出用量所需的设置。只有经你同意，才会写入 Claude Code 的项目设置；Codex 的用户配置只显示，不写入。

- 接受的参数：`--output`、`--configure-claude`。

### session unbind

解除当前项目的绑定：可以由已绑定的会话自己解除，也可以由你在智能体会话之外的终端中解除。研究内容不受影响。

- 接受的参数：`--output`。

### session usage

读取已绑定会话的数值型原生遥测数据（来自目录）。它只读取数据，不运行任何其他内容。遥测读取关闭时，它不读取任何内容。

没有专用参数。

### task cancel

请求取消一个任务。可按你读取的任务版本（`--expected`）核对后再取消。

- 必填：`<task>`。
- 可选：`--expected`。

### task list

列出工作区的任务及其状态，也可只列出某一智能体会话的任务，并分页显示。

- 可选：`--session-id`、`--cursor`、`--limit`。

### task show

显示一个任务的状态、阶段、耗时和事件。可以等待其状态变化后再返回。

- 必填：`<task>`。
- 可选：`--until-offered`、`--section`、`--wait-seconds`。

### tryout run

在单独的工作区中开始或继续五分钟试用。

- 接受的参数：`--output`、`--sentence`。

### workbench link

向正在运行的服务取得一个新的一次性链接。

- 接受的参数：`--output`。

### workbench open

按 ID 或策略名称，在你已打开的工作台页面上显示一条记录。你正在页面上操作时，只在页面上提示，由你决定是否打开。

- 接受的参数：`--output`、`<record>`、`--company`。

### workbench show

用文字和 ID 说明你在工作台上打开了什么。你只说“这个”或“这两个”而没有给出名称时，智能体先读取这里。

- 接受的参数：`--output`。

### workspace show

显示工作区的输入、近期研究与任务、数据状态及下一步操作。开始研究前，用它确认工作区及其已有内容。

没有专用参数。

- 适用情形 — 开始研究前，确认当前工作区及其已有内容。
- 其他情形 — 若需查看市场数据视图及字段，请用 data show。
- 后续步骤 — 用 data show 选定要查询的视图。

**示例**

```sh
alphalattice workspace show
```

**回答节选**

```json
{
  "execution_mode": "RESEARCH_PREPARATION",
  "installed_strategies": []
}
```

## 因子、模型与风险研究 {#studies-factor-then-alpha-risk-beside-them}

### candidate compare

根据已存储的证据，比较两个已保存的 Alpha 候选。它不指定胜者，也不重新计算。

- 必填：`--left-candidate`、`--left`、`--right-candidate`、`--right`。

### curation show

显示已完成因子研究的筛选选择，以及一项决定必须写明的内容。

- 必填：`<task>`。

### curation submit

记录因子研究的筛选决定：保留哪些因子，以及理由。不创建任务。

- 必填：`--file`、`<task>`。

### declaration convert

在 JSON 与 YAML 之间转换声明文件的格式。它不做规划，也不创建任务。

- 必填：`--file`。

### feature activate

把一个经审查的公式因子启用到工作区的每日特征目录中。

- 必填：`<factor>`、`--plan`。
- 可选：`--person-said`。

### feature controls

显示公式语言、被接受的配方，以及某一输入可编辑的特征声明。

- 必填：`--binding`。
- 可选：`--plan`。

### feature deactivate

把已启用的公式因子从工作区的每日特征目录中移除。

- 必填：`<factor>`。
- 可选：`--person-said`。

### feature list

列出工作区计划中声明的公式因子，附其启用状态和最近一次试验。

- 可选：`--page`。

### feature plan

根据声明文件规划一项特征变更，并保存该计划。不构建任何内容。

- 必填：`--file`。
- 可选：`--recovery-task-hash`、`--recovery-task-id`。

### feature review

显示公式因子的审查材料：契约、试验、构建覆盖率和启用状态。

- 必填：`<factor>`、`--plan`。

### feature run

把已规划特征的原始值或预处理值构建为一个任务。

- 必填：`--plan`。
- 可选：`--output-dir`、`--recovery-task-hash`、`--recovery-task-id`。

### feature show

显示一个特征构建任务：其已验证的列、计数，以及这些列可以供给的对象。另外，显示一个已保存的特征计划：其变更、待完成的工作和后续请求。

- 必填：`--task`。

- 必填：`--plan`。

### foundation draft

起草一份建立在已封存因子筛选结论之上的 Alpha 声明。

- 必填：`<admission>`。

### foundation export

把已封存的因子筛选结论准入记录导出为 JSON。

- 必填：`<admission>`。

### foundation list

列出因子筛选结论的准入记录，并标明每条记录当前、历史还是被拒绝的读取状态。

没有专用参数。

### foundation preview

预览一项经筛选的因子研究将要封存的因子筛选结论。不做任何封存。

- 必填：`--receipt`、`--binding`、`--input`、`--task`。

### foundation seal

封存刚刚预览过的因子筛选结论准入记录，以其准入哈希指定。

- 必填：`<admission>`。

### foundation show

依据其记录的图，按准入哈希显示一份已封存的因子筛选结论。

- 必填：`<admission>`。

### foundation summary

读取一条已封存准入记录的标签元数据，不核验其源图。

- 必填：`--admission`。

### handoff preview

预览基于已筛选因子决定建立的 Alpha 声明。不做规划，也不运行任何内容。

- 必填：`--receipt`、`--task`。
- 可选：`--file`、`--binding`、`--input`。

### model activate

为本工作区的研究启用一个经审查的 Alpha 模型。

- 必填：`<model>`。
- 可选：`--person-said`。

### model check

在受限进程中，用几天虚构数据试运行一个模型文件，或检查已安装模型的约定。通过，或指出问题和修改方法。

- 接受的参数：`--output`、`<name>`。

### model deactivate

把已启用的 Alpha 模型从本工作区的目录中移除。

- 必填：`<model>`。
- 可选：`--person-said`。

### model judge

对已检查的策略或模型文件做检验，或把某策略的至多 30 个版本作为一组检验。只给名称重复执行时，读取最新的检验结果；中断后，或有一个月的新数据时，会接着继续。

- 接受的参数：`<name>`、`--changed-from`、`--sentence`、`--search-overrun-reason`、`--chance`、`--change`、`--considered`、`--idea`、`--label`、`--vary`、`--tried-in-scripts`、`--from`、`--choices`、`--output`、`--format`、`--wait`、`--max-wait`、`--list-next`、`--next-from`、`--section`。

### model list

列出已安装的 Alpha 模型和扩展 Alpha 模型，各附其审查材料。

没有专用参数。

### model new

在工作区的模型文件夹中写入一个可以直接运行的模型文件，之后由作者写明每天怎样为每只股票评分。

- 接受的参数：`--output`、`<name>`、`--like`。

### model sandbox

在工作区的静止副本上试用一个模型：做一次 Alpha 研究，并在前后核对副本中保存的每个对象，结果留待你决定是否启用。

- 接受的参数：`--output`、`<id>`、`--file`、`--keep`。

### model scaffold

根据 YAML 声明，生成新 Alpha 模型的适配器、声明和约定测试。

- 接受的参数：`--output`、`--file`、`--save-declaration`。

### model show

读取某个已检验模型在选择参数时保留的设置。

- 接受的参数：`--output`、`--trial`。

### plugin library

说明一个数据插件要从 PyPI 安装哪些软件包、共多少 MB、会访问哪些地址。经你同意后安装，与产品本身的环境分开。

- 接受的参数：`--output`、`<name>`、`--confirm`、`--person-said`、`--asked`。

### plugin list

列出每项已安装能力：所属插件、作用、状态和输入格式。

没有专用参数。

### plugin new

在工作区的插件文件夹中写入插件的清单、入口模块、样本和测试，可以是因子，也可以是数据源。之后作者只需编写它的逻辑。

- 接受的参数：`--output`、`<name>`、`--kind`。

### plugin record

向数据插件的真实地址请求一次样本中列出的内容，并把回答保存在插件旁。执行前会先列出地址，并需要工作区允许联网。

- 接受的参数：`--output`、`<name>`。

### plugin run

以输入格式允许的参数运行一项已安装能力，并返回其回执。

- 必填：`<capability>`。
- 可选：`--params`。

### plugin verify

在受限的子进程中，用样本运行一个工作区插件，全程不联网。全部检查通过，或指出第一处问题和修改方法。

- 接受的参数：`--output`、`<name>`。

### study compare

在相同输入和相同支持下，比较两个已完成的组合持仓。它不指定胜者。

- 必填：`--left`、`--right`。
- 可选：`--session`。

### study continue

在一次请求中继续一项已保存的研究：起草、规划并运行它的下一版本。

- 必填：`<task>`。
- 可选：`--sentence`。

### study controls

显示针对某一研究输入的新研究的控件，以及可编辑的声明。

- 可选：`--component`、`--kind`、`--preparation`、`--binding`、`--lifecycle`、`--input`。

### study draft

复制一项已完成研究的声明以供编辑，可复制回其原输入，也可复制到指定的输入上。

- 必填：`<task>`。
- 可选：`--binding`、`--input`。

### study export

把已验证的研究导出为 JSON、YAML 和 HTML，并附导出哈希。

- 必填：`<task>`。
- 可选：`--session`。

### study list

列出每个研究任务，附其类别、输入和已声明的选择。

没有专用参数。

### study plan

依据声明文件规划一项研究，并把该计划保留一小时。不运行任何内容。

- 可选：`--receipt`、`--factor-study`、`--binding`、`--origin`、`--sentence`、`--recovery-task-hash`、`--recovery-task-id`、`--input`。
- 必填：`--file`。

### study promote

把已探索的研究声明，在其全部股票池上作为任务运行，或复用已有结果。

- 必填：`<task>`。

### study run

把保留的计划作为任务运行，也可以同时检验一项给定的假设。

- 必填：`--plan`。
- 可选：`--hypothesis`、`--sentence`、`--recovery-task-hash`、`--recovery-task-id`。

### study show

依据计划哈希显示保留的计划：可用、已过期、无效或缺失，以及后续步骤。另外，显示依据其封存证据验证过的已保存研究，并把它的状态排在最前。

- 必填：`--plan`。

- 必填：`<task>`。
- 可选：`--session`。

### study summary

显示已完成 Alpha 研究所记录的模型、训练事实和指标，不重新验证证据。

- 必填：`<task>`。

### study verify

检查已保存的研究是否仍与已安装的代码和证据相符。不重新计算，也不创建任务。

- 必填：`<task>`。

### study verify-all

把每项已保存研究的封存证据完整验证为一个任务。该任务会让位于正在等待的工作。

- 可选：`--recovery-task-hash`、`--recovery-task-id`。

### training plan

为某一研究输入上的某个组件规划模型输入。拟合与验证放在之后的 Alpha 研究中完成。

- 必填：`--component`、`--input`。
- 可选：`--binding`、`--lifecycle`、`--recovery-task-hash`、`--recovery-task-id`。

### training run

把已规划的模型输入准备为一个任务，或复用已有结果。不拟合，也不验证任何模型。

- 必填：`--plan`。
- 可选：`--recovery-task-hash`、`--recovery-task-id`。

### training show

显示模型输入准备任务、其来源和支持情况。拟合与验证属于之后的 Alpha 研究工作。

- 必填：`--task`。

### trial list

列出特征试验及其状态和当前步骤。

没有专用参数。

### trial run

启动或重新打开一项试验：构建已规划的特征、做筛选，或重跑已完成的研究。

- 必填：`--plan`、`--task`。

### trial show

显示特征试验的各个步骤，以及完成后的比较结果。不做任何更改。

- 必填：`<trial>`。

## 小问题，秒级回答 {#small-questions-answered-in-seconds}

### analyze compare

比较一到五个标的在同一段时间内谁表现更好，并判断这种差别是否真实。返回各标的的收益数据，以及两者能否区分的结论，例如「分不出差别」。标的可以是公司代码或名称、SPY、持仓（运行中的策略）、strategy:<名称>或 sector:<名称>。

- 必填：`<names>`。
- 可选：`--since`。

- 适用情形 — 在同一时间区间比较多个标的的收益与风险。
- 其他情形 — 若需细看一只股票的近期走势，请用 analyze look。
- 后续步骤 — 用 analyze relate 查看各标的之间的联动。

**示例**

```sh
alphalattice analyze compare EXA EXB
```

**回答节选**

```json
{
  "subjects.0.figures.return.value": 0.035874,
  "subjects.0.name": "EXA",
  "subjects.1.figures.return.value": 0.050466,
  "subjects.1.name": "EXB",
  "subjects.1.verdict": "not told apart"
}
```

### analyze foretell

估计一到五个标的在下一个交易日、一周（5 个交易日）或一个月（21 个交易日）内可能的价格区间（最高价与最低价），并给出把握有多大。下结论前，先看返回结果中的样本覆盖情况。

- 必填：`<names>`。
- 可选：`--ahead`。

- 适用情形 — 基于工作区证据，评估指定标的的未来收益。
- 其他情形 — 若需查看已发生的收益，请用 analyze look。
- 后续步骤 — 先检查返回结果中的样本覆盖情况，再作判断。

**示例**

```sh
alphalattice analyze foretell EXA --ahead week
```

**回答节选**

```json
{
  "subjects.0.figures.high_price.value": 120.71,
  "subjects.0.figures.low_price.value": 113.11,
  "subjects.0.name": "EXA",
  "subjects.0.settles": "2026-08-07"
}
```

### analyze gap

判断两个名称（股票、基金或指数）的价格之比是否会回到其拟合的中心。返回该比值的拟合系数、当前偏离、超出两倍标准差的天数，以及协整与平稳性检验的结果和结论。两个名称须按拟合的顺序给出。

- 必填：`<pair>`。

### analyze look

查看一到五个标的表现如何、走势怎样，返回其收益与近期价格波动。`--amount` 可算出某个收盘日投入的美元，现在值多少；`--since` 指定计算的起始交易日。

- 必填：`<names>`。
- 可选：`--amount`、`--since`。

- 适用情形 — 查看个股收益和近期价格波动。
- 其他情形 — 若需按相同日期比较多只股票，请用 analyze compare。
- 后续步骤 — 用 analyze relate 查看与该股同向或反向变动的标的。

**示例**

```sh
alphalattice analyze look EXA
```

**回答节选**

```json
{
  "status": "ANALYZE_LOOK",
  "subjects.0.figures.return": {
    "count": 252,
    "from": "2025-07-30",
    "through": "2026-07-31",
    "unit": "fraction",
    "value": 0.035874
  },
  "subjects.0.name": "EXA"
}
```

### analyze relate

查看一到五个标的的日收益是否同步变动，以及这种联动关系是否已经改变。返回各标的之间的相关系数。

- 必填：`<names>`。
- 可选：`--since`。

- 适用情形 — 查看标的日收益的联动关系。
- 其他情形 — 若需并列查看收益与风险，请用 analyze compare。
- 后续步骤 — 如需用逐日记录做进一步检验，请用 analyze table。

**示例**

```sh
alphalattice analyze relate EXA EXB
```

**回答节选**

```json
{
  "subjects.0.name": "EXA",
  "subjects.2.figures.correlation": {
    "count": 252,
    "from": "2025-07-30",
    "through": "2026-07-31",
    "unit": "ratio",
    "value": -0.0257
  },
  "subjects.2.name": "EXB"
}
```

### analyze table

分步回答关于一只股票、若干只股票或整个名单的问题：描述某一列、生成新列，并说明某个信号之后发生了什么，以及仅凭偶然是否也会出现同样的结果。

- 必填：`<rows-from>`。
- 可选：`--keep-always`、`--save-as`、`--steps`。

- 适用情形 — 对带日期的记录依次执行分析步骤。
- 其他情形 — 若只读查询即可回答问题，请用 data ask。
- 后续步骤 — 若后续分析需要复用结果，请用 --save-as 保存表格。

**示例**

```sh
alphalattice analyze table 'SELECT symbol, day, close FROM price ORDER BY symbol, day LIMIT 10' --steps '[{"do":"describe","columns":["close"]}]'
```

**回答节选**

```json
{
  "found.0.columns.close.mean": 101.376,
  "found.0.do": "describe",
  "table.rows": 10
}
```

### script run

把你自己的一个 Python 文件作为这项工作的一个步骤运行，文件可以把这些命令当作函数调用（`from alphalattice import script`）。每次调用都像直接输入命令一样计数，文件打印的内容也会保存。

- 接受的参数：`--output`、`<file>`、`<args>`。

## 组合 {#portfolio}

### book draft

依据已完成 Alpha 研究中的某个候选，起草一份组合持仓声明。

- 必填：`--candidate`、`--task`。

### book export

导出一份交付报告，把所选持仓与其比较结果、风险链接和审查绑定在一起。

- 可选：`--commentary`、`--question`、`--left`、`--review`、`--right`、`--risk-report`。
- 从以下几组参数中选一组：(`--task` 和 `--receipt` 和 `--session`) 或 (`--update` 和 `--update-publication` 和 `--basis`)。

### portfolio risk

显示一个带日期的持仓可能亏损多少：承担其风险的是什么，过去的下跌会造成多少损失，以及模型当时是否判断正确。

- 必填：`<task>`。
- 可选：`--beside`。

- 适用情形 — 使用组合更新的任务 ID 查看对应日期的组合风险。
- 其他情形 — 若需比较成分标的的收益联动，请用 analyze relate。
- 后续步骤 — 查看任务记录，了解结果依据的输入和决策。

**示例**

```sh
alphalattice portfolio risk a1fa0001-000
```

**回答节选**

```json
{
  "companies": 2,
  "covered_weight": 1.0,
  "risk_as_of": "2026-07-31",
  "status": "BOOK_RISK"
}
```

### portfolio show

读取某个确定持仓已保存的报告，或其最新的 Forward 综合结果。

- 必填：`<task>`。
- 可选：`--performance`、`--portfolio-scope`、`--session`。

### release freeze

按已保存开发结果的哈希，把它冻结为待定稿的候选版本。

- 必填：`--result`。

### release show

显示已冻结候选版本的发布状态及下一项允许的操作。它不授予任何权限。

- 必填：`<candidate>`。

### result compare

比较两个已保存的已安装策略结果：列出不同的控件，并对比各项指标。不指定胜者。

- 必填：`--left`、`--right`。

### result export

返回已保存结果的导出清单。不重新计算。

- 必填：`<result>`。

### result list

列出结果的元数据，选定时可限定为某个任务。不打开报告。

- 可选：`--task`。

### result show

打开已保存结果的报告：回测时间窗口、持仓、控件和读数。不重新运行。

- 必填：`<result>`。
- 可选：`--session`。

### risk-link add

把一份已完成的风险研究报告作为证据附到组合持仓上。持仓权重不变。

- 必填：`--risk-study`、`--task`。
- 可选：`--scope`。

### risk-link export

把某个组合持仓的一份已关联风险报告导出为 HTML，并附其哈希。

- 必填：`--risk-report`、`--task`。

### risk-link list

列出关联到某个组合持仓的风险报告，每份附其导出请求。

- 必填：`--task`。

### strategy activate

在 Daily 中运行符合条件的已安装研究策略。若已安装某个组合持仓，则按其所选持仓的仓位规模运行。

- 必填：`<task>`。
- 可选：`--dir`、`--person-said`。

### strategy build

按默认设置，在工作区的同一份输入上完成研究策略所需的 Alpha 和风险研究，再准备并安装策略。下一项 Alpha 研究的区间确定后，风险研究与它同时进行。每个任务都跟踪到结束，遇到第一处需要停下的地方就返回。

- 接受的参数：`--output`、`--study`、`--max-wait`、`--notify`。

### strategy check

在受限的独立进程中，用几天虚构的日期运行一个策略文件。通过则结束；否则由第一个故障指出问题所在，以及需要修改的内容。

- 可选：`<name>`。

- 适用情形 — 检查策略文件能否加载，并在受限环境的小样本上运行。检查通过后，tried_before 列出工作区内同一名单的历史试验，包括目标下的试验和独立试验。失败和表现更差的试验排在前面，各组按登记时间从新到旧排列。每条包含标签、改动、结果和原先给出的概率。omitted 统计因五条或 1,200 字符上限而省略的试验。
- 其他情形 — 检查通过后，如需正式评估，请用 strategy judge。
- 后续步骤 — 用 strategy judge 评估检查通过的文件。

**示例**

```sh
alphalattice strategy check example
```

**回答节选**

```json
{
  "sample.days": 12,
  "status": "PASSED",
  "strategy": "example"
}
```

### strategy controls

显示策略准备声明的格式，以及它可以使用的已完成 Alpha 研究与风险研究。

没有专用参数。

### strategy days

把策略文件在某段时间内每天接收到的内容，写入一个 Parquet 文件夹，供你自行研究。截止日期为最后一个交易日的前一年。

- 必填：`--first-day`、`--last-day`。

### strategy deactivate

停止正在运行的策略，或指定的策略。其历史仍可读取。是否停用，由你决定。

- 可选：`--person-said`、`<package>`。

### strategy deploy

就投入运行某项策略，向你提出一个问题：什么启动、什么停止、由哪个会话启动，以及每日计划做什么。你同意后即启动。

- 必填：`<strategy-name>`。
- 可选：`--dir`、`--person-said`、`--beside`、`--in-place-of`。

### strategy install

把已准备好的策略作为非默认研究安装到本工作区。运行中的服务会立即提供其软件包。

- 必填：`--task`。

### strategy judge

对已检查的策略或模型文件做检验，或把某策略的至多 30 个版本作为一组检验。不带参数地重复执行时，读取最新的检验结果；中断后会接着继续；有一个月的新数据时也会继续。

- 必填：`<strategy-file>`。
- 可选：`--changed-from`、`--sentence`、`--search-overrun-reason`、`--change`、`--considered`、`--vary`、`--tried-in-scripts`。
- `--idea`, `--label`, `--chance`. 新评估须提供全部三项。三项均省略时可读取或继续同一文件内容的最近一次评估。

- 适用情形 — 提交已检查的策略进行评估，或读取现有评估。首次返回策略评估时，tried_before 的名单范围、排序和省略数量与 strategy check 相同。若无法找到改动来源，返回结果可列出最多三个相近的试验，并给出已填好第一个试验编号的重试命令。请用早先的试验编号，或者用策略文件名指向该文件当前的内容。
- 其他情形 — 提交前请先用 strategy check 验证文件。
- 后续步骤 — 若返回结果启动了任务，请跟进该任务。

**示例**

```sh
alphalattice strategy judge example --idea 'Hold the sample list' --label 'Example strategy' --chance 0.5
```

**回答节选**

```json
{
  "next_requests.status.operation": "STATUS",
  "status": "ADMITTED"
}
```

### strategy limits

显示所有策略持仓上你设定的上限，附各项上限的最近一次变更，以及因下跌而暂停买入的策略。

没有专用参数。

### strategy new

写入一个可直接运行的策略文件，放入工作区的 strategies 文件夹。之后由作者编写每天持有的内容。

- 可选：`<name>`、`--like`、`--from-table`、`--score`、`--names`、`--keep`、`--days`、`--largest`、`--cash`。

- 适用情形 — 新建可编辑的策略文件，可从现有模板开始，也可按已保存表格的一列打分生成。
- 其他情形 — 若策略文件已存在，请用 strategy check 检查。
- 后续步骤 — 编辑后用 strategy check 检查文件。

**示例**

```sh
alphalattice strategy new example --like hold-the-list
```

**回答节选**

```json
{
  "file": "strategies/example.py",
  "status": "WRITTEN"
}
```

### strategy plan

依据已提升的 Alpha 研究和风险研究，规划一次策略准备。不运行任何内容。

- 必填：`--file`。
- 可选：`--recovery-task-hash`、`--recovery-task-id`。

### strategy reproduce

依据判断时已知的价格，重新推算一份已保存的结论，并说明结果是否相同。不录入任何试验，也不改变任何结果。

- 必填：`<trial>`。

### strategy run

依据已规划策略的 Alpha 研究和风险研究，把它的组合输入准备为一个任务。

- 必填：`--plan`。
- 可选：`--recovery-task-hash`、`--recovery-task-id`。

### strategy set-limit

提议为所有策略持仓设定上限，或设定某策略在下跌后是否重新买入。它向你提出一个问题，并在你同意后执行。收紧上限无需提问。

- 可选：`--deepest-fall`、`--largest-name`、`--largest-sector`、`--open-again`、`--remove`、`--person-said`、`--traded-a-day`。

### strategy show

显示策略准备任务，它已准备的内容，以及仍缺少的部分。

- 必填：`--task`。

### strategy watch

把已结算的结果与每个运行中策略的历史区间相比，显示持续落后始于何时。指定某个策略时，显示它的每日结果。

- 可选：`--package`。

- 适用情形 — 查看工作区所跟踪策略的当前状态。
- 其他情形 — 若需在安装前评估策略文件，请用 strategy judge。
- 后续步骤 — 打开待查策略对应的记录。

**示例**

```sh
alphalattice strategy watch
```

**回答节选**

```json
{
  "status": "WATCHED",
  "strategies": []
}
```

### strategy-book controls

列出已安装策略持仓的控件，附默认值和上限。

- 可选：`--package`。

### strategy-book preview

依据控件预览已安装策略的持仓：时间窗口、复用情况和工作量。不运行任何内容。

- 必填：`--file`。
- 可选：`--recovery-task-hash`、`--recovery-task-id`。

### strategy-book review

运行或复用已安装策略在完整区间上的持仓；给出 `--update` 时，读取某日已公布的持仓。随后准备证据，并写出每位分析师的文件包。每个任务都跟踪到结束，遇到第一处需要停下的地方就返回。

- 接受的参数：`--output`、`--package`、`--dir`、`--cro-dir`、`--update`、`--as-of`、`--preparation`、`--max-wait`、`--notify`。

### strategy-book run

依据控件运行已安装策略的持仓，或复用完全相同的已保存结果。

- 必填：`--file`。
- 可选：`--recovery-task-hash`、`--recovery-task-id`。

## 证据与首席风险官（CRO）审查 {#evidence-and-cro}

### analyst-reads set

转达你对某次审查的 Analyst 文件包由谁阅读的回答。该回答适用于之后的审查，但以其所回答问题的范围为限。

- 必填：`--bundles`、`--mode`。
- 可选：`--person-said`。

### analyst-reads show

显示审查的 Analyst 文件包由主审如何阅读、你现行的回答，以及该回答涵盖的文件包数量。

- 可选：`--bundles`、`--analyst-reads-bytes`、`--dir`。

### bundle prepare

在某位专家自己的目录中编写或续写其完整的文件包，并指定其答案文件。

- 必填：`--role`、`--dir`。
- 可选：`--unit`、`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--task`、`--tryout-ranking`、`--update-publication`、`--update`。

### bundle submit

提交某个智能体对其文件包的答案。服务接受它，或逐条指出问题。

- 必填：`--file`、`--dir`。
- 可选：`--key`。

### committee ask-daily

提出你的 Daily 投委会问题，但不改变工作区设置。

没有专用参数。

### committee daily

设定你转达的投委会选择，适用于之后的 Daily 日期。选择关闭时提供 PM 的观点；选择投委会时，按需召开一轮投委会。已开始的投委会轮次会继续，直至出具报告；首次使用时则召开自己的投委会。

- 必填：`--enabled`。
- 可选：`--person-said`。

### committee open

就某个日期已公布的持仓开启投资委员会，或读取已开启的那一次。为各成员提供其文件包；`bundle prepare` 把文件包写入一个新建、空白或匹配的目录。

- 必填：`--update`。

### committee show

显示投委会一轮的状态：其阶段、成员、分歧要点，以及某位成员尚未看到的消息。

- 必填：`--update`。
- 可选：`--key`、`--role`、`--seen`、`--wait-seconds`。

### committee submit

把一位成员的消息提交到投委会的一轮会议，并依其规则检查。

- 必填：`--key`、`--file`、`--role`、`--update`。

### committee verdict

把一位成员的消息发送到投委会的会议，并依其规则检查。

- 接受的参数：`--file`、`--key`、`--role`、`--update`、`--from`、`--choices`、`--output`、`--format`、`--wait`、`--max-wait`、`--list-next`、`--next-from`、`--section`。

### committee wait

以一位投委会成员的身份等待会议发给它的内容：公开的立场、质询、对其消息的回复或裁定，或会议结束。

- 接受的参数：`--output`、`--update`、`--role`、`--key`、`--seen`、`--max-wait`、`--notify`、`--section`。

### evidence continue

再允许一次有边界的来源阅读会话，依据已准备的证据材料包，作为一个任务。

- 必填：`--continues`、`--spans`、`--session-limit`、`--task`、`--window-limit`。
- 可选：`--unit`、`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--update-publication`、`--update`。

### evidence documents

列出工作区保留的 SEC 文件，最新的在前，分页显示。不获取任何文件。

- 可选：`--page`。

### evidence export

导出一份已发布的 CRO 审查，附其审查材料和已验证的证据段落。

- 可选：`--citation-entity`、`--citation-page`、`--citation-unit`、`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--prior-review`、`--result`、`--review`、`--update-publication`、`--update`。

### evidence install

在运行中的服务上，把一个证据来源包作为任务安装，包括其环境、模型、获取、索引和发布。安装后即刻提供服务。

- 必填：`--setup`。
- 可选：`--person-said`。

### evidence ledger

读取某个持仓的发行人与主题阅读台账，依据其封存的证据材料包，每页 20 组。

- 可选：`--receipt`、`--study`、`--handoff`、`--page`、`--session`、`--basis`、`--result`、`--update-publication`、`--update`。

### evidence packet

为一位 Analyst 交付一份已准备的证据材料包，可整体交付，也可分部分交付，或只交付选定的细节。

- 必填：`--task`。
- 可选：`--context`、`--budget`、`--part`、`--detail`、`--unit`、`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--update-publication`、`--update`、`--view-entity-id`、`--view-from`、`--days`、`--view-to`、`--view-topic`。

### evidence preview

预览某个持仓的证据准备：范围、来源和前置条件。不创建任务，也不做获取。

- 可选：`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--recovery-task-hash`、`--recovery-task-id`、`--result`、`--update-publication`、`--update`。

### evidence quote

打开搜索到的文件，或依据公告中逐字出现的一句话，把某家公司列入其清单。

- 必填：`--file`、`--search`。

### evidence refresh

请求刷新证据。产品本身不运行模型，因此请改用 `bundle prepare`。

- 可选：`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--update-publication`、`--update`。

### evidence run

为某个持仓，或五分钟试验的排序持仓，把证据准备为一个任务：获取、阅读并封存来源。不生成任何发现。

- 可选：`--as-of`、`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--preparation`、`--recovery-task-hash`、`--recovery-task-id`、`--result`、`--tryout-ranking`、`--update-publication`、`--update`。

### evidence search

向 SEC 自身的全文检索提出查询，看某些公司的哪些文件含有某个短语，并读取各文件的受理时间。不打开任何文件的正文。

- 必填：`--file`。

### evidence select

记录某个持仓的审查所依据的已发布分析。拒绝不符合资格的分析。

- 必填：`--analysis`。
- 可选：`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--update-publication`、`--update`。

### evidence show

显示某个持仓的证据与 CRO 状态，从准备到已发布的审查。

- 可选：`--citation-entity`、`--citation-page`、`--citation-unit`、`--detail`、`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--review`、`--update-publication`、`--update`、`--view-entity-id`、`--days`、`--view-topic`。

### evidence submit

提交 Analyst 对已准备证据材料包的答案。被接受的发现将作为任务发布。

- 必填：`--file`、`--context`、`--task`。
- 可选：`--unit`、`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--tryout-ranking`、`--update-publication`、`--update`。

### evidence-consent set

设定官方 SEC 获取的同意范围：每个发行人的文件数、文件总数和字节数。

- 必填：`--per-issuer`。
- 可选：`--bytes`、`--documents`、`--person-said`。

### evidence-consent show

显示官方 SEC 获取的同意情况，以及它允许的预算。

没有专用参数。

### review continue

提交文件夹中每位成员的答复，并跟踪各项公布。分析师完成后，写出首席风险官（CRO）的文件包；CRO 完成后，读取审查结果和策略的启用提议。遇到第一处需要停下的地方就返回。

- 接受的参数：`--output`、`--dir`、`--cro-dir`、`--package`、`--max-wait`、`--notify`、`--section`。

### review dossier

交付某个持仓的 CRO 审查材料和答案契约。审查材料较大时分部分交付。

- 可选：`--budget`、`--part`、`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--dossier`、`--read-at`、`--update-publication`、`--update`。

### review finding

交付一项 CRO 发现，附其已验证的引证证据。

- 必填：`<finding>`。
- 可选：`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--dossier`、`--review`、`--read-at`、`--update-publication`、`--update`。

### review request

请求对某个持仓做 CRO 审查。产品本身不运行模型，因此请改用 `bundle prepare`。

- 可选：`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--update-publication`、`--update`。

### review submit

提交某位 CRO 对其审查材料的答案。被接受的风险将作为任务发布。

- 必填：`--file`、`--dossier`、`--policy`、`--schema-hash`。
- 可选：`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--read-at`、`--update-publication`、`--update`。

## 数据与更新 {#data-and-updates}

### automation set

用 --enabled 配合 --packages 设定更新排程；或用 --capital-usd 配合 --package，为某个持仓声明供投委会使用的资金。

- 可选：`--person-said`。
- 从以下几组参数中选一组：(`--enabled` 和 `--packages`) 或 (`--package` 和 `--capital-usd`)。

### automation show

显示每日研究更新是否开启、其软件包和下一次到期时间。

没有专用参数。

### calibration plan

依据已发布的评分快照，规划某个软件包组合输入的校准。不拟合任何内容。

- 必填：`--snapshot`、`--package`。
- 可选：`--recovery-task-hash`、`--recovery-task-id`。

### calibration run

依据校准计划，把某个软件包的组合输入准备为一个任务，或复用已有结果。

- 必填：`--plan`。
- 可选：`--recovery-task-hash`、`--recovery-task-id`。

### calibration show

显示一个校准任务，或某策略最新的校准，以及它发布的组合输入。

- 可选：`--package`、`--task`。

### data-update confirm

按计划哈希批准一项拟议的数据变更，准许其任务。随后由 `run` 执行。

- 必填：`--plan`。
- 可选：`--later`、`--person-said`。

### data-update plan

规划一次数据更新：到期的来源检查、数据与特征维护，以及股票池成分的变动。不获取任何内容。

- 可选：`--recovery-task-hash`、`--recovery-task-id`。

### data-update run

在工作区的网络访问范围内，把已规划的数据更新作为任务运行。

- 必填：`--plan`。
- 可选：`--recovery-task-hash`、`--recovery-task-id`。

### data-update show

显示工作区的数据状态和最新的数据更新任务，或指定的那一个。

- 可选：`--task`。

### direction keep

保存你对研究今后应如何开展的原话。此后每项研究开始时都会收到这些内容。它不授予任何权限，也不启动任何内容。

- 必填：`--said`。

### direction list

列出你关于研究应如何开展的原话：现行的方向（最新的在前），以及你已收回的方向。

没有专用参数。

### direction take-back

依你的原话收回你的某项研究方向。之后的研究不再接收该方向，但它仍保留在记录中。

- 必填：`--direction`、`--said`。

### experience about

修正某条已记录经验所针对的内容，使之后的相关工作能找到它。所给列表替换原有的列表。

- 必填：`--about`、`--lesson`。

### experience brief

在指定时间，读取针对某个目标的新工作之前需要了解的内容，并以 token 预算为限。当前的决定和经验排在已保存的复盘之前；该目标自身的复盘排在工作区内同类目标的复盘之前。

- 必填：`--goal`。
- 可选：`--budget`、`--known-at`。

### experience class

在指定时间读取某个试验所属类别的全部试验，跨目标、工作区和智能体：每个成员及其指标，每项指标的离散程度，以及搜索规模。

- 必填：`--of-trial`。
- 可选：`--known-at`、`--width`。

### experience list

读取已保存的复盘，以及已记录的试验、指标、结论和经验。

- 可选：`--hypothesis`、`--method`、`--from-workspace`、`--goal`、`--limit`。

### experience recall

在某个工作区内，按相关度、新近度和重要性召回最相关的经验，并以指定时间为准。每条附其文本、所属试验类别，以及任何已不再成立的引用事实。在检索模型安装之前，仅使用全文检索部分，并注明缺失的向量部分及其安装方式。

- 必填：`--query`。
- 可选：`--known-at`、`--limit`、`--from-workspace`。

### experience record

记录一份复盘对已结束试验、任务或目标的说明，附其结论。服务把说明转为经验，其中每条教训各自独立成立。

- 必填：`--file`、`--reviews`、`--verdict`。

### experience research

在指定时间读取某个目标的完整研究：其问题、所获教训，以及为该目标依次尝试过的每个策略文件或研究，附其结果和须达到的标准。不指定目标时，读取未归属任何目标的尝试。

- 可选：`--known-at`、`--goal`。

### experience sql

与 `data ask` 一样，对历史的视图和市场的视图执行一条只读 SELECT 查询。

- 必填：`--statement`。

### experience weigh

记录之后的工作或教训对某条早先教训的发现：它说的是相同的内容，还是实际上不同；这条教训在那里成立还是不成立，以及理由。

- 必填：`--by`、`--found`、`--lesson`、`--why`。

### history list

分页列出过去的研究、已安装的结果、更新和 CRO 审查。

- 可选：`--as-of`、`--cursor`、`--entry`、`--kind`、`--limit`、`--binding`、`--input`、`--package`。

### input confirm

确认一项已规划的研究输入采集，并以任务封存一个新的输入版本。

- 必填：`--plan`。
- 可选：`--person-said`、`--recovery-task-hash`、`--recovery-task-id`。

### input list

列出每个研究输入及其版本，并标出无法读取的版本。

没有专用参数。

### input plan

依据本地来源规划封存某研究输入的新版本。不使用网络。

- 必填：`<input>`。
- 可选：`--recovery-task-hash`、`--recovery-task-id`。

### input show

显示一个输入采集任务及其发布的输入版本。

- 必填：`--task`。

### issue confirm

记录一项数据问题的选项。对于持仓中的公司，须经你同意或授权。

- 必填：`<case>`、`--evidence-hash`、`--option-hash`、`--option`。
- 可选：`--grant`、`--person-said`。

### issue delegate

授权自动化为因数据审查而受阻的准备工作确认某一项选项。

- 必填：`<case>`、`--evidence-hash`、`--option-hash`、`--option`、`--task`。
- 可选：`--person-said`。

### issue list

按页或按确切案件列出数据问题，附证据、选项、决定和授权。

- 可选：`--case`、`--cursor`、`--limit`。

### issue preview

预览某个数据问题的一项选项的后果。不应用任何内容。

- 必填：`<case>`、`--evidence-hash`、`--option-hash`、`--option`。

### issue reopen

收回你作出的决定，即不再因其价格而搁置某家公司。

- 必填：`<data-issue-symbol>`。
- 可选：`--data-issue-quarantine-hash`、`--person-said`。

### issue revoke

按哈希撤销某项数据问题的授权。

- 必填：`--grant`。
- 可选：`--person-said`。

### portfolio-update plan

规划一次组合更新，以结算某个已安装软件包已观察到的交易日。不拟合任何内容。

- 必填：`--package`。
- 可选：`--through`、`--prepared-input`、`--recovery-task-hash`、`--recovery-task-id`。

### portfolio-update run

把已规划的组合更新作为任务运行，或复用完全相同的已发布结果。

- 必填：`--plan`。
- 可选：`--recovery-task-hash`、`--recovery-task-id`。

### portfolio-update show

显示一个组合更新任务，或某策略最新的更新，以及它发布的持仓。

- 可选：`--package`、`--task`。

### preparation confirm

启动已规划的工作区准备。命令会在工作区的首次使用目标下启动一次准备；或在你的授权下恢复一次准备。

- 必填：`--plan`。
- 可选：`--grant`、`--person-said`、`--recovery-task-hash`、`--recovery-task-id`。

### preparation plan

规划首次使用时的工作区准备，或恢复已中止的准备。不获取任何内容。

- 可选：`--recovery-task-hash`、`--recovery-task-id`、`--names`。

### preparation preview

显示正在运行的准备目前的进展：其股票池，随后是已加载上市证券之上的初步市场视图。它从不生成输入。

- 可选：`--task`。

### preparation show

显示最新的准备任务，或指定的那一个，以及它发布的输入。

- 可选：`--task`。

### record judge

记录你对已完成研究、因子试验或回测的结论：采纳、重做或弃用。它不更改任何结果，不启动任何内容，并会告知其智能体。

- 必填：`<id>`、`--word`。
- 可选：`--person-said`、`--replaces`、`--said`。

### record list

列出工作区中做过的全部事项，最近更新的在前，并分页显示。每条附其编号和标题、所提出的问题、所得结果、所获教训、现状，以及尝试过的文件数。

- 可选：`--cursor`、`--limit`、`--kind`、`--state`、`--words`。

- 适用情形 — 在打开具体记录前，先检索已保存的研究条目。
- 其他情形 — 若已掌握记录 ID，请用 record show。
- 后续步骤 — 将列表中的 ID 交给 record show。

**示例**

```sh
alphalattice record list
```

**回答节选**

```json
{
  "entries.0.title": "Compare two sample shares",
  "status": "RECORD",
  "total": 1
}
```

### record show

按编号（或编号的末八位字符）显示一条记录的全部内容：其依据、未完成的部分、所获教训、后续步骤，以及它停在何处、凭什么请求继续。加上 `--export` 时，同时把它的报告生成为一页。

- 必填：`<id>`。
- 可选：`--export`。

- 适用情形 — 按 ID 查看一条已保存的记录。
- 其他情形 — 若需查找该记录的 ID，请用 record list。
- 后续步骤 — 按返回结果提供的链接查看相关记录。

**示例**

```sh
alphalattice record show 00000102
```

**回答节选**

```json
{
  "state": "running",
  "status": "RECORD_ENTRY",
  "title": "Compare two sample shares"
}
```

### research-update plan

规划运行中策略所需的各个阶段，截止到最近一个已完成的交易日，或 --date 指定的交易日之前的收盘。用 --package 指定多个策略中的某一个。

- 可选：`--through`、`--date`、`--recovery-task-hash`、`--recovery-task-id`、`--package`。

### research-update run

把已规划的研究更新作为一个任务运行，或复用完全相同且已完成的结果。

- 必填：`--plan`。
- 可选：`--recovery-task-hash`、`--recovery-task-id`。

### research-update show

显示一个研究更新任务，或某策略最新的更新，以及它发布的持仓。

- 可选：`--package`、`--task`。

### score plan

规划某个软件包模型在某一形成交易日的评分。尚未评分。

- 必填：`--package`。
- 可选：`--component`、`--session`、`--recovery-task-hash`、`--recovery-task-id`。

### score run

把已规划的评分作为任务运行，或复用完全相同的已发布评分。

- 必填：`--plan`。
- 可选：`--recovery-task-hash`、`--recovery-task-id`。

### score show

显示一个评分任务，或某策略最新的评分，以及它发布的评分快照。

- 可选：`--package`、`--task`。

## 工作区维护 {#the-workspaces-care}

### backup list

列出已保留的备份代数及备份根目录。不生成新备份。

没有专用参数。

### backup restore

只凭备份根目录，把某一代备份中的内容恢复到一个新文件夹。

- 接受的参数：`--output`、`--dir`、`--generation`、`--workspace-id`、`--root`。

### backup run

把工作区无法重建的内容备份到工作区之外，并保留最新的若干代。

- 可选：`--keep`。

### cpu-budget set

设定 CPU 预算（auto 或核心数），或设定可同时等待的任务数。

- 可选：`--cores`、`--running`、`--queue`。

### cpu-budget show

显示 CPU 预算、机器负载，以及可同时等待的任务数。

没有专用参数。

### host stop

在安全点停止本工作区的服务，并保留任务以便之后恢复。

没有专用参数。

### incident list

列出监督器的事件记录，未处理的在前，并附对每项事件已采取的处理。

没有专用参数。

### incident remediate

执行服务为某个未处理事件提供的一项补救措施：取消、恢复或重新规划。

- 必填：`<incident>`、`--remedy`、`--task`。
- 可选：`--expected`。

### network set

开启或关闭本工作区的网络访问。

- 必填：`--enabled`。
- 可选：`--person-said`。

### network show

显示本工作区能否访问网络，以及决定该设置的依据。

没有专用参数。

### source forget

列出你的一个数据源带来的内容，经你确认后删除，备份中的副本也一并删除。

- 接受的参数：`--output`、`<name>`、`--confirm`、`--person-said`、`--asked`。

### storage cap

显示运营方设定的存储上限、其自动估算值，以及可用磁盘空间。

没有专用参数。

### storage confirm

执行存储计划：删除其中指定的面板数据分块、缺失工作区的数据，或某来源的数据行。

- 必填：`--plan`。
- 可选：`--person-said`、`--source`。

### storage pin

拒绝此操作：研究输入不接受固定，检索存储也不保留证据索引。

- 必填：`--binding`、`--pinned`。
- 可选：`--person-said`。

### storage plan

规划存储清理，清理对象为面板数据分块、每个缺失的工作区，或某来源的数据行。须经确认后方可执行。

- 可选：`--source`。

### storage rebuild

已弃用：拒绝执行。检索存储不保留证据索引。

- 必填：`--index`。

### storage reclaim

列出具体的存储清理计划，经你确认后执行。

- 接受的参数：`--output`、`--confirm`、`--person-said`、`--asked`。

### storage set

把工作区存储上限设为 auto，或设为一个正整数的字节数。已保留的工作成果不受影响。

- 必填：`--cap-bytes`。

### storage show

显示存储占用、证据字节数、待清理项目和缺失的工作区。

没有专用参数。

### upgrade acknowledge

按集合哈希，记录你在升级概览中看到的已安装标识。

- 必填：`<upgrade-set>`。

### upgrade show

显示已安装的升级改变了什么：已保存的研究、审查和等待中的任务。

没有专用参数。

### usage-reading set

为本工作区开启或关闭对已绑定智能体会话使用情况的读取。

- 必填：`--enabled`。
- 可选：`--person-said`。

### usage-reading show

显示服务能否接收并读取原生的智能体遥测数据，以及它保留哪些内容。

没有专用参数。

## CLI 本身 {#the-cli-itself}

### answer show

在本地读取一份已保存的完整回答，不需要服务，也不重新核对。两种视图都会完整显示所选内容。`--output` 保存完整的快照读数，包括原来的回答；其中保存的后续请求不会发送。

- 接受的参数：`--output`、`--file`、`--section`、`--list-sections`、`--format`。

### demo

打开一个已完成的工作台示例，不需要数据和智能体，也不需要回答任何问题。

- 接受的参数：`--port`、`--no-browser`。

### demo show

读取示例中的研究，作为第一次研究前的参考。它不是证据。

### event declare

记录本客户端就其自身工作在活动流中声明的一个事件。

- 必填：`--file`。

### operation list

列出每项操作及其必填和允许的字段，以及请求格式。

- 可选：`--schema-operation`、`--package`。

### problem report

写出一份已去除敏感信息的问题报告，供你查看。发送前需要你同意。

- 接受的参数：`--output`、`--sentence`、`--expected-route`。

### request

发送一份完整的请求文件，或已保存回答中的一个后续请求。

- 接受的参数：`--file`、`--from`、`--action`、`--choices`、`--output`、`--format`、`--save-declaration`、`--wait`、`--max-wait`。

### schema show

显示一条命令的请求格式（一条命令含两种操作时分别列出）、回答格式和 YAML 模板。

- 接受的参数：`--output`、`<command>`。

### search docs

用一句话说明你想做什么或想知道什么，返回最接近的文档章节、命令、被拒绝时的解决办法或相关知识。问一个词的含义时，会先用一句话解释。不需要服务或工作区，也不改变任何内容。

- 接受的参数：`<sentence>`。

### serve

为当前工作区启动本机网页服务（Host）。

- 接受的参数：`--stop-on-stdin`、`--detach`、`--resident`、`--no-resident`、`--no-browser`、`--new-research`、`--use-this-copy`、`--port`。
