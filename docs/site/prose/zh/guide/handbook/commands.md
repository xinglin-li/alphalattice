<!-- Generated from the CLI parser and the command registry. -->
# 命令清单

列出全部命令，按用途分组。平时直接对智能体提要求即可，它会选用合适的命令；想自己在终端中运行，或想了解智能体能做什么时，再查这一页。

每条命令前加 `alphalattice`。通用选项和保存回答的方法见[使用命令行](cli.md)，参数的类型和范围用 `--help` 查看。示例取自一个使用合成数据的离线工作区。

这里的命令都不会下单，给出的持仓只是研究结果。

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

- `--basis`
- `--choices`
- `--citation-entity`
- `--citation-page`
- `--citation-unit`
- `--cursor`
- `--detail`
- `--evidence-hash`
- `--expected`
- `--from`
- `--from-workspace`
- `--handoff`
- `--hypothesis`
- `--known-at`
- `--lesson`
- `--lifecycle`
- `--list-next`
- `--new-research`
- `--next-from`
- `--option`
- `--option-hash`
- `--part`
- `--question-code`
- `--question-id`
- `--read-at`
- `--recovery-task-hash`
- `--recovery-task-id`
- `--repeat`
- `--review`
- `--road-id`
- `--road-inputs`
- `--session-id`
- `--since`
- `--source`
- `--through`
- `--tryout-ranking`
- `--unit`
- `--until`
- `--until-offered`
- `--update-publication`
- `--view-entity-id`
- `--view-topic`
- `--wait`
- `--wait-seconds`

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

列出最近在这里做过的事：由谁做的，属于哪项工作。

按智能体会话和目标分组，列出最新的请求，每条附其要读取的内容。

- 可选：`--limit`。

**示例**

```sh
alphalattice activity recent --limit=20
```

### activity refusals

统计最近若干天（默认 30 天）内的拒绝次数，按出现频次从高到低排列，便于找出最常被拒绝的操作。

- 可选：`--days`。

### activity wait

等待一项正在运行的工作，结束或需要处理时立即返回。

等待一个任务或某个目标下的工作结束，或等到需要你决定为止。`--max-wait` 设定最长等待时间，至多一小时。

- 接受的参数：`--output`、`--task`、`--max-wait`、`--notify`、`--each-stage`、`--section`。

- 后续步骤 — 它在完成、停止、需要答复或等待到上限时返回，说明是哪一种，并给出查看用的命令。

**示例**

```sh
alphalattice activity wait --task=01a2bfb2-020
```

### data ask

用一条 SQL 查询本机保存的行情、公司、股票池和公告。

对 `data show` 列出的视图执行一条只读 SELECT 查询，最多返回 1,000 行。被拒绝的语句会说明该如何修改。

- 必填：`--sql`。

- 适用情形 — 用一条只读 SQL 查询价格、因子值、公司、名单和公告，结果行数有限。
- 其他情形 — 超过 1,000 行或需要文件时，用 `data take`。

**示例**

