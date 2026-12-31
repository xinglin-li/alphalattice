<!-- Generated from the command registry. -->
# Command reference

Use each command with the `alphalattice` prefix. The
[CLI guide](cli.md) covers common options and saved answers. Run the command
with `--help` for argument types and limits.

Example answers show selected fields from one offline workspace with synthetic inputs.

## Find a command

- Inspect, query and export market data / 查看、查询和导出市场数据 — [data show](#data-show) → [data ask](#data-ask) → [data take](#data-take)
- Examine prices, relationships and possible outcomes / 分析价格、相关性与可能的结果 — [analyze look](#analyze-look) → [analyze compare](#analyze-compare) → [analyze relate](#analyze-relate) → [analyze foretell](#analyze-foretell) → [analyze table](#analyze-table)
- Write, judge and watch a strategy / 编写、评估和跟踪策略 — [strategy new](#strategy-new) → [strategy check](#strategy-check) → [strategy judge](#strategy-judge) → [strategy watch](#strategy-watch)
- Read a book’s risk / 查看组合风险 — [portfolio risk](#portfolio-risk)
- Find a saved research record / 查找已保存的研究记录 — [record list](#record-list) → [record show](#record-show)
- Check the active workspace / 确认当前工作区 — [workspace show](#workspace-show)

## All commands

## Start and follow the work

### activity list

Reads one page of the activity feed, with the state of any watched Tasks.

- Optional `--after`, `--limit`, `--watch`.

### activity notify

Asks the Host to queue one line to a Codex thread, naming the exact read, when the Task ends, needs a decision, is deferred or first offers the awaited request; returns at once, the wake held in the Task's journal across turns and restarts.

- Required `--task`, `--read`, `--thread`.
- Optional `--until-offered`, `--wake-codex-path`.

### activity recent

Lists the newest requests grouped by agent session and goal, each with its read.

- Optional `--limit`.

### activity refusals

Counts refusals over the last days (30 by default), most frequent first.

- Optional `--days`.

### data ask

Answers one read-only SELECT over the views `data show` lists, at most 1,000 rows; a statement it refuses is told what to change.

- Required `<statement>`.
  - `<statement>` — One read-only SELECT in DuckDB's SQL, 1 to 8,192 characters, over `price` (symbol, sector, day, open, high, low, close, volume, dividend, total_return), `company` (symbol, former_symbols, name, sector, first_day, last_day), `member` (list, symbol, since, until), `filing` (symbol, form, public_day, period_end, title) and the history's views.

- Use it — Read a bounded result from a read-only SQL query.
- Other cases — Use data take when you need the whole result in a file.
- Next — Use data take to export the same query.

<details>
<summary>中文说明</summary>

- 适用情形 — 通过只读 SQL 获取有限行数的查询结果。
- 其他情形 — 若需将完整结果写入文件，请用 data take。
- 后续步骤 — 用 data take 导出同一查询的结果。

</details>

**Example / 示例**

```sh
alphalattice data ask 'SELECT symbol, count(*) AS sessions FROM price GROUP BY symbol ORDER BY symbol'
```

**Answer excerpt / 结果节选**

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

Brings the daily prices, splits and dividends of up to 20 companies no index list here holds, by symbol or name, from Yahoo under the workspace's network setting, and each company's filings and dated figures from the SEC once the person has agreed to filings; what is held already is not asked for again.

- Required `<companies>`.

### data show

Lists what a question to the data may read: the prices, companies, index lists and filings here, each view with a line for every column, its span, how many rows it holds and questions already put to it; and the history's views.

This command has no command-specific arguments.

- Use it — See which market views and columns the workspace offers.
- Other cases — Use data ask when you already know the view and want rows.
- Next — Use data ask with a view named in the answer.

<details>
<summary>中文说明</summary>

- 适用情形 — 查看工作区提供的市场数据视图与字段。
- 其他情形 — 若已确定视图并需要查询记录，请用 data ask。
- 后续步骤 — 选定返回结果中的视图后，用 data ask 查询。

</details>

**Example / 示例**

```sh
alphalattice data show
```

**Answer excerpt / 结果节选**

```json
{
  "market.price.columns.close": "The last price of the day, in today's shares: splits are taken out, dividends are not.",
  "market.price.columns.day": "The trading day.",
  "market.price.columns.symbol": "The symbol the share trades under today, or last did, for all its days. Where another company has it now, the earlier one is named by it and its number, as SGEN.US8125781026."
}
```

### data take

Writes a whole table of prices, companies, lists or filings to one CSV file, or Parquet with `--as parquet`: one SELECT's, or that of `--names` or `--list` with the fields and days given.

- Optional `--as`.
- `--fields`, `--first-day`, `--last-day`. Use these only with company names or a list.
- `<statement>`, `--names`, `--list`. Supply exactly one input: a SELECT, company names, or a list.
  - `<statement>` — One read-only SELECT in DuckDB's SQL, 1 to 8,192 characters, over `price` (symbol, sector, day, open, high, low, close, volume, dividend, total_return), `company` (symbol, former_symbols, name, sector, first_day, last_day), `member` (list, symbol, since, until), `filing` (symbol, form, public_day, period_end, title) and the history's views.
  - `--first-day` — The span's first day, as YYYY-MM-DD.
  - `--last-day` — The span's last day, as YYYY-MM-DD; for a strategy's days, at the latest a year before the last session held.
  - `--fields` — The table's columns, with commas between, of `price` and `company` as `data show` lists them; every number of a day when absent.
  - `--as` — `csv`, which any Python and any spreadsheet opens, when absent; or `parquet`. one of csv, parquet
  - `--list` — The companies of the table by their index list as it is today: SP500, NASDAQ100, DJIA.
  - `--names` — The companies of the table, with commas between: symbols, or names as `data show` spells them (`NVDA, Coca-Cola`).

- Use it — Write a market-data query result to CSV or Parquet.
- Other cases — Use data ask to inspect a small result before exporting.
- Next — Open the file reported by the command.

<details>
<summary>中文说明</summary>

- 适用情形 — 将市场数据查询结果写入 CSV 或 Parquet。
- 其他情形 — 导出前可用 data ask 检查少量结果。
- 后续步骤 — 打开命令返回的文件。
- `--fields`, `--first-day`, `--last-day`. 这些选项仅适用于按公司或名单导出。
- `<statement>`, `--names`, `--list`. 请从 SELECT 语句、公司名称或名单中任选一种输入。

</details>

**Example / 示例**

```sh
alphalattice data take "SELECT symbol, day, close FROM price WHERE symbol = 'EXA' ORDER BY day LIMIT 3"
```

**Answer excerpt / 结果节选**

```json
{
  "first_day": "2023-06-16",
  "last_day": "2023-06-21",
  "rows": 3
}
```

### decision answer

Records the person's answer to a question an agent asked or to a pending plugin activation; an agent that relays it gives the person's own words in `--person-said`.

- Required `--answer`, `--decision`.
- Optional `--person-said`.

### decision list

Lists everything waiting on a person, each with the request that takes it.

- Optional `--decision`, `--wait-seconds`.

### goal abandon

Closes an open goal as abandoned, recording why.

- Required `--reason`.
- Optional `<goal>`.

### goal attach

Attaches an exact read to the goal as evidence under a stage.

- Required `--reason`, `--file`.
- Optional `--revision`, `<goal>`.

### goal continue

Returns the draft that continues a study linked to the goal; plans and runs nothing.

- Required `--revision`, `--task`.
- Optional `--binding`, `--input`.

### goal export

Exports a goal's verified record, with the book deliveries it names, as JSON, YAML or HTML.

- Optional `--revision`, `<goal>`.

### goal list

Lists goals newest first, a page at a time, or those of one agent session.

- Optional `--session-id`, `--cursor`, `--limit`, `--page-size`, `--page-token`, `--task`.

### goal narrative

Shows a goal's saved revision as recorded, without re-verifying its evidence.

- Optional `--revision`, `<goal>`, `--seen`, `--wait-seconds`.

### goal note

Records a decision, conclusion or open hypothesis in the goal's record.

- Required `--reason`, `--file`.
- Optional `--revision`, `<goal>`.

### goal open

Opens a goal from its declaration and binds this agent session to it; the Host mints a new goal's id, and a goal_id opens only an existing goal.

- Required `--file`.
- Optional `--reason`, `--from-step`, `<goal>`, `--opening-asks`, `--sentence`.

### goal profile

Reads recorded stage times and coverage for a goal.

- Optional `--revision`, `<goal>`.

### goal reference

Verifies one named reference of an exact saved goal revision at its owner.

- Required `--revision`, `--reference`.

### goal revise

Revises an open goal's declaration with a reason; a changed objective marks earlier evidence post hoc.

- Required `--reason`, `--file`.
- Optional `--revision`, `<goal>`.

### goal schema

Prints the goal declaration, reference, note and submission schemas, with a starter declaration.

This command has no command-specific arguments.

### goal show

Shows a goal's latest or a chosen revision, re-verifying every reference at its owner.

- Optional `--revision`, `<goal>`.

### goal submit

Submits the completion document; the Host seals the goal complete or lists what is missing.

- Required `--file`.
- Optional `--revision`, `<goal>`.

### goal take

Goes on with a research begun in another app or an earlier conversation: with no id, lists the works that can be gone on with; with an id, or its last eight characters, binds this agent session to it and says what is done, what failed and what is left.

- Optional `--goal`, `<id>`.

### recovery list

Reads every unfinished Task: liveness, stages, kept work, incidents and permitted recovery.

This command has no command-specific arguments.

### recovery run

Resumes a Task that needs recovery, or retries a blocked study whose artifact was repaired.

- Required `<task>`.
- Optional `--expected`.

### recovery show

Shows what stopped a Task, what stays verified and what recovery its owner permits.

- Required `<task>`.

### reflection read

Reads the recorded digest of one closed question.

- Supply one set of arguments (`--goal`) or (`--road-id`) or (`--task`).

### road cancel

Ends a road CANCELLED and asks its running step's Task to stop at its safe point; finished steps stay for a later road.

- Required `<road-id>`.

### road propose

Shows a registered road for these inputs: its steps, their kinds and operations, and its id when it is already approved; given a bundle folder, the road whose briefs named it and the answers that road still awaits.

- Required `<road>`.
- Optional `--dir`, `--road-inputs`.

### road run

Approves or joins a road and walks it on the Host; answers at its next checkpoint (JUDGEMENT, PERSON_DECISION, REFUSED, ENDED), past the one --road-checkpoint names when no decision is sent, or STILL_RUNNING at --max-wait.

- Optional `--road`, `--road-checkpoint`, `--road-decision`, `--road-id`, `--road-inputs`, `--wait-seconds`, `--thread`.

### session usage

Reads the bound conversations' numerical native telemetry from the catalog; nothing else runs, and reading off reads nothing.

This command has no command-specific arguments.

### task cancel

Requests cancellation of a Task, optionally against the Task version you read.

- Required `<task>`.
- Optional `--expected`.

### task list

Lists the workspace's Tasks with their states, or one agent session's, a page at a time.

- Optional `--session-id`, `--cursor`, `--limit`.

### task show

Shows one Task's state, stages, timing and incident; may wait for it to move on.

- Required `<task>`.
- Optional `--until-offered`, `--section`, `--wait-seconds`.

### workspace show

Shows the workspace's inputs, recent studies and Tasks, data state, and next steps.

This command has no command-specific arguments.

- Use it — Confirm the workspace and see what it holds before starting research.
- Other cases — Use data show for the market views and their columns.
- Next — Run data show to choose a view to query.

<details>
<summary>中文说明</summary>

- 适用情形 — 开始研究前，确认当前工作区及其已有内容。
- 其他情形 — 若需查看市场数据视图及字段，请用 data show。
- 后续步骤 — 用 data show 选定要查询的视图。

</details>

**Example / 示例**

```sh
alphalattice workspace show
```

**Answer excerpt / 结果节选**

```json
{
  "execution_mode": "RESEARCH_PREPARATION",
  "installed_strategies": []
}
```

## Studies: Factor, then Alpha; Risk beside them

### candidate compare

Compares two saved Alpha candidates from stored evidence; names no winner, recomputes nothing.

- Required `--left-candidate`, `--left`, `--right-candidate`, `--right`.

### curation show

Shows a completed Factor study's curation choices and what a decision must name.

- Required `<task>`.

### curation submit

Records a Factor study's curation decision: which factors go on, and why; no Task.

- Required `--file`, `<task>`.

### declaration convert

Converts a declaration between JSON and YAML; admits no plan or Task.

- Required `--file`.

### feature activate

Activates a reviewed formula factor into the workspace's daily feature catalog.

- Required `<factor>`, `--plan`.
- Optional `--person-said`.

### feature controls

Shows the formula language, admitted recipes and an editable feature declaration for an input.

- Required `--binding`.
- Optional `--plan`.

### feature deactivate

Removes an activated formula factor from the workspace's daily feature catalog.

- Required `<factor>`.
- Optional `--person-said`.

### feature list

Lists the formula factors the workspace's plans declare, with activation and latest trial.

- Optional `--page`.

### feature plan

Plans a feature change from its declaration and saves the plan; nothing is built.

- Required `--file`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### feature review

Shows a formula factor's review packet: contract, trials, build coverage and activation.

- Required `<factor>`, `--plan`.

### feature run

Builds a planned feature's raw or preprocessed values as a Task.

- Required `--plan`.
- Optional `--output-dir`, `--recovery-task-hash`, `--recovery-task-id`.

### feature show

Shows a feature build Task: its verified columns, counts and what they can feed.

- Required `--task`.

Shows a saved feature plan: its changes, work and next requests.

- Required `--plan`.

### foundation draft

Drafts the Alpha declaration that builds on a sealed Foundation.

- Required `<admission>`.

### foundation export

Exports a sealed Foundation admission as JSON.

- Required `<admission>`.

### foundation list

Lists Foundation admissions with each current, historical or refused read.

This command has no command-specific arguments.

### foundation preview

Previews the Foundation a curated Factor study would seal; nothing is sealed.

- Required `--receipt`, `--binding`, `--input`, `--task`.

### foundation seal

Seals the Foundation admission just previewed, named by its admission hash.

- Required `<admission>`.

### foundation show

Shows one sealed Foundation by its admission hash, read from its recorded graph.

- Required `<admission>`.

### foundation summary

Reads one sealed admission's label metadata without verifying its source graph.

- Required `--admission`.

### handoff preview

Previews the Alpha declaration built on a curated Factor decision; nothing is planned or run.

- Required `--receipt`, `--task`.
- Optional `--file`, `--binding`, `--input`.

### model activate

Activates a reviewed Alpha model for this workspace's research.

- Required `<model>`.
- Optional `--person-said`.

### model deactivate

Removes an activated Alpha model from this workspace's catalog.

- Required `<model>`.
- Optional `--person-said`.

### model list

Lists installed and extension Alpha models, each with its review packet.

This command has no command-specific arguments.

### plugin list

Lists each installed capability: its plugin, effect, state and input schema.

This command has no command-specific arguments.

### plugin run

Runs one installed capability with parameters its input schema admits; answers its receipt.

- Required `<capability>`.
- Optional `--params`.

### study compare

Compares two completed Portfolio books on the same input and support; names no winner.

- Required `--left`, `--right`.
- Optional `--session`.

### study continue

Continues a saved study by drafting, planning and running its next version in one request.

- Required `<task>`.
- Optional `--sentence`.

### study controls

Shows the controls and an editable declaration for a new study on a research input.

- Optional `--component`, `--kind`, `--preparation`, `--binding`, `--lifecycle`, `--input`.

### study draft

Copies a completed study's declaration for editing, onto its own input or a chosen one.

- Required `<task>`.
- Optional `--binding`, `--input`.

### study export

Exports a verified study as JSON, YAML and HTML with an export hash.

- Required `<task>`.
- Optional `--session`.

### study list

Lists every study Task with its kind, input and declared choices.

This command has no command-specific arguments.

### study plan

Plans a study from its declaration and keeps the plan for an hour; nothing runs.

- Optional `--receipt`, `--factor-study`, `--binding`, `--origin`, `--sentence`, `--recovery-task-hash`, `--recovery-task-id`, `--input`.
- Required `--file`.

### study promote

Runs an explored study's declaration on its whole universe as a Task, or reuses it.

- Required `<task>`.

### study run

Runs a kept plan as a Task, optionally testing a stated hypothesis.

- Required `--plan`.
- Optional `--hypothesis`, `--sentence`, `--recovery-task-hash`, `--recovery-task-id`.

### study show

Shows a kept plan by its hash: available, expired, invalid or missing, and what follows.

- Required `--plan`.

Shows a saved study verified against its sealed evidence, its standing first.

- Required `<task>`.
- Optional `--session`.

### study summary

Shows a completed Alpha study's recorded model, training facts and metrics, without re-verifying evidence.

- Required `<task>`.

### study verify

Checks a saved study still matches the installed code and evidence; recomputes nothing, admits no Task.

- Required `<task>`.

### study verify-all

Verifies every saved study's sealed evidence in full, as a Task that yields to waiting work.

- Optional `--recovery-task-hash`, `--recovery-task-id`.

### training plan

Plans model inputs for a component on a research input; fitting and validation follow in the Alpha study.

- Required `--component`, `--input`.
- Optional `--binding`, `--lifecycle`, `--recovery-task-hash`, `--recovery-task-id`.

### training run

Prepares planned model inputs as a Task, or reuses them; no model is fit or validated.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### training show

Shows the model-input preparation Task, sources and support; fitting and validation are later Alpha study work.

- Required `--task`.

### trial list

Lists feature trials with their state and current step.

This command has no command-specific arguments.

### trial run

Starts or reopens a trial: builds a planned feature, screens it, reruns a finished study.

- Required `--plan`, `--task`.

### trial show

Shows a feature trial's steps and, once complete, its comparison; changes nothing.

- Required `<trial>`.

## Small questions, answered in seconds

### analyze compare

Which did better, and is the difference real?

- Required `<names>`.
- Optional `--since`.
  - `<names>` — One to five: a company's symbol or name, `SPY`, `book` (the strategy at work), `strategy:<name>`, `sector:<name>`.
  - `--since` — The day to count from, at its close (YYYY-MM-DD).

- Use it — Compare returns and risk for several subjects on a shared period.
- Other cases — Use analyze look to examine one share’s recent movement.
- Next — Use analyze relate to check co-movement.

<details>
<summary>中文说明</summary>

- 适用情形 — 在同一时间区间比较多个标的的收益与风险。
- 其他情形 — 若需细看一只股票的近期走势，请用 analyze look。
- 后续步骤 — 用 analyze relate 查看各标的之间的联动。

</details>

**Example / 示例**

```sh
alphalattice analyze compare EXA EXB
```

**Answer excerpt / 结果节选**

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

How far may it move next, and how sure is that?

- Required `<names>`.
- Optional `--ahead`.
  - `--ahead` — How far: `day` (the next session), `week` (5 sessions) or `month` (21).
  - `<names>` — One to five: a company's symbol or name, `SPY`, `book` (the strategy at work), `strategy:<name>`, `sector:<name>`.

- Use it — Measure what the workspace can support about a named subject’s forward returns.
- Other cases — Use analyze look to review observed performance.
- Next — Read the reported coverage before drawing a conclusion.

<details>
<summary>中文说明</summary>

- 适用情形 — 基于工作区证据，评估指定标的的未来收益。
- 其他情形 — 若需查看已发生的收益，请用 analyze look。
- 后续步骤 — 先检查返回结果中的样本覆盖情况，再作判断。

</details>

**Example / 示例**

```sh
alphalattice analyze foretell EXA --ahead week
```

**Answer excerpt / 结果节选**

```json
{
  "subjects.0.figures.high_price.value": 120.71,
  "subjects.0.figures.low_price.value": 113.11,
  "subjects.0.name": "EXA",
  "subjects.0.settles": "2026-08-07"
}
```

### analyze gap

Does the gap between two prices close again?

- Required `<pair>`.

### analyze look

How has it done, and how does it move?

- Required `<names>`.
- Optional `--amount`, `--since`.
  - `--amount` — Dollars put in at that close, to say what they are worth now. above 0
  - `<names>` — One to five: a company's symbol or name, `SPY`, `book` (the strategy at work), `strategy:<name>`, `sector:<name>`.
  - `--since` — The day to count from, at its close (YYYY-MM-DD).

- Use it — Inspect a share’s returns and recent price movement.
- Other cases — Use analyze compare to compare several shares on common dates.
- Next — Use analyze relate to check what moves with it.

<details>
<summary>中文说明</summary>

- 适用情形 — 查看个股收益和近期价格波动。
- 其他情形 — 若需按相同日期比较多只股票，请用 analyze compare。
- 后续步骤 — 用 analyze relate 查看与该股同向或反向变动的标的。

</details>

**Example / 示例**

```sh
alphalattice analyze look EXA
```

**Answer excerpt / 结果节选**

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

What does it move with, and has that changed?

- Required `<names>`.
- Optional `--since`.
  - `<names>` — One to five: a company's symbol or name, `SPY`, `book` (the strategy at work), `strategy:<name>`, `sector:<name>`.
  - `--since` — The day to count from, at its close (YYYY-MM-DD).

- Use it — Check how daily returns have moved together.
- Other cases — Use analyze compare for returns and risk side by side.
- Next — Use analyze table to construct a further test from dated rows.

<details>
<summary>中文说明</summary>

- 适用情形 — 查看标的日收益的联动关系。
- 其他情形 — 若需并列查看收益与风险，请用 analyze compare。
- 后续步骤 — 如需用逐日记录做进一步检验，请用 analyze table。

</details>

**Example / 示例**

```sh
alphalattice analyze relate EXA EXB
```

**Answer excerpt / 结果节选**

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

Answers a question over one share, a few or the whole list in steps: describes a column, makes new ones, and says what came after a signal and whether chance alone would bring it.

- Required `<rows-from>`.
- Optional `--keep-always`, `--save-as`, `--steps`.
  - `--keep-always` — With --save-as, keep the saved table indefinitely instead of seven days.
  - `<rows-from>` — What the table begins from: the name of one kept here, a SELECT over the views `data show` lists with `symbol` and `day` among its columns, or the full path of a CSV or Parquet file.
  - `--save-as` — The name to keep the table under, for a later question to begin from.
  - `--steps` — Steps in order: transform adds columns or declares a model with made_by, describe reads columns and optional expected keys, check reads data coverage and limitations without counting a look, sort groups by a signal, regress tests a numeric signal (on) against a forward return (outcome) with one to six controls (beside), and test compares outcomes or a sort spread by regime.

- Use it — Run a sequence of analysis steps on dated rows.
- Other cases — Use data ask if a read-only query answers the question.
- Next — Use --save-as to keep the table for a later analysis.

<details>
<summary>中文说明</summary>

- 适用情形 — 对带日期的记录依次执行分析步骤。
- 其他情形 — 若只读查询即可回答问题，请用 data ask。
- 后续步骤 — 若后续分析需要复用结果，请用 --save-as 保存表格。

</details>

**Example / 示例**

```sh
alphalattice analyze table 'SELECT symbol, day, close FROM price ORDER BY symbol, day LIMIT 10' --steps '[{"do":"describe","columns":["close"]}]'
```

**Answer excerpt / 结果节选**

```json
{
  "found.0.columns.close.mean": 101.376,
  "found.0.do": "describe",
  "table.rows": 10
}
```

## Portfolio

### book draft

Drafts a Portfolio book declaration from one candidate of a completed Alpha study.

- Required `--candidate`, `--task`.

### book export

Exports one delivery report binding a selected book with its comparison, Risk link and review.

- Optional `--commentary`, `--question`, `--left`, `--review`, `--right`, `--risk-report`.
- Supply one set of arguments (`--task` and `--receipt` and `--session`) or (`--update` and `--update-publication` and `--basis`).

### portfolio risk

Shows how a dated book could lose, and how much: what carries its risk, what past falls would have cost, and whether the model was right.

- Required `<task>`.
- Optional `--beside`.
  - `--beside` — The Task of another dated update, whose own whole answer stands under `beside`.
  - `<task>` — The Task, by its id.

- Use it — Read a book's risk using the Task ID from a dated Portfolio update.
- Other cases — Use analyze relate to compare the underlying names’ returns.
- Next — Read the Task’s record for the inputs and decisions behind the result.

<details>
<summary>中文说明</summary>

- 适用情形 — 使用组合更新的任务 ID 查看对应日期的组合风险。
- 其他情形 — 若需比较成分标的的收益联动，请用 analyze relate。
- 后续步骤 — 查看任务记录，了解结果依据的输入和决策。

</details>

**Example / 示例**

```sh
alphalattice portfolio risk a1fa0001-000
```

**Answer excerpt / 结果节选**

```json
{
  "companies": 2,
  "covered_weight": 1.0,
  "risk_as_of": "2026-07-31",
  "status": "BOOK_RISK"
}
```

### portfolio show

Reads one exact book's saved report or latest Forward composite.

- Required `<task>`.
- Optional `--performance`, `--portfolio-scope`, `--session`.

### release freeze

Freezes a saved development result, by its hash, as a candidate for finalization.

- Required `--result`.

### release show

Shows a frozen candidate's release state and next permitted action; grants nothing.

- Required `<candidate>`.

### result compare

Compares two saved installed-strategy results: which controls differ and how metrics compare; no winner.

- Required `--left`, `--right`.

### result export

Returns the export manifest of a saved result; recomputes nothing.

- Required `<result>`.

### result list

Lists result metadata, for one Task when selected; opens no reports.

- Optional `--task`.

### result show

Opens a saved result's report: window, book, controls and readouts; reruns nothing.

- Required `<result>`.
- Optional `--session`.

### risk-link add

Attaches a completed Risk study's report to a Portfolio book as evidence; weights unchanged.

- Required `--risk-study`, `--task`.
- Optional `--scope`.

### risk-link export

Exports one linked Risk report of a Portfolio book as HTML with its hash.

- Required `--risk-report`, `--task`.

### risk-link list

Lists the Risk reports linked to a Portfolio book, each with its export request.

- Required `--task`.

### strategy activate

Runs eligible installed research strategies forward in Daily with the sizing of their selected Portfolio book when one is installed.

- Required `<task>`.
- Optional `--dir`, `--person-said`.

### strategy check

Run a strategy's file on a few made-up days in its own guarded process: it passes, or the first fault names what is wrong and what to change.

- `<name>` — The strategy: its file's name in the workspace's strategies/, without .py.

- Use it — Check that a strategy file can load and run on a small guarded sample. On success, tried_before gives earlier tries on the same list in this workspace, including goal and loose tries. Failures and worse outcomes come first, then newer entries within each group. Each row gives the label, change, outcome and original chance. omitted counts tries left out by the five-row or 1,200-character limit.
- Other cases — Use strategy judge to submit a checked file for evaluation.
- Next — Run strategy judge on the checked file.

<details>
<summary>中文说明</summary>

- 适用情形 — 检查策略文件能否加载，并在受限环境的小样本上运行。检查通过后，tried_before 列出工作区内同一名单的历史试验，包括目标下的试验和独立试验。失败和表现更差的试验排在前面，各组按登记时间从新到旧排列。每条包含标签、改动、结果和原先给出的概率。omitted 统计因五条或 1,200 字符上限而省略的试验。
- 其他情形 — 检查通过后，如需正式评估，请用 strategy judge。
- 后续步骤 — 用 strategy judge 评估检查通过的文件。

</details>

**Example / 示例**

```sh
alphalattice strategy check example
```

**Answer excerpt / 结果节选**

```json
{
  "sample.days": 12,
  "status": "PASSED",
  "strategy": "example"
}
```

### strategy controls

Shows the strategy-preparation declaration schema and the completed Alpha and Risk studies it can use.

This command has no command-specific arguments.

### strategy days

Writes what a strategy's file is given on each day of a span to a folder of Parquet files, for your own research; it ends a year before the last session.

- Required `--first-day`, `--last-day`.

### strategy deactivate

Stops the strategy that runs, or the one named; its history stays readable; a person's.

- Optional `--person-said`, `<package>`.

### strategy deploy

Asks the person one question about putting a strategy to work: what starts, what stops, from which session and what the daily schedule does; their yes starts it.

- Required `<strategy-name>`.
- Optional `--dir`, `--person-said`, `--beside`, `--in-place-of`.

### strategy install

Installs a prepared strategy as non-default research in this workspace; the running service serves its packages at once.

- Required `--task`.

### strategy judge

Judges a checked strategy or model file, or up to thirty versions of a strategy as one set; a bare repeat reads the latest scorecard, or goes on after a stop or with a month of new days.

- Required `<strategy-file>`.
- Optional `--changed-from`, `--sentence`, `--search-overrun-reason`, `--change`, `--considered`, `--vary`, `--tried-in-scripts`.
- `--idea`, `--label`, `--chance`. Supply all three to enter a new judgement. Omit all three to read or resume the latest judgement of the same file contents.
  - `--changed-from` — Use the earlier try ID, or a strategy file name for the bytes it holds now.
  - `--sentence` — The person's own sentence that asked for the work, as they typed it; never your wording.
  - `--search-overrun-reason` — Why this goal's search needs one more version beyond its declared limit.
  - `--chance` — The chance, from 0 to 1, that a strategy beats holding its list after costs, or that a model's scores rank what follows. from 0 to 1
  - `--change` — The one thing changed from that try: what it is now and what it was before, in the language of the person's sentence; two versions of a research never share one.
  - `--considered` — What was considered and not run, up to five ideas, each with why; an empty list says that nothing was.
  - `<strategy-file>` — The file to judge: its name in the workspace's folder of its kind, without .py.
  - `--idea` — The idea a new file tries, in one sentence in the language of the person's own; written down before its first day.
  - `--label` — A few words that name this version by what sets it apart, in the language of the person's sentence; two versions never share one.
  - `--vary` — A line at the top of the one strategy named, and the values to try in it: `names=10,20,30`.
  - `--tried-in-scripts` — How many versions your scripts compared before this file was chosen, 0 where they chose nothing. from 0 to 1000000

- Use it — Enter a checked strategy for judgement or read its existing judgement. The first strategy reply gives tried_before with the same list scope, order and omitted count as strategy check. An unresolved predecessor can include up to three nearby tries and a command to retry using the first ID.
- Other cases — Use strategy check to validate the file before entering it.
- Next — Follow the Task if the answer starts one.

<details>
<summary>中文说明</summary>

- 适用情形 — 提交已检查的策略进行评估，或读取现有评估。首次返回策略评估时，tried_before 的名单范围、排序和省略数量与 strategy check 相同。若无法找到改动来源，返回结果可列出最多三个相近的试验，并给出已填好第一个试验编号的重试命令。请用早先的试验编号，或者用策略文件名指向该文件当前的内容。
- 其他情形 — 提交前请先用 strategy check 验证文件。
- 后续步骤 — 若返回结果启动了任务，请跟进该任务。
- `--idea`, `--label`, `--chance`. 新评估须提供全部三项。三项均省略时可读取或继续同一文件内容的最近一次评估。

</details>

**Example / 示例**

```sh
alphalattice strategy judge example --idea 'Hold the sample list' --label 'Example strategy' --chance 0.5
```

**Answer excerpt / 结果节选**

```json
{
  "next_requests.status.operation": "STATUS",
  "status": "ADMITTED"
}
```

### strategy limits

Shows the owner's limits on every strategy's book, with each one's last change, and the strategies that buy nothing because of a fall.

This command has no command-specific arguments.

### strategy new

Write a strategy's file that runs as it stands into the workspace's strategies folder; the author then writes what it holds each day.

- `<name>` — The strategy: its file's name in the workspace's strategies/, without .py.
- `--like` — The working file to start from: a strategy of this workspace by its name, to change one thing in it, or one that ships: every name of the list held alike (hold-the-list), the 20 that rose most over a year in equal parts, the example a first use starts with (strongest-twenty), the 35, half in cash in rough times (momentum), or a ridge over every factor that learns each quarter (slow-ridge).
- `--from-table` — Write the file from a rule instead: hold the names a kept table's column puts first. This names the table, and --score its column.
- `--score` — With --from-table, the column to rank by, the highest first.
- `--names` — With --from-table, how many names it holds; 20 when omitted.
- `--keep` — With --from-table, a held name stays while it ranks within this many; half as many again as --names when omitted.
- `--days` — With --from-table, when it trades: at every close, or at the first of each week or month; weekly when omitted.
- `--largest` — With --from-table, the most of the money one name gets when it trades, as 0.05; what is above it stays cash. No limit when omitted.
- `--cash` — With --from-table, the share of the money kept in cash; 0 when omitted.

- Use it — Create a strategy file to edit, from a working starter or from a kept table's column.
- Other cases — Use strategy check if the file already exists.
- Next — Run strategy check after editing the file.

<details>
<summary>中文说明</summary>

- 适用情形 — 新建可编辑的策略文件，可从现有模板开始，也可按已保存表格的一列打分生成。
- 其他情形 — 若策略文件已存在，请用 strategy check 检查。
- 后续步骤 — 编辑后用 strategy check 检查文件。

</details>

**Example / 示例**

```sh
alphalattice strategy new example --like hold-the-list
```

**Answer excerpt / 结果节选**

```json
{
  "file": "strategies/example.py",
  "status": "WRITTEN"
}
```

### strategy plan

Plans a strategy preparation from promoted Alpha and Risk studies; nothing runs.

- Required `--file`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### strategy reproduce

Works a kept verdict out again from the prices known when it was judged and says whether it comes out the same; it enters no try and changes no result.

- Required `<trial>`.

### strategy run

Prepares the planned strategy's Portfolio inputs from its Alpha and Risk studies, as a Task.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### strategy set-limit

Proposes a limit on every strategy's book, or that a strategy buys again after a fall: asks the person one question and does it on their yes; a narrower limit needs none.

- Optional `--deepest-fall`, `--largest-name`, `--largest-sector`, `--open-again`, `--remove`, `--person-said`, `--traded-a-day`.

### strategy show

Shows a strategy preparation Task, what it prepared and what is still missing.

- Required `--task`.

### strategy watch

Compares settled results with each running strategy's historical range to show when a sustained shortfall began, with daily results for a named strategy.

- Optional `--package`.
  - `--package` — The installed strategy package, by its id.

- Use it — Read the state of strategies the workspace tracks.
- Other cases — Use strategy judge to evaluate an authored file before installation.
- Next — Open the record for the strategy you want to investigate.

<details>
<summary>中文说明</summary>

- 适用情形 — 查看工作区所跟踪策略的当前状态。
- 其他情形 — 若需在安装前评估策略文件，请用 strategy judge。
- 后续步骤 — 打开待查策略对应的记录。

</details>

**Example / 示例**

```sh
alphalattice strategy watch
```

**Answer excerpt / 结果节选**

```json
{
  "status": "WATCHED",
  "strategies": []
}
```

### strategy-book controls

Lists the controls of an installed strategy's Portfolio book, with defaults and limits.

- Optional `--package`.

### strategy-book preview

Previews an installed strategy's book from its controls: window, reuse and work; nothing runs.

- Required `--file`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### strategy-book run

Runs an installed strategy's book from its controls, or reuses an identical saved result.

- Required `--file`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

## Evidence and CRO

### analyst-reads set

Relays the person's answer on who reads a review's Analyst bundles; it stands for later reviews within the limits of the question they answered.

- Required `--bundles`, `--mode`.
- Optional `--person-said`.

### analyst-reads show

Shows how the lead reads a review's Analyst bundles, the person's standing answer, and the bundle count it covers.

- Optional `--bundles`, `--analyst-reads-bytes`, `--dir`.

### bundle prepare

Writes or continues a specialist's complete bundle in its own directory; names its answer file.

- Required `--role`, `--dir`.
- Optional `--unit`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--task`, `--tryout-ranking`, `--update-publication`, `--update`.

### bundle submit

Submits an agent's answer to its bundle; the Host accepts it or names each problem.

- Required `--file`, `--dir`.
- Optional `--key`.

### committee ask-daily

Offers the person's Daily committee question without changing the workspace setting.

This command has no command-specific arguments.

### committee daily

Sets the person's relayed committee choice for later Daily dates without a floor, where off offers the PM's view and a committee on request, while existing floors continue to their reports and first use convenes its own committee.

- Required `--enabled`.
- Optional `--person-said`.

### committee open

Opens the investment committee on a date's published positions, or reads the one open; offers each member's bundle, which `bundle prepare` writes into a new, empty or matching directory.

- Required `--update`.

### committee show

Shows the committee's floor: its stage, members, tension points and the messages a member has not seen.

- Required `--update`.
- Optional `--key`, `--role`, `--seen`, `--wait-seconds`.

### committee submit

Sends one member's message to the committee's floor, checked by its rules.

- Required `--key`, `--file`, `--role`, `--update`.

### evidence continue

Admits one more bounded source-reading session over a prepared packet, as a Task.

- Required `--continues`, `--spans`, `--session-limit`, `--task`, `--window-limit`.
- Optional `--unit`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`.

### evidence documents

Lists the workspace's retained SEC documents, newest first, a page at a time; fetches nothing.

- Optional `--page`.

### evidence export

Exports a published CRO review with its dossier and verified evidence spans.

- Optional `--citation-entity`, `--citation-page`, `--citation-unit`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--prior-review`, `--result`, `--review`, `--update-publication`, `--update`.

### evidence install

Installs an Evidence source package in the running Host as a Task: its environment, model, acquisition, index and publication; served at once.

- Required `--setup`.
- Optional `--person-said`.

### evidence ledger

Reads a book's issuer-topic reading ledger from its sealed packets, twenty groups a page.

- Optional `--receipt`, `--study`, `--handoff`, `--page`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`.

### evidence packet

Delivers one prepared evidence packet for an Analyst, whole, in parts or as a chosen detail.

- Required `--task`.
- Optional `--context`, `--budget`, `--part`, `--detail`, `--unit`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`, `--view-entity-id`, `--view-from`, `--days`, `--view-to`, `--view-topic`.

### evidence preview

Previews a book's evidence preparation: scope, sources and prerequisites; no Task or acquisition.

- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--recovery-task-hash`, `--recovery-task-id`, `--result`, `--update-publication`, `--update`.

### evidence quote

Opens filings a search found, or places a company on its list by a sentence its filing holds letter for letter.

- Required `--file`, `--search`.

### evidence refresh

Requests an evidence refresh; the product runs no model, so use `bundle prepare`.

- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`.

### evidence run

Prepares Evidence for a book or the five-minute trial's ranked holdings as a Task: acquires, reads and seals sources; no findings.

- Optional `--as-of`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--preparation`, `--recovery-task-hash`, `--recovery-task-id`, `--result`, `--tryout-ranking`, `--update-publication`, `--update`.

### evidence search

Asks the SEC's own full-text search which filings of a list of companies hold a phrase, and reads when each was accepted; opens the text of none.

- Required `--file`.

### evidence select

Records which published analysis a book's review reads; refuses one that is not eligible.

- Required `--analysis`.
- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`.

### evidence show

Shows a book's Evidence and CRO state, from preparation to published review.

- Optional `--citation-entity`, `--citation-page`, `--citation-unit`, `--detail`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--review`, `--update-publication`, `--update`, `--view-entity-id`, `--days`, `--view-topic`.

### evidence submit

Submits an Analyst's answer to a prepared packet; accepted findings publish as a Task.

- Required `--file`, `--context`, `--task`.
- Optional `--unit`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--tryout-ranking`, `--update-publication`, `--update`.

### evidence-consent set

Sets the consent to official SEC acquisition: documents per issuer, in all, and bytes.

- Required `--per-issuer`.
- Optional `--bytes`, `--documents`, `--person-said`.

### evidence-consent show

Shows the consent to official SEC acquisition and the budget it admits.

This command has no command-specific arguments.

### review dossier

Delivers a book's CRO dossier and answer contract, in parts when it is large.

- Optional `--budget`, `--part`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--dossier`, `--read-at`, `--update-publication`, `--update`.

### review finding

Delivers one CRO finding with its verified cited evidence.

- Required `<finding>`.
- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--dossier`, `--review`, `--read-at`, `--update-publication`, `--update`.

### review request

Requests a CRO review of a book; the product runs no model, so use `bundle prepare`.

- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`.

### review submit

Submits a CRO's answer to its dossier; accepted risks publish as a Task.

- Required `--file`, `--dossier`, `--policy`, `--schema-hash`.
- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--read-at`, `--update-publication`, `--update`.

## Data and updates

### automation set

Set --enabled with --packages to schedule updates, or --capital-usd with --package to declare one book's capital for the committee.

- Optional `--person-said`.
- Supply one set of arguments (`--enabled` and `--packages`) or (`--package` and `--capital-usd`).

### automation show

Shows whether the daily research update is on, its packages and next due time.

This command has no command-specific arguments.

### calibration plan

Plans calibration of a package's Portfolio input from a published score snapshot; fits nothing.

- Required `--snapshot`, `--package`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### calibration run

Prepares a package's Portfolio input from a calibration plan as a Task, or reuses it.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### calibration show

Shows a calibration Task, or a strategy's latest, and the Portfolio input it published.

- Optional `--package`, `--task`.

### data-update confirm

Approves a proposed data change by plan hash, admitting its Task; `run` then applies it.

- Required `--plan`.
- Optional `--later`, `--person-said`.

### data-update plan

Plans a data update: due source checks, Data and Feature upkeep, any membership change; fetches nothing.

- Optional `--recovery-task-hash`, `--recovery-task-id`.

### data-update run

Runs a planned data update as a Task, within the workspace's network access.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### data-update show

Shows the workspace's data state and the latest data update Task, or the one named.

- Optional `--task`.

### direction keep

Keeps the person's own words on how research should go from now on, which every later research is handed as it opens; it grants nothing and starts nothing.

- Required `--said`.

### direction list

Lists what the person said of how research should go, in their own words: the directions that stand, the newest first, and those they took back.

This command has no command-specific arguments.

### direction take-back

Takes back a direction of the person's, by their own words: no later research is handed it, and it stays in the record.

- Required `--direction`, `--said`.

### experience about

Corrects what a recorded lesson is about, so that later work on the same finds it: the list given takes the place of the one it has.

- Required `--about`, `--lesson`.

### experience brief

Reads what to know before new work on a goal within a token budget at the chosen time, with current decisions and lessons ahead of saved reviews and the goal's own reviews ahead of reviews from goals of the same kind in the workspace.

- Required `--goal`.
- Optional `--budget`, `--known-at`.

### experience class

Reads every trial of a trial's class, across goals, workspaces and agents, as known at a time: each member and its measures, each metric's spread and the search's size.

- Required `--of-trial`.
- Optional `--known-at`, `--width`.

### experience list

Reads saved reviews alongside recorded trials, measures, conclusions and lessons.

- Optional `--hypothesis`, `--method`, `--from-workspace`, `--goal`, `--limit`.

### experience recall

Recalls the experiences best by relevance to a query, recency and importance in a workspace, as known at a time, each with its text, its trials' classes and any cited fact that no longer stands; until the retrieval models are installed, from its full-text half alone, naming the missing vector half and its install.

- Required `--query`.
- Optional `--known-at`, `--limit`, `--from-workspace`.

### experience record

Records a review's note on an ended trial or Task, or on a goal, with its verdict; the Host renders the note into an experience, and each of its lessons stands by itself.

- Required `--file`, `--reviews`, `--verdict`.

### experience research

Reads a goal's research whole, as known at a time: its question, what it taught, and each strategy file or study tried for it, in order, with what it came to and the mark it had to pass; without a goal, the tries made for none.

- Optional `--known-at`, `--goal`.

### experience sql

Answers one read-only SELECT, as `data ask` does, over the history's views and the market's.

- Required `--statement`.

### experience weigh

Records what a later work or lesson found of an earlier lesson: that it says the same or stands apart after all, or that what it says holds or fails there, and why, which counts once that work has ended and only from a session of that work.

- Required `--by`, `--found`, `--lesson`, `--why`.

### history list

Lists past studies, installed results, updates and CRO reviews, a page at a time.

- Optional `--as-of`, `--cursor`, `--entry`, `--kind`, `--limit`, `--binding`, `--input`, `--package`.

### input confirm

Confirms a planned research input capture, which seals a new input version as a Task.

- Required `--plan`.
- Optional `--person-said`, `--recovery-task-hash`, `--recovery-task-id`.

### input list

Lists each research input and its versions, naming any that cannot be read.

This command has no command-specific arguments.

### input plan

Plans sealing a new version of a research input from the local sources; no network.

- Required `<input>`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### input show

Shows an input capture Task and the input version it published.

- Required `--task`.

### issue confirm

Records a data issue's option; for a company the book holds, on a person's yes or grant.

- Required `<case>`, `--evidence-hash`, `--option-hash`, `--option`.
- Optional `--grant`, `--person-said`.

### issue delegate

Grants automation the right to confirm one option for a preparation blocked on data review.

- Required `<case>`, `--evidence-hash`, `--option-hash`, `--option`, `--task`.
- Optional `--person-said`.

### issue list

Lists data issues with evidence, options, decisions and grants by page or exact case.

- Optional `--case`, `--cursor`, `--limit`.

### issue preview

Previews one data-issue option's consequences; nothing is applied.

- Required `<case>`, `--evidence-hash`, `--option-hash`, `--option`.

### issue reopen

Takes back a person's decision to set a company aside for its price.

- Required `<data-issue-symbol>`.
- Optional `--data-issue-quarantine-hash`, `--person-said`.

### issue revoke

Revokes a data-issue grant by its hash.

- Required `--grant`.
- Optional `--person-said`.

### portfolio-update plan

Plans a Portfolio update that settles observed sessions for an installed package; fits nothing.

- Required `--package`.
- Optional `--through`, `--prepared-input`, `--recovery-task-hash`, `--recovery-task-id`.

### portfolio-update run

Runs a planned Portfolio update as a Task, or reuses the identical published one.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### portfolio-update show

Shows a Portfolio update Task, or a strategy's latest, with the book it published.

- Optional `--package`, `--task`.

### preparation confirm

Starts a planned workspace preparation: the CLI starts one under the workspace's first-use goal, or resumes one under a person's grant.

- Required `--plan`.
- Optional `--grant`, `--person-said`, `--recovery-task-hash`, `--recovery-task-id`.

### preparation plan

Plans first-use workspace preparation, or recovery of a stopped one; acquires nothing.

- Optional `--recovery-task-hash`, `--recovery-task-id`.

### preparation preview

Shows what a running preparation has so far: its universe, then a preliminary market view over the listings loaded; never an input.

- Optional `--task`.

### preparation show

Shows the latest preparation Task, or the one named, and the inputs it published.

- Optional `--task`.

### record judge

Records the person's word on a finished research, factor test or backtest, that it is adopted, to be redone or dropped; it changes no result, starts nothing and is told to their agent.

- Required `<id>`, `--word`.
- Optional `--person-said`, `--replaces`, `--said`.

### record list

Lists everything done in the workspace, the last moved first and a page at a time: each entry's id and title, what was asked, what it came to, what it taught, how it stands and how many files it tried.

- Optional `--cursor`, `--limit`, `--kind`, `--state`, `--words`.
  - `--cursor` — Where a list reads on: the `next_cursor` its previous page answered.
  - `--limit` — How many entries one page reads, 1 to 50. from 1 to 50
  - `--kind` — Only the entries of this kind. one of research, backtest, factor, day
  - `--state` — Only the entries that stand so; `open` is a goal nobody closed and nothing works on, and `reading` one of an earlier release whose end the Host has not read yet. one of running, open, reading, finished, stopped, dropped, unreadable
  - `--words` — Only the entries whose id, title, question, conclusion or lesson holds each of these words.

- Use it — Find saved research entries before opening a specific record.
- Other cases — Use record show when you already have a record ID.
- Next — Pass a listed ID to record show.

<details>
<summary>中文说明</summary>

- 适用情形 — 在打开具体记录前，先检索已保存的研究条目。
- 其他情形 — 若已掌握记录 ID，请用 record show。
- 后续步骤 — 将列表中的 ID 交给 record show。

</details>

**Example / 示例**

```sh
alphalattice record list
```

**Answer excerpt / 结果节选**

```json
{
  "entries.0.title": "Compare two sample shares",
  "status": "RECORD",
  "total": 1
}
```

### record show

Shows one entry whole by its id, or the id's last eight characters: what it rests on, what was not done, what it taught, what comes next, and where it stopped with the request that goes on; with --export, its report as one page too.

- Required `<id>`.
- Optional `--export`.
  - `--export` — Whether the entry's report is composed too, and kept as one page in the workspace's `output` folder.
  - `<id>` — An entry's id, as `record list` gives it, or the id's last eight characters.

- Use it — Open one saved record by its ID.
- Other cases — Use record list when you need to find its ID.
- Next — Follow the related records the answer names.

<details>
<summary>中文说明</summary>

- 适用情形 — 按 ID 查看一条已保存的记录。
- 其他情形 — 若需查找该记录的 ID，请用 record list。
- 后续步骤 — 按返回结果提供的链接查看相关记录。

</details>

**Example / 示例**

```sh
alphalattice record show 00000102
```

**Answer excerpt / 结果节选**

```json
{
  "state": "running",
  "status": "RECORD_ENTRY",
  "title": "Compare two sample shares"
}
```

### research-update plan

Plans the stages a running strategy needs through the latest completed session or the close before the trade date given by --date, with --package to name one of several strategies.

- Optional `--through`, `--date`, `--recovery-task-hash`, `--recovery-task-id`, `--package`.

### research-update run

Runs a planned research update as one Task, or reuses the identical completed one.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### research-update show

Shows a research update Task, or a strategy's latest, with the book it published.

- Optional `--package`, `--task`.

### score plan

Plans scoring of a package's models for a formation session; nothing is scored yet.

- Required `--package`.
- Optional `--component`, `--session`, `--recovery-task-hash`, `--recovery-task-id`.

### score run

Runs a planned scoring as a Task, or reuses the identical published score.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

### score show

Shows a scoring Task, or a strategy's latest, and the score snapshot it published.

- Optional `--package`, `--task`.

## The workspace's care

### backup list

Lists the kept backup generations and the backup root; makes none.

This command has no command-specific arguments.

### backup run

Backs up what the workspace cannot rebuild, outside it, keeping the newest generations.

- Optional `--keep`.

### cpu-budget set

Sets the CPU budget (auto or a core count) or how many Tasks may wait.

- Optional `--cores`, `--running`, `--queue`.

### cpu-budget show

Shows the CPU budget, the machine's load and how many Tasks may wait.

This command has no command-specific arguments.

### host stop

Stops this workspace's Host at safe points and retains Tasks for resumption.

This command has no command-specific arguments.

### incident list

Lists the supervisor's incident records, open first, with what was done about each.

This command has no command-specific arguments.

### incident remediate

Performs one remedy the Host offers for an open incident: cancel, recover or re-plan.

- Required `<incident>`, `--remedy`, `--task`.
- Optional `--expected`.

### network set

Turns this workspace's network access on or off.

- Required `--enabled`.
- Optional `--person-said`.

### network show

Shows whether this workspace may reach the network and what decided it.

This command has no command-specific arguments.

### storage cap

Shows the operator storage cap, its automatic estimate and free disk.

This command has no command-specific arguments.

### storage confirm

Applies a storage plan: deletes the Panel chunks, missing workspace or source's rows it names.

- Required `--plan`.
- Optional `--person-said`, `--source`.

### storage pin

Refuses: a research input takes no pin and the retrieval store keeps no evidence index.

- Required `--binding`, `--pinned`.
- Optional `--person-said`.

### storage plan

Plans a storage clean-up of Panel chunks, one of each missing workspace, or a source's rows, to confirm.

- Optional `--source`.

### storage rebuild

Deprecated: refuses; the retrieval store keeps no evidence index.

- Required `--index`.

### storage set

Sets the workspace storage cap to auto or a positive whole byte count; preserves retained work.

- Required `--cap-bytes`.

### storage show

Shows storage use, evidence bytes, pending clean-up and missing workspaces.

This command has no command-specific arguments.

### upgrade acknowledge

Records the installed identities you saw on the upgrade overview, by their set hash.

- Required `<upgrade-set>`.

### upgrade show

Shows what the installed upgrade changed: saved studies, reviews and waiting Tasks.

This command has no command-specific arguments.

### usage-reading set

Turns reading the bound agent Sessions' usage on or off for this workspace.

- Required `--enabled`.
- Optional `--person-said`.

### usage-reading show

Shows whether the Host may receive and read native agent telemetry, and what it keeps.

This command has no command-specific arguments.

## The CLI itself

### event declare

Records an event this client declares about its own work in the activity feed.

- Required `--file`.

### operation list

Lists every operation with its required and allowed fields, and the request schema.

- Optional `--schema-operation`, `--package`.