```sh
alphalattice data ask "SELECT symbol, count(*) AS sessions FROM price GROUP BY symbol ORDER BY symbol"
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

获取本机股票池以外的公司或基金（每次最多 20 个）的行情，以及这些公司披露的数据。

从 Yahoo 获取最多 20 家公司的日线价格、拆股和分红数据，受工作区网络设置约束。这些公司都不属于工作区内任何指数成分列表，可按代码或名称指定。你同意使用 SEC 文件后，还会获取各公司的公告和带日期的财务数据。已持有的数据不会重复索取。

- 必填：`<companies>`。

- 后续步骤 — 取回的数据由 `analyze look` 和 `data ask` 读取。

**示例**

```sh
alphalattice data fetch RKLB SPY
```

### data show

列出本机有哪些数据可以查询：每张表的列、覆盖的日期和行数。

列出数据查询可以读取的内容：价格、公司、指数成分列表和公告的视图。每个视图列出各列的说明、覆盖的时间跨度、行数和已提交过的查询，并列出历史记录的视图。用它查看工作区提供哪些视图和字段。

没有专用参数。

- 适用情形 — 查看工作区提供的市场数据视图与字段。
- 后续步骤 — `data ask` 回答对这些数据提出的问题。

**示例**

```sh
alphalattice data show
```

**回答节选**

```json
{
  "market.price.columns.close": "The day's last price, adjusted for splits and never for dividends.",
  "market.price.columns.day": "The trading day.",
  "market.price.columns.symbol": "The symbol the share trades under today, or last did, for all its days. Where another company has it now, the earlier one is named by it and its number, as SGEN.US8125781026."
}
```

### data take

把指定公司的行情，或本机保存的整张表，导出为 CSV 或 Parquet 文件。

把价格、公司、名单或公告的整张表写入一个 CSV 文件；加上 `--as parquet` 则写入 Parquet 文件。内容可以来自一条 SELECT 查询的结果，也可以是 `--names` 或 `--list` 指定的公司，并按指定的字段和日期范围导出。

- 可选：`--as`。
- `--fields`, `--first-day`, `--last-day`. 这些选项仅适用于按公司或名单导出。
- `--sql`, `--names`, `--list`. 请从 SELECT 语句、公司名称或名单中任选一种输入。

- 适用情形 — 将市场数据查询结果写入 CSV 或 Parquet。
- 其他情形 — 只看少量结果时，用 `data ask`。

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

记录用户对一个待定问题的回答。

记录你对智能体所提问题的回答，或对待定插件启用的决定。转达此回答的智能体须在 `--person-said` 中给出你的原话。

- 必填：`--answer`、`--decision`。
- 可选：`--person-said`。

- 其他情形 — 查看待回答的问题，用 `decision list`。

**示例**

```sh
alphalattice decision answer --decision=01a2bfb2-020 "--answer=<approve or decline or another choice it offers, as they said>" "--person-said=@said.txt" "--asked=@asked.txt"
```

`said.txt`:

```text
<their words>
```

`asked.txt`:

```text
<the question as that decision puts it>
```

文件中只写用户就此事说过的原话，文件末尾的换行不计入。

### decision list

列出所有等待用户回答的问题。

列出所有等待你决定的事项，每项附带处理它的请求。

- 可选：`--decision`、`--wait-seconds`。

- 后续步骤 — 由用户决定，`decision answer` 负责转达。

**示例**

```sh
alphalattice decision list
```

### decision wait

等待用户回答一个问题，最多两分钟。

等待你回答一个问题，最多两分钟。你在打开的工作台上回答，或由智能体转达后，命令立即返回。

- 接受的参数：`--output`、`--decision`、`--section`。

**示例**

```sh
alphalattice decision wait --decision=01a2bfb2-020
```

### first-use prepare

从用户的第一次请求做到持仓：先获取数据，经用户同意后构建并启用策略，给出所需日期的持仓。

按你的原话和指定日期开始首次使用，并在授权范围内准备数据。给出 `--dir` 时，还会构建策略、运行并启用持仓、完成当日更新，再把审查材料写入该文件夹。每个任务都跟踪到结束，遇到第一处需要停下的地方就返回。回答会写明该日期对应的交易日和首次使用的全部步骤。

- 接受的参数：`--output`、`--sentence`、`--date`、`--list`、`--new-research`、`--dir`、`--package`、`--update`、`--as-of`、`--preparation`、`--max-wait`、`--notify`。

- 其他情形 — 只问某家公司时用 `analyze look`，不需要首次使用。
- 后续步骤 — 若有提问，由用户回答；同意只针对该问题。

**示例**

```sh
alphalattice first-use prepare "--sentence=@sentence.txt" --date=2026-12-30
```

`sentence.txt`:

```text
<their request, in their own words>
```

文件中只写用户就此事说过的原话，文件末尾的换行不计入。

### goal abandon

关闭一项不再继续的工作，并记下原因。

把尚未结束的目标标记为已放弃，并记录原因。

- 必填：`--reason`。
- 可选：`<goal>`。

- 其他情形 — 工作已完成时，用 `goal submit`。

**示例**

```sh
alphalattice goal abandon "--reason=@reason.txt" 01a2bfb2-020
```

`reason.txt`:

```text
<their own reason>
```

### goal attach

在目标的某一阶段附上一个精确的读取结果，作为证据。

- 必填：`--reason`、`--file`。
- 可选：`--revision`、`<goal>`。

### goal continue

返回一份草稿，用于延续与该目标相关的研究。只生成草稿，不做规划，也不运行任何内容。

- 必填：`--revision`、`--task`。
- 可选：`--binding`、`--input`。

### goal export

把一项工作的完整记录导出为文件。

把目标已验证的记录，连同其指明的持仓交付记录，导出为 JSON、YAML 或 HTML。

- 可选：`--revision`、`<goal>`。

**示例**

```sh
alphalattice goal export 01a2bfb2-020
```

### goal list

列出在这里开始过的各项工作，从新到旧。

按最新优先列出目标，可分页查看，也可只列出某一智能体会话的目标。

- 可选：`--session-id`、`--cursor`、`--limit`、`--page-size`、`--page-token`、`--task`。

- 其他情形 — 查看各项工作的结论，用 `record list`。

**示例**

```sh
alphalattice goal list --page-size=10
```

### goal narrative

显示目标已保存的修订版本，按记录原样呈现，不重新验证其证据。

- 可选：`--revision`、`<goal>`、`--seen`、`--wait-seconds`。

### goal note

在进行中的工作记录里写下一项决定、结论或待解的问题。

在目标记录中添加一条决定、结论或尚待验证的假设。

- 必填：`--reason`、`--file`。
- 可选：`--revision`、`<goal>`、`--person-said`。

**示例**

```sh
alphalattice goal note "--reason=@reason.txt" --file=goal-statement.json 01a2bfb2-020
```

`goal-statement.json`:

```json
{
  "statement_id": "same-sessions",
  "kind": "HYPOTHESIS",
  "attribution": "<who made it>",
  "text": "<the statement, as it was made>",
  "disposition": "<OPEN or SUPPORTS or DOES_NOT_SUPPORT or INSUFFICIENT or REJECTED>"
}
```

`reason.txt`:

```text
<why this is noted>
```

### goal open

开始一项工作，写明问题和完成的标准，之后的步骤都归在它名下。

依据声明文件打开目标，并把本智能体会话绑定到该目标。新目标的编号由服务生成；指定 `goal_id` 时，只能打开已有的目标。

- 必填：`--file`。
- 可选：`--reason`、`--from-step`、`<goal>`、`--opening-asks`、`--sentence`。

- 其他情形 — 继续已有的工作，用 `goal take`。
- 后续步骤 — 所列工作都有答案后，由 `goal submit` 结束；否则它会说明还缺什么。

**示例**

```sh
alphalattice goal open "--sentence=@sentence.txt" --file=goal-declaration.json
```

`goal-declaration.json`:

```json
{
  "kind": "RESEARCH",
  "title": "Do last month's losers rebound?",
  "objective": "Say whether the Nasdaq-100's largest losers of a month beat the list in the next.",
  "criteria": [
    {
      "criterion_id": "answered",
      "text": "The gap, its uncertainty and the days it rests on are stated."
    }
  ]
}
```

`sentence.txt`:

```text
<their words>
```

文件中只写用户就此事说过的原话，文件末尾的换行不计入。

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

### goal show

查看一项工作：问题、已完成和未完成的部分，以及结果是否仍然有效。

显示目标的最新修订版本，或指定的修订版本，并在每项引用的所属模块中重新核验。

- 可选：`--revision`、`<goal>`。

**示例**

```sh
alphalattice goal show 01a2bfb2-020
```

### goal submit

以结论和报告完成一项工作，或指出还缺什么。

提交完成文件。服务将目标封存为已完成，或列出仍缺少的内容。

- 必填：`--file`。
- 可选：`--revision`、`<goal>`。

- 其他情形 — 放弃一项工作时，用 `goal abandon`。

**示例**

```sh
alphalattice goal submit --file=goal-submission.json 01a2bfb2-020
```

`goal-submission.json`:

```json
{
  "outcome": "<ACHIEVED or PARTLY_ACHIEVED or NOT_ACHIEVED>",
  "summary": "<what the goal came to>",
  "criteria": [
    {
      "criterion_id": "answered",
      "answer": "<MET or NOT_MET or NOT_ASSESSED>"
    }
  ]
}
```

### goal take

接着做在其他应用或之前对话里开始的工作：说明已完成、失败和剩下的部分；不带编号时列出可以继续的工作。

继续在其他应用或更早的对话中开始的研究。不指定编号时，列出可以继续的研究；指定编号（或其末八位字符）时，把本智能体会话绑定到该研究，并说明已完成、已失败和尚待完成的部分。

- 可选：`--goal`、`<id>`。

- 其他情形 — 开始新的工作，用 `goal open`。

**示例**

```sh
alphalattice goal take 01a2bfb2-020
```

### recovery list

列出所有未完成的任务：各自是否仍在运行、所处阶段、保留的工作、事件，以及允许的恢复方式。

没有专用参数。

### recovery run

从仍然有效的结果处，继续一项中断的工作。

恢复需要恢复的任务；或在产物修复后，重试被阻塞的研究。

- 必填：`<task>`。
- 可选：`--expected`。

- 其他情形 — 先用 `recovery show` 查看能否继续。

**示例**

```sh
alphalattice recovery run 01a2bfb2-020
```

### recovery show

说明一项工作为何中断、哪些结果仍然有效，以及如何继续。

显示使某个任务中止的原因、仍然有效的部分，以及其所属模块允许的恢复方式。

- 必填：`<task>`。

- 后续步骤 — 结果会说明任务能否继续；可以继续时，由 `recovery run` 接着执行。

**示例**

```sh
alphalattice recovery show 01a2bfb2-020
```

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

请求停止一项正在运行的工作。

请求取消一个任务。可按你读取的任务版本（`--expected`）核对后再取消。

- 必填：`<task>`。
- 可选：`--expected`。

- 后续步骤 — `task show` 显示任务是否已停止。

**示例**

```sh
alphalattice task cancel 01a2bfb2-020
```

### task list

列出正在运行、等待和已结束的各项工作及其状态。

列出工作区的任务及其状态，也可只列出某一智能体会话的任务，并分页显示。

- 可选：`--session-id`、`--cursor`、`--limit`。

- 其他情形 — 查看已完成工作的结论，用 `record list`。

**示例**

```sh
alphalattice task list --limit=20
```

### task show

查看一项工作的进度和用时；若已中断，说明原因。

显示一个任务的状态、阶段、耗时和事件。可以等待其状态变化后再返回。

- 必填：`<task>`。
- 可选：`--until-offered`、`--section`、`--wait-seconds`。

- 其他情形 — 等待它结束，用 `activity wait`。

**示例**

```sh
alphalattice task show 01a2bfb2-020
```

### tryout run

用大约五分钟演示 AlphaLattice 的功能，在单独的文件夹中进行。

在单独的工作区中开始或继续五分钟试用。

- 接受的参数：`--output`、`--sentence`。

- 其他情形 — 需要正式的持仓时，用 `first-use prepare`。

**示例**

```sh
alphalattice tryout run "--sentence=@sentence.txt"
```

`sentence.txt`:

```text
<their request, in their own words>
```

文件中只写用户就此事说过的原话，文件末尾的换行不计入。

### workbench link

给出一个新的工作台链接，只能打开一次。

向正在运行的服务取得一个新的一次性链接。

- 接受的参数：`--output`。

- 后续步骤 — 供用户在应用自带的浏览器中打开。

**示例**

```sh
alphalattice workbench link
```

### workbench open

在用户已打开的工作台页面上显示某项结果。

按 ID 或策略名称，在你已打开的工作台页面上显示一条记录。你正在页面上操作时，只在页面上提示，由你决定是否打开。

- 接受的参数：`--output`、`<record>`、`--company`。

- 其他情形 — 没有打开页面时，用 `workbench link`。

**示例**

```sh
alphalattice workbench open 01a2bfb2-020
```

### workbench show

说明用户正在工作台上看什么，用于用户说“这个”的时候。

用文字和 ID 说明你在工作台上打开了什么。你只说“这个”或“这两个”而没有给出名称时，智能体先读取这里。

- 接受的参数：`--output`。

**示例**

```sh
alphalattice workbench show
```

### workspace show

查看整体状况：数据、已完成和进行中的工作，以及接下来可以做什么。

显示工作区的输入、近期研究与任务、数据状态及下一步操作。开始研究前，用它确认工作区及其已有内容。

没有专用参数。

- 适用情形 — 开始研究前，确认当前工作区及其已有内容。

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

列出在这里添加的因子、是否启用，以及最近一次检验的结果。

列出工作区计划中声明的公式因子，附其启用状态和最近一次试验。

- 可选：`--page`。

**示例**

```sh
alphalattice feature list
```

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

用几天的模拟数据试运行模型文件，说明能否运行，或指出问题和改法。

在受限进程中，用几天虚构数据试运行一个模型文件，或检查已安装模型的约定。通过，或指出问题和修改方法。

- 接受的参数：`--output`、`<name>`。

- 后续步骤 — 通过后，由 `strategy judge` 用历史行情检验。

**示例**

```sh
alphalattice model check calm-ranker
```

### model deactivate

把已启用的 Alpha 模型从本工作区的目录中移除。

- 必填：`<model>`。
- 可选：`--person-said`。

### model list

列出这里可以给股票打分的模型，包括自带的和后来添加的。

列出已安装的 Alpha 模型和扩展 Alpha 模型，各附其审查材料。

没有专用参数。

**示例**

```sh
alphalattice model list
```

### model new

生成一个可直接运行的模型文件，再改成所需的模型。

在工作区的模型文件夹中写入一个可以直接运行的模型文件，之后由作者写明每天怎样为每只股票评分。

- 接受的参数：`--output`、`<name>`、`--like`。

- 其他情形 — 要写决定持仓的规则，用 `strategy new`。
- 后续步骤 — `model check` 对它试运行。

**示例**

```sh
alphalattice model new --like=tuned-ranker calm-ranker
```

### model sandbox

在工作区的静止副本上试用一个模型：做一次 Alpha 研究，并在前后核对副本中保存的每个对象，结果留待你决定是否启用。

- 接受的参数：`--output`、`<id>`、`--file`、`--keep`。

**示例**

```sh
alphalattice model sandbox calm-ranker
```

### model scaffold

根据 YAML 声明，生成新 Alpha 模型的适配器、声明和约定测试。

- 接受的参数：`--output`、`--file`、`--save-declaration`。

**示例**

```sh
alphalattice model scaffold --save-declaration=calm-ranker.yaml
```

### model show

查看一个已检验模型调优后的参数。

读取某个已检验模型在选择参数时保留的设置。

- 接受的参数：`--output`、`--trial`。

**示例**

```sh
alphalattice model show --trial=01a2bfb2-020
```

### plugin library

说明一个数据插件要从 PyPI 安装哪些软件包、共多少 MB、会访问哪些地址。经你同意后安装，与产品本身的环境分开。

- 接受的参数：`--output`、`<name>`、`--confirm`、`--person-said`、`--asked`。

**示例**

```sh
alphalattice plugin library fed-rates
```

### plugin list

列出每项已安装能力：所属插件、作用、状态和输入格式。

没有专用参数。

### plugin new

在工作区的插件文件夹中写入插件的清单、入口模块、样本和测试，可以是因子，也可以是数据源。之后作者只需编写它的逻辑。

- 接受的参数：`--output`、`<name>`、`--kind`。

**示例**

```sh
alphalattice plugin new --kind=data fed-rates
```

### plugin record

向数据插件的真实地址请求一次样本中列出的内容，并把回答保存在插件旁。执行前会先列出地址，并需要工作区允许联网。

- 接受的参数：`--output`、`<name>`。

**示例**

```sh
alphalattice plugin record fed-rates
```

### plugin run

以输入格式允许的参数运行一项已安装能力，并返回其回执。

- 必填：`<capability>`。
- 可选：`--params`。

### plugin verify

在受限的子进程中，用样本运行一个工作区插件，全程不联网。全部检查通过，或指出第一处问题和修改方法。

- 接受的参数：`--output`、`<name>`。

**示例**

```sh
alphalattice plugin verify fed-rates
```

### study compare

把两项已完成的组合检验放在相同数据上并列对比，不作取舍。

在相同输入和相同支持下，比较两个已完成的组合持仓。它不指定胜者。

- 必填：`--left`、`--right`。
- 可选：`--session`。

- 其他情形 — 比较两只股票或两个策略，用 `analyze compare`。

**示例**

```sh
alphalattice study compare --left=01a2bfb2-020 --right=01a2bfdd-5cb
```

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

列出在这里做过的研究，以及各自检验的内容。

列出每个研究任务，附其类别、输入和已声明的选择。

没有专用参数。

**示例**

```sh
alphalattice study list
```

### study plan

依据声明文件规划一项研究，并把该计划保留一小时。不运行任何内容。

- 可选：`--receipt`、`--factor-study`、`--binding`、`--origin`、`--sentence`、`--recovery-task-hash`、`--recovery-task-id`、`--input`。
- 必填：`--file`。

### study promote

把已探索的研究声明，在其全部股票池上作为任务运行，或复用已有结果。

- 必填：`<task>`。

### study run

执行一项计划好的研究，并用未参与拟合的日期检验：因子能否预测之后的收益、模型的效果如何，或据此构建的组合表现如何。

把保留的计划作为任务运行，也可以同时检验一项给定的假设。

- 必填：`--plan`。
- 可选：`--hypothesis`、`--sentence`、`--recovery-task-hash`、`--recovery-task-id`。

- 其他情形 — 检验决定持仓的规则，用 `strategy judge`。
- 后续步骤 — `activity wait` 在它完成、停止或需要答复时返回，并说明是哪一种；完成后，`study show` 显示结果。

**示例**

```sh
alphalattice study run --plan=blake3:4109b7592132
```

### study show

查看一项已完成研究的结论，或一项计划中的研究要检验什么。

依据计划哈希显示保留的计划：可用、已过期、无效或缺失，以及后续步骤。另外，显示依据其封存证据验证过的已保存研究，并把它的状态排在最前。

- 必填：`--plan`。

- 必填：`<task>`。
- 可选：`--session`。

**示例**

```sh
alphalattice study show 01a2bfb2-020
```

### study summary

显示已完成 Alpha 研究所记录的模型、训练事实和指标，不重新验证证据。

- 必填：`<task>`。

### study verify

检查已保存的研究是否仍与已安装的代码和证据相符。不重新计算，也不创建任务。

- 必填：`<task>`。

**示例**

```sh
alphalattice study verify 01a2bfb2-020
```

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

查看一只股票、基金、策略或自己账户的收益，或比较几只在相同日期的表现，并判断差异是否显著。账户对账单直接写文件名，例如 `statement.csv SPY`，其中的入金和出金会自动剔除，得到时间加权收益率。

比较一到五个标的在同一段时间内谁表现更好，并判断这种差别是否真实。返回各标的的收益数据，以及两者能否区分的结论，例如「分不出差别」。标的可以是公司代码或名称、SPY、持仓（运行中的策略）、strategy:<名称>或 sector:<名称>。

- 必填：`<names>`。
- 可选：`--since`、`--until`。

- 适用情形 — 在同一时间区间比较多个标的的收益与风险。
- 其他情形 — 想进一步了解单个名称的波动，或一笔投入现在的价值，用 `analyze look`。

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

给出未来一天、一周或一个月内价格可能的波动范围，以及这类范围过去的命中率。

估计一到五个标的在下一个交易日、一周（5 个交易日）或一个月（21 个交易日）内可能的价格区间（最高价与最低价），并给出把握有多大。下结论前，先看返回结果中的样本覆盖情况。

- 必填：`<names>`。
- 可选：`--ahead`。

- 适用情形 — 基于工作区证据，评估指定标的的未来收益。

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

判断两只证券的价格拉开之后是否倾向于重新接近，以及过去用了多久。

判断两个名称（股票、基金或指数）的价格之比是否会回到其拟合的中心。返回该比值的拟合系数、当前偏离、超出两倍标准差的天数，以及协整与平稳性检验的结果和结论。两个名称须按拟合的顺序给出。

- 必填：`<pair>`。

- 其他情形 — 想知道哪一只表现更好，用 `analyze compare`。

**示例**

```sh
alphalattice analyze gap KO PEP
```

### analyze look

查看一只股票、基金或在用策略的历史表现：收益、波动和最大回撤。

查看一到五个标的表现如何、走势怎样，返回其收益与近期价格波动。`--amount` 可算出某个收盘日投入的美元，现在值多少；`--since` 指定计算的起始交易日。

- 必填：`<names>`。
- 可选：`--amount`、`--since`、`--until`。

- 适用情形 — 查看个股的近期收益和价格。若有相应的跟踪基金，输入指数名称会返回该基金的收益，并指明是哪只基金。分红和费用会使基金收益与指数不同。若询问指数本身的点位，可在名称前加 index:。
- 其他情形 — 要判断几个中哪个更好，用 `analyze compare`。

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

说明一只股票跟随大盘还是所属行业波动、程度如何，以及近期有无变化。

查看一到五个标的的日收益是否同步变动，以及这种联动关系是否已经改变。返回各标的之间的相关系数。

- 必填：`<names>`。
- 可选：`--since`、`--until`。

- 适用情形 — 查看标的日收益的联动关系。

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

一次计算许多股票：生成一列数据，按它分组，说明之后的收益如何，以及能否用随机波动解释。

分步回答关于一只股票、若干只股票或整个名单的问题：描述某一列、生成新列，并说明某个信号之后发生了什么，以及仅凭偶然是否也会出现同样的结果。查询语句按代码点名的公司，如果本地没有行情，会先取来。

- 必填：`<rows-from>`。
- 可选：`--keep-always`、`--save-as`、`--steps`。

- 适用情形 — 对带日期的记录依次执行分析步骤。
- 其他情形 — 只查询数据用 `data ask`；检验一条持仓规则用 `strategy judge`；在大名单上做行业内比较的因子研究用 `study plan`。
- 后续步骤 — `--save-as` 按名称保存结果表，`strategy new --from-table` 可读取它。

**示例**

```sh
alphalattice analyze table "SELECT symbol, day, sector, close, volume FROM price" --steps "@steps.json"
```

`steps.json`:

```json
[
  {
    "do": "sort",
    "by": "ts_sum(close*volume, 21) / ts_sum(close*volume, 252)",
    "outcome": "after_21"
  }
]
```

**回答节选**

```json
{
  "found.0.outcome": "after_21",
  "found.0.spread.value": -0.00249869,
  "table.names": 3
}
```

### script run

运行一个把这些命令当作函数调用的 Python 文件，并把输出记为工作中的一步。

把你自己的一个 Python 文件作为这项工作的一个步骤运行，文件可以把这些命令当作函数调用（`from alphalattice import script`）。每次调用都像直接输入命令一样计数，文件打印的内容也会保存。

- 接受的参数：`--output`、`<file>`、`<args>`。

**示例**

```sh
alphalattice script run output/try-widths.py
```

## 组合 {#portfolio}

### book draft

依据已完成 Alpha 研究中的某个候选，起草一份组合持仓声明。

- 必填：`--candidate`、`--task`。

### book export

把某一天的持仓、对比、风险和复核结果合成一份报告文件。

导出一份交付报告，把所选持仓与其比较结果、风险链接和审查绑定在一起。

- 可选：`--commentary`、`--question`、`--left`、`--review`、`--right`、`--risk-report`。
- 从以下几组参数中选一组：(`--task` 和 `--receipt` 和 `--session`) 或 (`--update` 和 `--update-publication` 和 `--basis`)。

**示例**

```sh
alphalattice book export --update=01a2bfb2-020 --update-publication=blake3:4109b7592132 --basis=OBSERVED_RESEARCH_ENTRY
```

### portfolio risk

说明某一天的持仓可能损失多少、风险来自哪里，以及重现历史下跌时的损失。

显示一个带日期的持仓可能亏损多少：承担其风险的是什么，过去的下跌会造成多少损失，以及模型当时是否判断正确。

- 必填：`<task>`。
- 可选：`--beside`、`--update-publication`。

- 适用情形 — 使用组合更新的任务 ID 查看对应日期的组合风险。
- 其他情形 — 只看持仓时，用 `portfolio show`。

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

查看某一天的持仓及其报告，或这些持仓之后的表现。

读取某个确定持仓已保存的报告，或其最新的 Forward 综合结果。

- 必填：`<task>`。
- 可选：`--performance`、`--portfolio-scope`、`--session`。

- 其他情形 — 想知道可能的损失，用 `portfolio risk`。

**示例**

```sh
alphalattice portfolio show 01a2bfb2-020
```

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

直接说明自己回测所得的每日收益，或多个版本中最好的一个，与仅凭随机波动所能达到的水平相比如何；也可用几天的模拟数据试运行策略文件，指出怎样修改。

在受限的独立进程中，用几天虚构的日期运行一个策略文件。通过则结束；否则由第一个故障指出问题所在，以及需要修改的内容。

- 可选：`--file`、`<name>`、`--beside`、`--pool`、`--cash`、`--as`、`--tries`、`--kept`。

- 适用情形 — 检查策略文件能否加载，并在受限环境的小样本上运行；也可给出自己回测所得 CSV 的完整路径，其中须有日期，以及每日收益率或账户净值，返回结果分别给出其相对 SPY 的超额收益和高出现金的收益，附误差，并说明最多相当于多少个版本中最好的一个仅凭随机波动所能达到的水平；这一比较只适用于检验之前就已全部确定的版本，不是检验结论。账户有过资金存入或取出时，不按净值判断，请改为提供每日收益率。CSV 每列为一个版本时，检验选定的或其中最好的一个，并给出同样多的版本仅凭随机波动能达到的水平。策略文件检查通过后，tried_before 列出工作区内同一名单的历史试验，包括目标下的试验和独立试验。失败和表现更差的试验排在前面，各组按登记时间从新到旧排列。每条包含标签、改动、结果和原先给出的概率。omitted 统计因五条或 1,200 字符上限而省略的试验。
- 其他情形 — 规则已写成策略文件时用 `strategy judge`：连同成本和当时已知的信息完整检验。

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

把策略在每个历史交易日能看到的数据写成文件，供自行研究；最近一年不提供。

把策略文件在某段时间内每天接收到的内容，写入一个 Parquet 文件夹，供你自行研究。截止日期为最后一个交易日的前一年。

- 必填：`--first-day`、`--last-day`。

**示例**

```sh
alphalattice strategy days --first-day=2020-01-02 --last-day=2025-06-30
```

### strategy deactivate

停用一个在用的策略，其历史仍可查看。

停止唯一在运行的策略，或指定的策略。其历史仍可读取。是否停用，由你决定。

- 可选：`--reason`、`--person-said`、`<package>`。

**示例**

```sh
alphalattice strategy deactivate "--person-said=@said.txt" "--asked=@asked.txt" strongest-twenty-f7f044115561
```

`said.txt`:

```text
<their words>
```

`asked.txt`:

```text
<the one-line question as you asked it>
```

文件中只写用户就此事说过的原话，文件末尾的换行不计入。

### strategy deploy

在用户同意后，让一个检验过的策略开始每日运行：可以取代现在运行的策略，也可以与它一起运行。

就投入运行某项策略，向你提出一个问题：什么启动、取代哪个策略或（对检验过的文件）是否与现有策略并行、从哪个交易日开始，以及每日计划做什么。你同意后即启动。

- 必填：`<strategy-name>`。
- 可选：`--dir`、`--person-said`、`--beside`、`--off-schedule`、`--in-place-of`。

- 其他情形 — 尚未检验的策略，先用 `strategy judge`。
- 后续步骤 — 它给出的问题由用户回答。

**示例**

```sh
alphalattice strategy deploy quarterly-rising-days
```

### strategy install

把已准备好的策略作为非默认研究安装到本工作区。运行中的服务会立即提供其软件包。

- 必填：`--task`。

### strategy judge

用历史行情检验策略或模型，给出成绩单。

对已检查的策略或模型文件做检验，或把某策略的至多 30 个版本作为一组检验。不带参数地重复执行时，读取最新的检验结果；中断后会接着继续；有一个月的新数据时也会继续。

- 必填：`<strategy-file>`。
- 可选：`--another-comparison`、`--changed-from`、`--sentence`、`--search-overrun-reason`、`--change`、`--claim`、`--considered`、`--vary`、`--tried-in-scripts`。
- `--idea`, `--label`, `--chance`. 新评估须提供全部三项。三项均省略时可读取或继续同一文件内容的最近一次评估。

- 适用情形 — 提交已检查的策略进行评估，或读取现有评估。首次返回策略评估时，tried_before 的名单范围、排序和省略数量与 strategy check 相同。若无法找到改动来源，返回结果可列出最多三个相近的试验，并给出已填好第一个试验编号的重试命令。请用早先的试验编号，或者用策略文件名指向该文件当前的内容。
- 其他情形 — 策略文件无法表达的规则（卖空、日内等），用 `strategy check "<file>.csv"` 检验每日收益。

**示例**

```sh
alphalattice strategy judge example --idea "Hold the sample list" --label "Example strategy" --chance 0.5
```

**回答节选**

```json
{
  "next_requests.status.operation": "STATUS",
  "status": "ADMITTED"
}
```

### strategy limits

查看对所有策略设定的上限：个股、行业、单日交易量和最大回撤。

显示所有策略持仓上你设定的上限，附各项上限的最近一次变更，以及因下跌而暂停买入的策略。

没有专用参数。

- 后续步骤 — `strategy set-limit` 用于修改；放宽须经用户同意。

**示例**

```sh
alphalattice strategy limits
```

### strategy new

生成可直接运行的策略文件，适用于单只股票或整个名单，再改成所需的规则。

写入一个可直接运行的策略文件，放入工作区的 strategies 文件夹。之后由作者编写每天持有的内容。

- 可选：`<name>`、`--like`、`--from-table`、`--weight`、`--score`、`--names`、`--keep`、`--days`、`--largest`、`--cash`。

- 适用情形 — 新建可编辑的策略文件，可从现有模板开始，也可按已保存表格的一列打分生成。
- 其他情形 — 策略文件无法表达的规则（卖空、日内等）请自行编写代码，再用 `strategy check "<file>.csv"` 检验每日收益。
- 后续步骤 — 改好规则后由 `strategy check` 试运行。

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

用当时已知的行情重新计算一次策略检验，说明结果是否一致。

依据判断时已知的价格，重新推算一份已保存的结论，并说明结果是否相同。不录入任何试验，也不改变任何结果。

- 必填：`<trial>`。

**示例**

```sh
alphalattice strategy reproduce 01a2bfb2-020
```

### strategy run

依据已规划策略的 Alpha 研究和风险研究，把它的组合输入准备为一个任务。

- 必填：`--plan`。
- 可选：`--recovery-task-hash`、`--recovery-task-id`。

### strategy set-limit

设定个股或行业的权重上限、单日交易上限，或允许的最大回撤；首次设定或放宽上限须经用户同意。

提议为所有策略持仓设定上限，或设定某策略在下跌后是否重新买入。它向你提出一个问题，并在你同意后执行。收紧上限无需提问。

- 可选：`--deepest-fall`、`--largest-name`、`--largest-sector`、`--open-again`、`--remove`、`--person-said`、`--traded-a-day`。

- 其他情形 — 查看现有上限，用 `strategy limits`。

**示例**

```sh
alphalattice strategy set-limit --largest-name=0.05
```

### strategy show

显示策略准备任务，它已准备的内容，以及仍缺少的部分。

- 从以下几组参数中选一组：(`--task`) 或 (`--package`)。

### strategy watch

比较运行中策略与其历史表现，并显示按已结算结果计算的异常指标首次超出界限的日期。

将已结算的结果与各策略的历史表现对照，分别显示异常指标首次超出界限的日期和估计的走弱起始日期。指定策略时，还会显示每日结果。

- 可选：`<package>`。

- 适用情形 — 查看工作区所跟踪策略的当前状态。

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

**示例**

```sh
alphalattice strategy-book review --package=strongest-twenty-f7f044115561 --dir=output/review
```

### strategy-book run

依据控件运行已安装策略的持仓，或复用完全相同的已保存结果。

- 必填：`--file`。
- 可选：`--recovery-task-hash`、`--recovery-task-id`。

## 证据与首席风险官（CRO）审查 {#evidence-and-cro}

### analyst-reads set

转达你对某次审查的 Analyst 文件包由谁阅读的回答。该回答适用于之后的审查，但以其所回答问题的范围为限。

- 必填：`--bundles`、`--mode`。
- 可选：`--person-said`。

**示例**

```sh
alphalattice analyst-reads set "--mode=<SUBAGENTS or IN_SESSION, as they said>" --bundles=8 "--person-said=@said.txt" --question-code=review.analyst_reads --question-id=01a2bfb2-020
```

`said.txt`:

```text
<their words>
```

文件中只写用户就此事说过的原话，文件末尾的换行不计入。

### analyst-reads show

显示审查的 Analyst 文件包由主审如何阅读、你现行的回答，以及该回答涵盖的文件包数量。

- 可选：`--bundles`、`--analyst-reads-bytes`、`--dir`。

### bundle prepare

为一位专家（例如分析师或首席风险官）写好要读的材料文件夹，并说明答案写在哪里。未指定文件夹时，按任务和角色在当前工作区内选择。

在某位专家自己的目录中编写或续写其完整的文件包，并指定其答案文件。

- 必填：`--role`。
- 可选：`--dir`、`--unit`、`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--task`、`--tryout-ranking`、`--update-publication`、`--update`。

- 后续步骤 — 文件夹供该专家使用，其答复由 `bundle submit` 提交。

**示例**

```sh
alphalattice bundle prepare --role=CRO --update=01a2bfb2-020
```

### bundle submit

提交一位专家的答案：通过即被接受，否则逐条指出需要改正的地方。

提交某个智能体对其文件包的答案。服务接受它，或逐条指出问题。

- 必填：`--file`、`--dir`。
- 可选：`--key`。

- 其他情形 — 一次提交整个文件夹的答案，用 `review continue`。

**示例**

```sh
alphalattice bundle submit --dir=output/review/cro --file=agent-answer.json
```

`agent-answer.json`:

```json
{
  "findings": [
    "<each finding the material holds>"
  ],
  "notes": "<what the material did or did not hold>"
}
```

### committee ask-daily

提出你的 Daily 投委会问题，但不改变工作区设置。

没有专用参数。

### committee daily

设定你转达的投委会选择，适用于之后的 Daily 日期。选择关闭时提供 PM 的观点；选择投委会时，按需召开一轮投委会。已开始的投委会轮次会继续，直至出具报告；首次使用时则召开自己的投委会。

- 必填：`--enabled`。
- 可选：`--person-said`。

**示例**

```sh
alphalattice committee daily --enabled=true "--person-said=@said.txt" --question-code=committee.daily --question-id=01a2bfb2-020
```

`said.txt`:

```text
<their words>
```

文件中只写用户就此事说过的原话，文件末尾的换行不计入。

### committee open

就某一天的持仓召开投委会讨论，已在进行的则显示其进展。

就某个日期已公布的持仓开启投资委员会，或读取已开启的那一次。为各成员提供其文件包；`bundle prepare` 把文件包写入一个新建、空白或匹配的目录。

- 必填：`--update`。

- 后续步骤 — 每位委员从自己的材料开始，材料由 `bundle prepare` 写成。

**示例**

```sh
alphalattice committee open --update=01a2bfb2-020
```

### committee show

查看投委会讨论的进展：谁已发言、哪些有分歧、作出了哪些决定。

显示投委会一轮的状态：其阶段、成员、分歧要点，以及某位成员尚未看到的消息。

- 必填：`--update`。
- 可选：`--key`、`--role`、`--seen`、`--wait-seconds`。

- 其他情形 — 等待有内容需要某位委员处理时，用 `committee wait`。

**示例**

```sh
alphalattice committee show --update=01a2bfb2-020
```

### committee submit

在投委会讨论中提交一位委员的发言：立场、质疑、答复、裁定或最终结论。

把一位成员的消息提交到投委会的一轮会议，并依其规则检查。

- 必填：`--key`、`--file`、`--role`、`--update`。

**示例**

```sh
alphalattice committee submit --update=01a2bfb2-020 --role=RISK --key=0123456789abcdef0123456789abcdef --file=committee-message.json
```

`committee-message.json`:

```json
{
  "kind": "<PASS or STANCE or another kind the turn takes>",
  "text": "<what this seat has to say>"
}
```

### committee wait

以一位委员的身份等待，直到讨论中有内容需要该委员处理。

以一位投委会成员的身份等待会议发给它的内容：公开的立场、质询、对其消息的回复或裁定，或会议结束。

- 接受的参数：`--output`、`--update`、`--role`、`--key`、`--seen`、`--max-wait`、`--notify`、`--section`。

**示例**

```sh
alphalattice committee wait --update=01a2bfb2-020 --role=RISK --key=0123456789abcdef0123456789abcdef --seen=4
```

### evidence continue

再允许一次有边界的来源阅读会话，依据已准备的证据材料包，作为一个任务。

- 必填：`--continues`、`--spans`、`--session-limit`、`--task`、`--window-limit`。
- 可选：`--unit`、`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--update-publication`、`--update`。

### evidence documents

列出本机已保存的 SEC 公告，从新到旧。

列出工作区保留的 SEC 文件，最新的在前，分页显示。不获取任何文件。

- 可选：`--page`。

- 其他情形 — 要在 SEC 检索新的公告，用 `evidence search`。

**示例**

```sh
alphalattice evidence documents --page=1
```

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

打开检索到的公告，或以公告中的一句原文把公司列入名单。

打开搜索到的文件，或依据公告中逐字出现的一句话，把某家公司列入其清单。

- 必填：`--file`、`--search`。

**示例**

```sh
alphalattice evidence quote --search=01a2bfb2-020 --file=filing-quotes.json
```

`filing-quotes.json`:

```json
{
  "0000320193-26-000026": null
}
```

### evidence run

为某个持仓，或五分钟试验的排序持仓，把证据准备为一个任务：获取、阅读并封存来源。不生成任何发现。

- 可选：`--as-of`、`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--preparation`、`--recovery-task-hash`、`--recovery-task-id`、`--result`、`--tryout-ranking`、`--update-publication`、`--update`。

### evidence search

引用一家公司 SEC 公告的原文，例如预订额、会员数或员工人数；也可查找名单中哪些公司用到某个说法。

向 SEC 自身的全文检索提出查询，看某些公司的哪些文件含有某个短语，并读取各文件的受理时间。不打开任何文件的正文。

- 可选：`--year`。
- 从以下几组参数中选一组：(`<companies>` 和 `--phrase`) 或 (`--file`)。

- 后续步骤 — 查询名单时，找到的公告由 `evidence quote` 打开。

**示例**

```sh
alphalattice evidence search "--phrase=gross booking value" ABNB
```

### evidence select

记录某个持仓的审查所依据的已发布分析。拒绝不符合资格的分析。

- 必填：`--analysis`。
- 可选：`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--update-publication`、`--update`。

### evidence show

查看分析师和首席风险官从持仓公司公告中得出的结论，以及复核进行到哪一步。

显示某个持仓的证据与 CRO 状态，从准备到已发布的审查。

- 可选：`--citation-entity`、`--citation-page`、`--citation-unit`、`--detail`、`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--review`、`--update-publication`、`--update`、`--view-entity-id`、`--days`、`--view-topic`。

**示例**

```sh
alphalattice evidence show --update=01a2bfb2-020
```

### evidence submit

提交 Analyst 对已准备证据材料包的答案。被接受的发现将作为任务发布。

- 必填：`--file`、`--context`、`--task`。
- 可选：`--unit`、`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--tryout-ranking`、`--update-publication`、`--update`。

### evidence-consent set

设定官方 SEC 获取的同意范围：每个发行人的文件数、文件总数和字节数。

- 必填：`--per-issuer`。
- 可选：`--bytes`、`--documents`、`--person-said`。

**示例**

```sh
alphalattice evidence-consent set --per-issuer=3 "--person-said=@said.txt" --question-code=network.daily_updates --question-id=01a2bfb2-020
```

`said.txt`:

```text
<their words>
```

文件中只写用户就此事说过的原话，文件末尾的换行不计入。

### evidence-consent show

显示官方 SEC 获取的同意情况，以及它允许的预算。

没有专用参数。

### review continue

提交文件夹中分析师和首席风险官的答案，并继续复核，直到询问用户是否启用策略。

提交文件夹中每位成员的答复，并跟踪各项公布。分析师完成后，写出首席风险官（CRO）的文件包；CRO 完成后，读取审查结果和策略的启用提议。遇到第一处需要停下的地方就返回。

- 接受的参数：`--output`、`--dir`、`--cro-dir`、`--package`、`--max-wait`、`--notify`、`--section`。

- 其他情形 — 只提交一份答案时，用 `bundle submit`。

**示例**

```sh
alphalattice review continue --dir=output/review
```

### review dossier

交付某个持仓的 CRO 审查材料和答案契约。审查材料较大时分部分交付。

- 可选：`--budget`、`--part`、`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--dossier`、`--read-at`、`--update-publication`、`--update`。

### review finding

交付一项 CRO 发现，附其已验证的引证证据。

- 必填：`<finding>`。
- 可选：`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--dossier`、`--review`、`--read-at`、`--update-publication`、`--update`。

### review submit

提交某位 CRO 对其审查材料的答案。被接受的风险将作为任务发布。

- 必填：`--file`、`--dossier`、`--policy`、`--schema-hash`。
- 可选：`--receipt`、`--study`、`--handoff`、`--session`、`--basis`、`--result`、`--read-at`、`--update-publication`、`--update`。

## 数据与更新 {#data-and-updates}

### automation set

开启或关闭在用策略的每日更新。

用 --enabled 配合 --packages 设定更新排程；或用 --capital-usd 配合 --package，为某个持仓声明供投委会使用的资金。

- 可选：`--person-said`。
- 从以下几组参数中选一组：(`--enabled` 和 `--packages`) 或 (`--package` 和 `--capital-usd`)。

- 后续步骤 — `automation show` 显示当前设置。

**示例**

```sh
alphalattice automation set --enabled=false "--packages=@packages.json" "--person-said=@said.txt" "--asked=@asked.txt"
```

`packages.json`:

```json
[
  "strongest-twenty-f7f044115561"
]
```

`said.txt`:

```text
<their words>
```

`asked.txt`:

```text
<the one-line question as you asked it>
```

文件中只写用户就此事说过的原话，文件末尾的换行不计入。

### automation show

说明是否开启每日更新、包括哪些策略，以及下次更新的时间。

显示每日研究更新是否开启、其软件包和下一次到期时间。

没有专用参数。

**示例**

```sh
alphalattice automation show
```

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

记住用户对今后研究的要求，保留原话。

保存你对研究今后应如何开展的原话。此后每项研究开始时都会收到这些内容。它不授予任何权限，也不启动任何内容。

- 必填：`--said`。

- 其他情形 — 查看已有的要求，用 `direction list`。

**示例**

```sh
alphalattice direction keep "--said=@said.txt"
```

`said.txt`:

```text
<their words>
```

文件中只写用户就此事说过的原话，文件末尾的换行不计入。

### direction list

列出用户对今后研究提出的要求，以及已撤回的要求。

列出你关于研究应如何开展的原话：现行的方向（最新的在前），以及你已收回的方向。

没有专用参数。

**示例**

```sh
alphalattice direction list
```

### direction take-back

撤回用户此前对今后研究提出的一项要求。

依你的原话收回你的某项研究方向。之后的研究不再接收该方向，但它仍保留在记录中。

- 必填：`--direction`、`--said`。

**示例**

```sh
alphalattice direction take-back --direction=01a2bfb2-020 "--said=@said.txt"
```

`said.txt`:

```text
<their words>
```

文件中只写用户就此事说过的原话，文件末尾的换行不计入。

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

找出此前的研究中与当前问题有关的经验。

在某个工作区内，召回与查询最相似的经验，并以指定时间为准；没有相似的经验时会明确说明。每条附相似程度、文本、所属试验类别，以及任何已不再成立的引用事实。在检索模型安装之前，仅使用全文检索部分，并注明缺失的向量部分及其安装方式。

- 必填：`--query`。
- 可选：`--known-at`、`--limit`、`--from-workspace`。

- 其他情形 — 要完整阅读某项研究，用 `experience research`。

**示例**

```sh
alphalattice experience recall "--query=does last month's loss turn around the month after"
```

### experience record

记下一项已结束的工作得到的经验，供今后查找。

记录一份复盘对已结束试验、任务或目标的说明，附其结论。服务把说明转为经验，其中每条教训各自独立成立。

- 必填：`--file`、`--reviews`、`--verdict`。

**示例**

```sh
alphalattice experience record --reviews=goal:01a2bfb2-020 "--verdict=<success or failure or inconclusive>" --file=review-note.json
```

`review-note.json`:

```json
{
  "hypothesis": "<what was asked of the data>",
  "method": "<what was really done>",
  "conclusion": "<what the work showed>",
  "lessons": [
    "<what the next work should know>"
  ]
}
```

### experience research

完整讲述一项研究：问题是什么，试过哪些做法，各得到什么结果和经验。

在指定时间读取某个目标的完整研究：其问题、所获教训，以及为该目标依次尝试过的每个策略文件或研究，附其结果和须达到的标准。不指定目标时，读取未归属任何目标的尝试。

- 可选：`--known-at`、`--goal`。

**示例**

```sh
alphalattice experience research --goal=01a2bfb2-020
```

### experience sql

用一条 SQL 查询过去的研究和检验记录。

与 `data ask` 一样，对历史的视图和市场的视图执行一条只读 SELECT 查询。

- 必填：`--statement`。

- 其他情形 — 用普通文字提问，用 `experience recall`。

**示例**

```sh
alphalattice experience sql "--statement=SELECT method, count(*) AS trials FROM experience GROUP BY method ORDER BY trials DESC"
```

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

从给出的选项中选定一项，处理一个数据问题。

记录一项数据问题的选项。对于持仓中的公司，须经你同意或授权。

- 必填：`<case>`、`--evidence-hash`、`--option-hash`、`--option`。
- 可选：`--grant`、`--person-said`。

- 后续步骤 — 它会说明是否还有其他待定事项；全部处理后，等待的工作才会继续。

**示例**

```sh
alphalattice issue confirm --evidence-hash=blake3:0f93d1c8ab42 "--option=<option_it_offers>" --option-hash=blake3:4109b7592132 blake3:6be1a2045c7f
```

### issue delegate

授权自动化为因数据审查而受阻的准备工作确认某一项选项。

- 必填：`<case>`、`--evidence-hash`、`--option-hash`、`--option`、`--task`。
- 可选：`--person-said`。

### issue list

列出数据中发现的问题、相关依据和可选的处理办法。

按页或按确切案件列出数据问题，附证据、选项、决定和授权。

- 可选：`--case`、`--cursor`、`--limit`。

- 后续步骤 — `issue confirm` 按给出的选项处理其中一项。

**示例**

```sh
alphalattice issue list --limit=10
```

### issue preview

预览某个数据问题的一项选项的后果。不应用任何内容。

- 必填：`<case>`、`--evidence-hash`、`--option-hash`、`--option`。

### issue reopen

恢复一家因价格可疑而被用户排除的公司。

收回你作出的决定，即不再因其价格而搁置某家公司。

- 必填：`<data-issue-symbol>`。
- 可选：`--data-issue-quarantine-hash`、`--person-said`。

**示例**

```sh
alphalattice issue reopen "--person-said=@said.txt" "--asked=@asked.txt" RKLB
```

`said.txt`:

```text
<their words>
```

`asked.txt`:

```text
<the one-line question as you asked it>
```

文件中只写用户就此事说过的原话，文件末尾的换行不计入。

### issue revoke

按哈希撤销某项数据问题的授权。

- 必填：`--grant`。
- 可选：`--person-said`。

**示例**

```sh
alphalattice issue revoke --grant=blake3:9c02e7d1b6a4 "--person-said=@said.txt" "--asked=@asked.txt"
```

`said.txt`:

```text
<their words>
```

`asked.txt`:

```text
<the one-line question as you asked it>
```

文件中只写用户就此事说过的原话，文件末尾的换行不计入。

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

- 可选：`--package`、`--task`、`--update-publication`。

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

记下用户对一项已完成工作的结论：采纳、重做或弃用。

记录你对已完成研究、因子试验或回测的结论：采纳、重做或弃用。它不更改任何结果，不启动任何内容，并会告知其智能体。

- 必填：`<id>`、`--word`。
- 可选：`--person-said`、`--replaces`、`--said`。

**示例**

```sh
alphalattice record judge "--word=<adopted or redo or dropped, as they said>" "--person-said=@said.txt" "--asked=@asked.txt" 01a2bfb2-020
```

`said.txt`:

```text
<their words>
```

`asked.txt`:

```text
<the one-line question as you asked it>
```

文件中只写用户就此事说过的原话，文件末尾的换行不计入。

### record list

列出在这里做过的全部工作：问了什么、结论是什么、得到什么经验，从新到旧。

列出工作区中做过的全部事项，最近更新的在前，并分页显示。每条附其编号和标题、所提出的问题、所得结果、所获教训、现状，以及尝试过的文件数。

- 可选：`--cursor`、`--limit`、`--kind`、`--state`、`--words`。

- 适用情形 — 在打开具体记录前，先检索已保存的研究条目。
- 其他情形 — 查看正在运行的工作，用 `task list`。
- 后续步骤 — `record list --state stopped` 列出已停止或长期未更新的研究，`record show <id>` 显示每项研究的原因和尝试记录。汇总统计排队任务、待定事项、没有结论的尝试和未记录原因的条目，并给出前三项的查看命令。任务或事项列表不完整时，相应的计数为 null。

**示例**

```sh
alphalattice record list --state stopped
```

**回答节选**

```json
{
  "status": "RECORD",
  "stopped_summary.pending_decisions": 1,
  "stopped_summary.queued_tasks": 0,
  "stopped_summary.read_with.pending_decisions": "decision list",
  "stopped_summary.read_with.queued_tasks": "task list",
  "stopped_summary.reasons_unrecorded": 0,
  "stopped_summary.tries_without_verdict": 0,
  "total": 0
}
```

### record show

完整查看一项已完成或已中断的工作：结论、依据、未做的部分和下一步。

按编号（或编号的末八位字符）显示一条记录的全部内容：其依据、未完成的部分、所获教训、后续步骤，以及它停在何处、凭什么请求继续。加上 `--export` 时，同时把它的报告生成为一页。

- 必填：`<id>`。
- 可选：`--export`。

- 适用情形 — 按 ID 查看一条已保存的记录。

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

把在用的策略更新到最近一个交易日：新数据、新持仓，以及有哪些变化。

把已规划的研究更新作为一个任务运行，或复用完全相同且已完成的结果。

- 必填：`--plan`。
- 可选：`--recovery-task-hash`、`--recovery-task-id`。

- 其他情形 — 查看上次更新的结果，用 `research-update show`。
- 后续步骤 — `activity wait` 在它完成、停止或需要答复时返回，并说明是哪一种；完成后，`research-update show` 显示结果。

**示例**

```sh
alphalattice research-update run --plan=blake3:4109b7592132
```

### research-update show

查看策略最近一次更新的情况和得到的持仓。

显示一个研究更新任务，或某策略最新的更新，以及它发布的持仓。

- 可选：`--package`、`--task`、`--update-publication`。

**示例**

```sh
alphalattice research-update show --task=01a2bfb2-020
```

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

只凭备份根目录，把工作区的某一代备份恢复到一个新文件夹。

- 接受的参数：`--output`、`--dir`、`--generation`、`--workspace-id`、`--root`。

**示例**

```sh
alphalattice backup restore --dir=restored
```

### backup run

把工作区无法重建的内容备份到工作区之外，并保留最新的若干代。

- 可选：`--keep`。

### cpu-budget set

设定 CPU 预算（auto 或核心数），或设定可同时等待的任务数。

- 可选：`--cores`、`--running`、`--queue`。

**示例**

```sh
alphalattice cpu-budget set --cores=8
```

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

开启或关闭这个工作区的联网权限。

开启本工作区的网络访问，或凭本人的原话将其关闭：`network set --enabled false --person-said "@said.txt"`。

- 必填：`--enabled`。
- 可选：`--person-said`。

- 其他情形 — 查看当前状态，用 `network show`。
- 后续步骤 — 关闭联网，只需用户的原话。开启联网而没有用户的同意时，回答会给出要问的问题和它的编号；再次调用时带上用户的原话、问题代码和编号。

**示例**

```sh
alphalattice network set --enabled=false "--person-said=@said.txt"
```

`said.txt`:

```text
<their words>
```

文件中只写用户就此事说过的原话，文件末尾的换行不计入。

### network show

说明这个工作区能否联网，以及由谁决定。

显示本工作区能否访问网络，以及决定该设置的依据。

没有专用参数。

**示例**

```sh
alphalattice network show
```

### source forget

列出你的一个数据源带来的内容，经你确认后删除，备份中的副本也一并删除。

- 接受的参数：`--output`、`<name>`、`--confirm`、`--person-said`、`--asked`。

**示例**

```sh
alphalattice source forget fed-rates
```

### storage cap

显示运营方设定的存储上限、其自动估算值，以及可用磁盘空间。

没有专用参数。

### storage confirm

执行存储计划：删除其中指定的面板数据分块、缺失工作区的数据，或某来源的数据行。

- 必填：`--plan`。
- 可选：`--person-said`、`--source`。

**示例**

```sh
alphalattice storage confirm --plan=blake3:4109b7592132 "--person-said=@said.txt" "--asked=@asked.txt"
```

`said.txt`:

```text
<their words>
```

`asked.txt`:

```text
<the ask_now of that plan, word for word>
```

文件中只写用户就此事说过的原话，文件末尾的换行不计入。

### storage plan

规划存储清理，清理对象为面板数据分块、每个缺失的工作区，或某来源的数据行。须经确认后方可执行。

- 可选：`--source`。

### storage reclaim

列出具体的存储清理计划，经你确认后执行。

- 接受的参数：`--output`、`--confirm`、`--person-said`、`--asked`。

### storage set

把工作区存储上限设为 auto，或设为一个正整数的字节数。已保留的工作成果不受影响。

- 必填：`--cap-bytes`。

**示例**

```sh
alphalattice storage set --cap-bytes=50000000000
```

### storage show

显示存储占用、证据字节数、待清理项目和缺失的工作区。

没有专用参数。

### upgrade acknowledge

按集合哈希，记录你在升级概览中看到的已安装标识。

- 必填：`<upgrade-set>`。

**示例**

```sh
alphalattice upgrade acknowledge blake3:4109b7592132
```

### upgrade show

显示已安装的升级改变了什么：已保存的研究、审查和等待中的任务。

没有专用参数。

### usage-reading set

为本工作区开启或关闭对已绑定智能体会话使用情况的读取。

- 必填：`--enabled`。
- 可选：`--person-said`。

**示例**

```sh
alphalattice usage-reading set --enabled=true "--person-said=@said.txt" "--asked=@asked.txt"
```

`said.txt`:

```text
<their words>
```

`asked.txt`:

```text
<the one-line question as you asked it>
```

文件中只写用户就此事说过的原话，文件末尾的换行不计入。

### usage-reading show

显示服务能否接收并读取原生的智能体遥测数据，以及它保留哪些内容。

没有专用参数。

## CLI 本身 {#the-cli-itself}

### answer show

读取已存成文件的回答，可读全文，也可只读其中一部分。

在本地读取一份已保存的完整回答，不需要服务，也不重新核对。两种视图都会完整显示所选内容。`--output` 保存完整的快照读数，包括原来的回答；其中保存的后续请求不会发送。

- 接受的参数：`--output`、`--file`、`--section`、`--list-sections`、`--format`。

**示例**

```sh
alphalattice answer show --file=output/answer.json --list-sections
```

### demo

在浏览器中打开一个已完成的示例，无需准备，也不用作任何决定。

打开一个已完成的工作台示例，不需要数据和智能体，也不需要回答任何问题。

- 接受的参数：`--port`、`--no-browser`。

**示例**

```sh
alphalattice demo
```

### demo show

读取示例中的研究，作为第一次研究前的参考。它不是证据。

### event declare

记录本客户端就其自身工作在活动流中声明的一个事件。

- 必填：`--file`。

### problem report

写一份问题报告，去掉隐私内容，发送之前先交给用户查看。

写出一份已去除敏感信息的问题报告，供你查看。发送前需要你同意。

- 接受的参数：`--output`、`--sentence`、`--expected-route`。

- 后续步骤 — 内容先由用户查看，经用户同意后才发送。

**示例**

```sh
alphalattice problem report --output output/report.json --sentence "Report the RESEARCH_UPDATE_RUN problem to the developers."
```

### schema show

查看操作清单、某一组操作的字段、单条命令的格式或目标格式。用 --section 可读取指定部分。

查看操作清单、某一组操作的字段、命令的请求和回答格式或目标格式。用 --section 可读取指定部分。

- 接受的参数：`--output`、`<command>`、`--family`、`--section`、`--save-declaration`。

**示例**

```sh
alphalattice schema show "strategy judge"
```

### search docs

用一句话说明你想做什么或想知道什么，返回最接近的文档章节、命令、被拒绝时的解决办法或相关知识。问一个词的含义时，会先用一句话解释。不需要服务或工作区，也不改变任何内容。

- 接受的参数：`<sentence>`。

### serve

启动这个工作区的服务，由它运行各项工作并提供工作台。

为当前工作区启动本机网页服务（Host）。

- 接受的参数：`--stop-on-stdin`、`--detach`、`--resident`、`--no-resident`、`--no-browser`、`--new-research`、`--use-this-copy`、`--port`。

- 后续步骤 — 它给出的链接供用户打开，打开一次即可。

**示例**

```sh
alphalattice serve --no-browser --detach
```
