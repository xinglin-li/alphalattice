<!-- Generated from the CLI parser and the command registry. -->
# Command reference

Use each command with the `alphalattice` prefix. The
[CLI guide](cli.md) covers common options and saved answers. Run the command
with `--help` for argument types and limits.

No command here places a trade: the positions they give are research.

Example answers show selected fields from one offline workspace with synthetic inputs.

## Find a command

- Inspect, query and export market data — [data show](#data-show) → [data ask](#data-ask) → [data take](#data-take)
- Examine prices, relationships and possible outcomes — [analyze look](#analyze-look) → [analyze compare](#analyze-compare) → [analyze relate](#analyze-relate) → [analyze foretell](#analyze-foretell) → [analyze table](#analyze-table)
- Write, judge and watch a strategy — [strategy new](#strategy-new) → [strategy check](#strategy-check) → [strategy judge](#strategy-judge) → [strategy watch](#strategy-watch)
- Read a book’s risk — [portfolio risk](#portfolio-risk)
- Find a saved research record — [record list](#record-list) → [record show](#record-show)
- Check the active workspace — [workspace show](#workspace-show)

## Global options

- `-h`, `--help` — show this help message and exit
- `--workspace` — The workspace's folder; left out, the one this agent session is bound to (`session bind`).
- `--data-root` — The data root's folder for this command and the Host it starts; left out, ALPHALATTICE_DATA_ROOT, else the application data folder.
- `--view` — Read a bounded summary with pointers to the complete answer.
- `--request-timeout`
- `--goal` — The goal ID on a goal command, or the goal this request works for where no agent session has taken one.
- `--lang` — The language of an answer's detail; codes and next actions stay English.

## Shared options

Each command lists the shared options it accepts.

- `--basis` — The positions a book's update published them on.
- `--chance` — The chance, from 0 to 1, that a strategy beats holding its list after costs, or that a model's scores rank what follows. (from 0 to 1)
- `--change` — The one thing changed from that try: what it is now and what it was before, in the language of the person's sentence; two versions of a research never share one.
- `--changed-from` — Use the earlier try ID, or a strategy file name for the bytes it holds now.
- `--choices` — With --from: a YAML or JSON file of the open choices the next request leaves.
- `--citation-entity` — The entity whose citation to open.
- `--citation-page` — Which page of the cited source to read, from 1. (from 1 to 100000)
- `--citation-unit` — The Evidence unit the citation belongs to.
- `--considered` — What was considered and not run, up to five ideas, each with why; an empty list says that nothing was. A list: JSON, or @<file>.
- `--cursor` — Where a list reads on: the `next_cursor` its previous page answered.
- `--detail` — Which detail of the packet to read: `litigation_inventory`, `session_windows`, `topic_coverage` or `time_view`; `EVIDENCE_CRO` also takes `time_view` for the published reading.
- `--evidence-hash` — required unless --from supplies it; The evidence the issue was shown with; an issue that moved is refused.
- `--expected` — The Task's version as last read; a Task that moved since refuses the request.
- `--from-workspace` — Only trials from this workspace ID.
- `--handoff` — The research handoff a book comes from.
- `--hypothesis` — A stated hypothesis ID to test or select in a read.
- `--idea` — The idea a new file tries, in one sentence in the language of the person's own; written down before its first day.
- `--known-at` — Read the class as the history knew it at this ISO-8601 time with its offset; now when absent.
- `--label` — A few words that name this version by what sets it apart, in the language of the person's sentence; two versions never share one.
- `--lesson` — required unless --from supplies it; The earlier lesson, by its id, as an opening or a recorded review gives it.
- `--lifecycle` — A component's model lifecycle: `LIGHT`, the default, or `FULL` by name. (one of LIGHT, FULL)
- `--list-next` — Show the next requests as commands, each listed item's too, as the answer's data in its one envelope; compact, a page at a time (next_left names the next page's --next-from).
- `--new-research` — Only on the person's yes to separate new research: serve or open a first use even where the project's first use is complete (its daily road is offered otherwise).
- `--next-from` — With --list-next: list from the Nth entry, commands then templates.
- `--option` — required unless --from supplies it; The option chosen for the data issue, one of those it offered.
- `--option-hash` — required unless --from supplies it; The chosen option's hash as offered; a changed option is refused.
- `--part` — Which part of an answer delivered in parts to read, from 1. (from 1 to 100000)
- `--question-code` — With --person-said: the registered question's code; the Host takes its words.
- `--question-id` — With --person-said: the id of the question the Host offered (a road's, or a registered question's).
- `--read-at` — When the review's dossier was read, as its bundle or first part sealed it.
- `--recovery-task-hash` — The exact stopped Task version named by `recovery_task_id`.
- `--recovery-task-id` — The stopped Task whose owner replan this existing planner/admission continues.
- `--repeat` — With --person-said: the person's next yes to a decision already made, by the nonce its refusal named.
- `--review` — A published CRO review, by its hash.
- `--road-id` — An approved road, as its approval answered it.
- `--road-inputs` — The road's inputs as a JSON object, inline or `@` and a file; a name the road does not declare is refused.
- `--search-overrun-reason` — Why this goal's search needs one more version beyond its declared limit.
- `--session-id` — An agent session: a Task listing shows the Tasks it submitted, 50 to a page, and a goal listing the goals whose record names it.
- `--since` — The day to count from, at its close (YYYY-MM-DD).
- `--source` — A data source of the workspace's own, by its name: plan the deletion of every row it brought, in place of the clean-up, or confirm that plan.
- `--through` — The last session the update observes, as YYYY-MM-DD.
- `--tried-in-scripts` — How many versions your scripts compared before this file was chosen, 0 where they chose nothing. (from 0 to 1000000)
- `--tryout-ranking` — The five-minute trial's exact illustrative ranking, as filled by its offered request.
- `--unit` — One Evidence unit, by its id (u01, u02 ...).
- `--until-offered` — A request the caller waits for its Task to offer: a waiting STATUS answers as soon as it is offered, and WAKE_REGISTER also wakes once at its first offer. (one of strategy_controls)
- `--update-publication` — The Portfolio update's publication a book comes from.
- `--vary` — A line at the top of the one strategy named, and the values to try in it: `names=10,20,30`.
- `--view-entity-id` — Only this entity's Evidence.
- `--view-topic` — Only this topic's Evidence.
- `--wait` — Follow a Task or trial to its end.
- `--wait-seconds` — How long a read may wait for what it reads to move on (a Task's status, a goal's narrative, a committee floor addressing its member); at most 20 seconds. (above 0 to 20)

## All commands

## Start and follow the work

### activity list

Reads one page of the activity feed, with the state of any watched Tasks.

- Optional `--after`, `--limit`, `--watch`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### activity notify

Asks the Host to queue one line to a Codex thread, naming the exact read, when the Task ends, needs a decision, is deferred or first offers the awaited request; returns at once, the wake held in the Task's journal across turns and restarts.

- Required `--task`, `--read`, `--thread`.
- Optional `--until-offered`, `--wake-codex-path`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### activity recent

Shows what has been done here lately, by whom and for which piece of work.

Lists the newest requests grouped by agent session and goal, each with its read.

- Optional `--limit`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice activity recent --limit=20
```

### activity refusals

Counts refusals over the last days (30 by default), most frequent first.

- Optional `--days`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### activity wait

Waits until a running piece of work ends or needs an answer, then returns at once.

Wait, with no timer, for a Task or a goal's work to end or need you.

- `--output` — Save the full answer.
- `--task` — The Task to wait for.
- `--goal` — The goal whose next Task end to wait for.
- `--max-wait` — The only timer, in seconds, at most an hour (3600); omitted, it is the hour.
- `--notify` — With --task: register the Task's wake with the Host for this Codex thread (CODEX_THREAD_ID) and return at once; the Host queues one line when the Task ends, needs a decision or is deferred.
- `--each-stage` — With --task: also return as the Task verifies each stage (STAGE_VERIFIED), a coverage run's unit among them.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.

- Next — Read the work with `task show`.

**Example**

```sh
alphalattice activity wait --task=01a2bfb2-020
```

### data ask

Answers a question put to the prices, companies, lists and filings kept here, written as one SQL query.

Answers one read-only SELECT over the views `data show` lists, at most 1,000 rows; a statement it refuses is told what to change.

- Required `<id>`.
  - `<id>` — One DuckDB SELECT over `price` (symbol, sector, day, open, high, low, close, volume, dividend, total_return: that day's), `company` (symbol, former_symbols, name, sector, first_day, last_day), `member` (list, symbol, since, until), `figure` (symbol, figure, value, until) and `filing` (symbol, form, public_day, title), both with period_end, `factor` (symbol, day, a column a factor) and more.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Use it — Ask prices, factor values, companies, lists and filings in one read-only SQL query, with a bounded result.
- Other cases — `data take` for more than 1,000 rows or a file.

**Example**

```sh
alphalattice data ask 'SELECT symbol, count(*) AS sessions FROM price GROUP BY symbol ORDER BY symbol'
```

**Answer excerpt**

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

Brings in the prices of up to 20 companies or funds that are on none of the lists kept here, and what the companies have reported.

Brings the daily prices, splits and dividends of up to 20 companies no index list here holds, by symbol or name, from Yahoo, and each company's list of filings and dated figures from the SEC; naming them is the yes, unless the person has the network off; what is held already is not asked for again.

- Required `<name>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Next — Ask about them with `analyze look` or `data ask`.

**Example**

```sh
alphalattice data fetch RKLB SPY
```

### data show

Lists what data are kept here and can be asked about: each table, its columns, the days it covers and its size.

Lists what a question to the data may read: the prices, companies, index lists and filings here, each view with a line for every column, its span, how many rows it holds and questions already put to it; and the history's views.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Use it — See which market views and columns the workspace offers.
- Next — Put a question with `data ask`.

**Example**

```sh
alphalattice data show
```

**Answer excerpt**

```json
{
  "market.price.columns.close": "The last price of the market day, in the given quote unit. Share prices are split-adjusted before dividends.",
  "market.price.columns.day": "The trading day.",
  "market.price.columns.symbol": "The symbol the share trades under today, or last did, for all its days. Where another company has it now, the earlier one is named by it and its number, as SGEN.US8125781026."
}
```

### data take

Writes the prices of the companies named, or a whole table of what is kept here, to a CSV or Parquet file.

Writes a whole table of prices, companies, lists or filings to one CSV file, or Parquet with `--as parquet`: one SELECT's, or that of `--names` or `--list` with the fields and days given.

- Optional `<id>`, `--as`.
- `--fields`, `--first-day`, `--last-day`. Use these only with company names or a list.
- `<statement>`, `--names`, `--list`. Supply exactly one input: a SELECT, company names, or a list.
  - `<id>` — One DuckDB SELECT over `price` (symbol, sector, day, open, high, low, close, volume, dividend, total_return: that day's), `company` (symbol, former_symbols, name, sector, first_day, last_day), `member` (list, symbol, since, until), `figure` (symbol, figure, value, until) and `filing` (symbol, form, public_day, title), both with period_end, `factor` (symbol, day, a column a factor) and more.
  - `--first-day` — The span's first day, as YYYY-MM-DD.
  - `--last-day` — The span's last day, as YYYY-MM-DD; for a strategy's days, at the latest a year before the last session held.
  - `--fields` — The table's columns, with commas between, of `price` and `company` as `data show` lists them; every number of a day when absent.
  - `--as` — `csv`, which any Python and any spreadsheet opens, when absent; or `parquet`. one of csv, parquet
  - `--list` — The companies of the table by their index list as it is today: SP500, NASDAQ100, DJIA.
  - `--names` — The companies, with commas between: for a table, symbols, or names as `data show` spells them (`NVDA, Coca-Cola`); for a preparation, 30 tickers or more of one other market (`0700.HK`).

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Use it — Write a market-data query result to CSV or Parquet.
- Other cases — `data ask` to read a few rows here.

**Example**

```sh
alphalattice data take "SELECT symbol, day, close FROM price WHERE symbol = 'EXA' ORDER BY day LIMIT 3"
```

**Answer excerpt**

```json
{
  "first_day": "2023-06-16",
  "last_day": "2023-06-21",
  "rows": 3
}
```

### decision answer

Records what the person answered to a question that was waiting for them.

Records the person's answer to a question an agent asked or to a pending plugin activation; an agent that relays it gives the person's own words in `--person-said`.

- Required `--answer`, `--decision`.
- Optional `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `decision list` for the questions that wait.

**Example**

```sh
alphalattice decision answer --decision=01a2bfb2-020 \
  '--answer=<approve or decline or another choice it offers, as they said>' \
  '--person-said=<their words>' '--asked=<the question as that decision puts it>'
```

### decision list

Lists every question that waits for the person's answer.

Lists everything waiting on a person, each with the request that takes it.

- Optional `--decision`, `--wait-seconds`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Next — Ask the person, then `decision answer`.

**Example**

```sh
alphalattice decision list
```

### decision wait

Waits up to two minutes for the person's answer to a question.

Wait at most two minutes for the person's answer to one question you asked, given on the open Workbench or relayed; it returns at the answer.

- `--output` — Save the full answer.
- `--decision` — The question's ID.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.

**Example**

```sh
alphalattice decision wait --decision=01a2bfb2-020
```

### first-use prepare

Takes a person's first request to its positions: brings in the data, then, once they have said yes, builds and starts a strategy for the date they named.

Open the first use from the person's sentence and named date and, under its delegation, prepare its data and, given --dir, build the strategy, run and activate its book, follow the date's update and prepare the review into it, following each Task to its end; the answer echoes the date's sessions and lays out the whole first use. The first stop is the answer.

- `--output` — Save the full answer.
- `--sentence` — The person's exact sentence, never translated or reworded: the first use's objective, whose language their report is in. The same sentence and date again reuse its goal.
- `--date` — The date the sentence names for the positions (YYYY-MM-DD), as you read it; they are entered on the first session on or after it, decided at the close before.
- `--list` — Name it only where the person does: a new first use starts on the Nasdaq-100, with a strategy file they can read. `large` is for who asks for the S&P 500, the large list or the trained models. One taken up again keeps its own list.
- `--dir` — A new/empty folder, or this review's own output: the review of the date's positions is prepared into it, one Analyst bundle per subfolder, after the whole road runs. Without it the road continues and prepares the review in output/first-use/review.
- `--package` — The installed package the road books and activates, as its wake's rerun names it; with several installed and none named, the road takes the first the build lists.
- `--update` — The date's update Task the activation admitted: go on from its end.
- `--as-of` — The time Evidence is prepared as of, in ISO 8601.
- `--preparation` — The Evidence preparation's binding, by its hash.
- `--max-wait` — The only timer, in seconds, at most an hour (3600); omitted, it is the hour.
- `--notify` — At the first running Task, register its wake with the Host for this Codex thread (CODEX_THREAD_ID) and return; the wake names this command to run again, which reuses each finished step.
- [Shared options](#shared-options) — `--new-research`.

- Other cases — `analyze look` for a question about one company; it needs none of this.
- Next — Ask the person its one question, then run the step it offers.

**Example**

```sh
alphalattice first-use prepare '--sentence=<their request, in their own words>' --date=2026-12-30
```

### goal abandon

Closes a piece of work that will not be finished, and keeps the reason.

Closes an open goal as abandoned, recording why.

- Required `--reason`.
- Optional `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `goal submit` for work that is done.

**Example**

```sh
alphalattice goal abandon '--reason=<their own reason>' 01a2bfb2-020
```

### goal attach

Attaches an exact read to the goal as evidence under a stage.

- Required `--reason`, `--file`.
- Optional `--revision`, `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### goal continue

Returns the draft that continues a study linked to the goal; plans and runs nothing.

- Required `--revision`, `--task`.
- Optional `--binding`, `--input`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--save-declaration` — Write the answer's editable declaration to this file, to edit and plan.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### goal export

Writes the whole record of a piece of work to a file.

Exports a goal's verified record, with the book deliveries it names, as JSON, YAML or HTML.

- Optional `--revision`, `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--save-declaration` — Write the answer's editable declaration to this file, to edit and plan.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice goal export 01a2bfb2-020
```

### goal list

Lists the pieces of work begun here, the newest first.

Lists goals newest first, a page at a time, or those of one agent session.

- Optional `--session-id`, `--cursor`, `--limit`, `--page-size`, `--page-token`, `--task`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `record list` for what each came to.

**Example**

```sh
alphalattice goal list --page-size=10
```

### goal narrative

Shows a goal's saved revision as recorded, without re-verifying its evidence.

- Optional `--revision`, `<id>`, `--seen`, `--wait-seconds`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### goal note

Writes a decision, a conclusion or an open question into the record of the work under way.

Records a decision, conclusion or open hypothesis in the goal's record.

- Required `--reason`, `--file`.
- Optional `--revision`, `<id>`, `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice goal note '--reason=<why this is noted>' --file=goal-statement.json 01a2bfb2-020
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

### goal open

Begins a piece of work with its question and what will count as answered, so all that follows is kept under it.

Opens a goal from its declaration and binds this agent session to it; the Host mints a new goal's id, and a goal_id opens only an existing goal.

- Required `--file`.
- Optional `--reason`, `--from-step`, `<id>`, `--opening-asks`, `--sentence`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `goal take` to go on with work that is there.
- Next — When it is answered, `goal submit`.

**Example**

```sh
alphalattice goal open '--sentence=<their words>' --file=goal-declaration.json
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

### goal profile

Reads recorded stage times and coverage for a goal.

- Optional `--revision`, `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### goal reference

Verifies one named reference of an exact saved goal revision at its owner.

- Required `--revision`, `--reference`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### goal revise

Revises an open goal's declaration with a reason; a changed objective marks earlier evidence post hoc.

- Required `--reason`, `--file`.
- Optional `--revision`, `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### goal schema

Prints the goal declaration, reference, note and submission schemas, with a starter declaration.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--save-declaration` — Write the answer's editable declaration to this file, to edit and plan.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### goal show

Shows a piece of work: its question, what has been done, what is left and whether its results still stand.

Shows a goal's latest or a chosen revision, re-verifying every reference at its owner.

- Optional `--revision`, `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--save-declaration` — Write the answer's editable declaration to this file, to edit and plan.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice goal show 01a2bfb2-020
```

### goal submit

Finishes a piece of work with its answer and report, or says what is still missing.

Submits the completion document; the Host seals the goal complete or lists what is missing.

- Required `--file`.
- Optional `--revision`, `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `goal abandon` for work that is given up.

**Example**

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

Goes on with work begun in another app or an earlier conversation: says what is done, what failed and what is left; with no id, lists the work there is.

Goes on with a research begun in another app or an earlier conversation: with no id, lists the works that can be gone on with; with an id, or its last eight characters, binds this agent session to it and says what is done, what failed and what is left.

- Optional `--goal`, `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `goal open` for new work.

**Example**

```sh
alphalattice goal take 01a2bfb2-020
```

### recovery list

Reads every unfinished Task: liveness, stages, kept work, incidents and permitted recovery.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### recovery run

Takes up again a piece of work that stopped, from where its results still hold.

Resumes a Task that needs recovery, or retries a blocked study whose artifact was repaired.

- Required `<id>`.
- Optional `--expected`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `recovery show` first, to see whether it may go on.

**Example**

```sh
alphalattice recovery run 01a2bfb2-020
```

### recovery show

Says why a piece of work stopped, what of it still holds and how it may go on.

Shows what stopped a Task, what stays verified and what recovery its owner permits.

- Required `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Next — Go on with `recovery run`.

**Example**

```sh
alphalattice recovery show 01a2bfb2-020
```

### reflection read

Reads the recorded digest of one closed question.

- Supply one set of arguments (`--goal`) or (`--road-id`) or (`--task`).

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### road cancel

Ends a road CANCELLED and asks its running step's Task to stop at its safe point; finished steps stay for a later road.

- Required `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### road propose

Shows a registered road for these inputs: its steps, their kinds and operations, and its id when it is already approved; given a bundle folder, the road whose briefs named it and the answers that road still awaits.

- Required `<id>`.
- Optional `--dir`, `--road-inputs`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### road run

Approves or joins a road and walks it on the Host; answers at its next checkpoint (JUDGEMENT, PERSON_DECISION, REFUSED, ENDED), past the one --road-checkpoint names when no decision is sent, or STILL_RUNNING at --max-wait.

- Optional `--road`, `--road-checkpoint`, `--road-decision`, `--road-id`, `--road-inputs`, `--wait-seconds`, `--thread`.

- `--notify` — Register the road's wake with the Host for this Codex thread (CODEX_THREAD_ID) and return at once; the Host queues one line when the road reaches its next checkpoint.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### session bind

Ask the workspace Host to bind this agent session in its exact project: its commands and its own specialists' may then leave --workspace out. Hook trust and prospective child observation are checked separately.

- `--output` — Save the full answer.
- `--usage` — off: neither receive nor read native telemetry for this Session's usage.

### session exporters

Print native agent exporter settings for the served Host; only on the person's yes, write Claude Code's project settings. Codex's user config is printed.

- `--output` — Save the full answer.
- `--configure-claude` — Only on the person's yes: merge the exporter environment into the project's .claude/settings.local.json. Without this flag, print both agents' settings only.

### session unbind

Remove this project's binding: the bound session's own, or the person's from their own shell, outside any agent session. The research is unchanged.

- `--output` — Save the full answer.

### session usage

Reads the bound conversations' numerical native telemetry from the catalog; nothing else runs, and reading off reads nothing.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### task cancel

Asks a running piece of work to stop.

Requests cancellation of a Task, optionally against the Task version you read.

- Required `<id>`.
- Optional `--expected`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Next — Confirm it with `task show`.

**Example**

```sh
alphalattice task cancel 01a2bfb2-020
```

### task list

Lists the work that is running, waiting or ended here, with how each stands.

Lists the workspace's Tasks with their states, or one agent session's, a page at a time.

- Optional `--session-id`, `--cursor`, `--limit`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `record list` for what finished work found.

**Example**

```sh
alphalattice task list --limit=20
```

### task show

Shows how far one piece of work is, how long it has taken, and why it stopped if it did.

Shows one Task's state, stages, timing and incident; may wait for it to move on.

- Required `<id>`.
- Optional `--until-offered`, `--section`, `--wait-seconds`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `activity wait` to be told when it ends.

**Example**

```sh
alphalattice task show 01a2bfb2-020
```

### tryout run

Shows what AlphaLattice does in about five minutes, in a folder of its own.

Open or resume a five-minute trial in its own workspace.

- `--output` — Save the full answer.
- `--sentence` — The person's trial request.

- Other cases — `first-use prepare` for positions to work with.

**Example**

```sh
alphalattice tryout run '--sentence=<their request, in their own words>'
```

### workbench link

Gives a fresh link that opens the Workbench once.

Get a fresh single-use link from the serving Host.

- `--output` — Save the full answer.

- Next — Open it for the person in the app's own browser.

**Example**

```sh
alphalattice workbench link
```

### workbench open

Brings a result up on the Workbench page the person has open.

Show the person a record on their open Workbench page, by its ID or a strategy's name; where they are busy there, the page offers it.

- `--output` — Save the full answer.
- `<record>` — A work, try, Task or strategy, by its ID or name.
- `--company` — The ticker of a company the strategy holds.

- Other cases — `workbench link` where no page is open.

**Example**

```sh
alphalattice workbench open 01a2bfb2-020
```

### workbench show

Says what the person is looking at in the Workbench, for when they say "this one".

What the person has open in the Workbench, in words and by ID: read it first when they say it, this or these two and name nothing.

- `--output` — Save the full answer.

**Example**

```sh
alphalattice workbench show
```

### workspace show

Shows where everything stands: the data, the work done and running, and what may be done next.

Shows the workspace's inputs, recent studies and Tasks, data state, and next steps.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Use it — Confirm the workspace and see what it holds before starting research.

**Example**

```sh
alphalattice workspace show
```

**Answer excerpt**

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

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### curation show

Shows a completed Factor study's curation choices and what a decision must name.

- Required `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### curation submit

Records a Factor study's curation decision: which factors go on, and why; no Task.

- Required `--file`, `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### declaration convert

Converts a declaration between JSON and YAML; admits no plan or Task.

- Required `--file`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--save-declaration` — Write the answer's editable declaration to this file, to edit and plan.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### feature activate

Activates a reviewed formula factor into the workspace's daily feature catalog.

- Required `<id>`, `--plan`.
- Optional `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

### feature controls

Shows the formula language, admitted recipes and an editable feature declaration for an input.

- Required `--binding`.
- Optional `--plan`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--save-declaration` — Write the answer's editable declaration to this file, to edit and plan.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### feature deactivate

Removes an activated formula factor from the workspace's daily feature catalog.

- Required `<id>`.
- Optional `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

### feature list

Lists the factors added here, whether each is in use and how its last test went.

Lists the formula factors the workspace's plans declare, with activation and latest trial.

- Optional `--page`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice feature list
```

### feature plan

Plans a feature change from its declaration and saves the plan; nothing is built.

- Required `--file`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--save-declaration` — Write the answer's editable declaration to this file, to edit and plan.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### feature review

Shows a formula factor's review packet: contract, trials, build coverage and activation.

- Required `<id>`, `--plan`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### feature run

Builds a planned feature's raw or preprocessed values as a Task.

- Required `--plan`.
- Optional `--output-dir`, `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### feature show

Shows a feature build Task: its verified columns, counts and what they can feed.

- Required `--task`.

Shows a saved feature plan: its changes, work and next requests.

- Required `--plan`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--save-declaration` — Write the answer's editable declaration to this file, to edit and plan.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### foundation draft

Drafts the Alpha declaration that builds on a sealed Foundation.

- Required `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--save-declaration` — Write the answer's editable declaration to this file, to edit and plan.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### foundation export

Exports a sealed Foundation admission as JSON.

- Required `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### foundation list

Lists Foundation admissions with each current, historical or refused read.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### foundation preview

Previews the Foundation a curated Factor study would seal; nothing is sealed.

- Required `--receipt`, `--binding`, `--input`, `--task`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### foundation seal

Seals the Foundation admission just previewed, named by its admission hash.

- Required `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### foundation show

Shows one sealed Foundation by its admission hash, read from its recorded graph.

- Required `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### foundation summary

Reads one sealed admission's label metadata without verifying its source graph.

- Required `--admission`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### handoff preview

Previews the Alpha declaration built on a curated Factor decision; nothing is planned or run.

- Required `--receipt`, `--task`.
- Optional `--file`, `--binding`, `--input`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--save-declaration` — Write the answer's editable declaration to this file, to edit and plan.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### model activate

Activates a reviewed Alpha model for this workspace's research.

- Required `<id>`.
- Optional `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

### model check

Tries a model file on a few made-up days and says whether it runs, or what is wrong and how to mend it.

Run a model's file on a few made-up days in its own guarded process, or an installed model's contract: it passes, or what is wrong is named with what to change.

- `--output` — Save the full answer.
- `<name>` — The model: its file's name in the workspace's models/, without .py, or an installed model's id.

- Next — Judge it with `strategy judge`.

**Example**

```sh
alphalattice model check calm-ranker
```

### model deactivate

Removes an activated Alpha model from this workspace's catalog.

- Required `<id>`.
- Optional `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

### model judge

Judges a checked strategy or model file, or up to thirty versions of a strategy as one set; a bare repeat reads the latest scorecard, or goes on after a stop or with a month of new days.

- `<name>` — required unless --from supplies it; The file to judge: its name in the workspace's folder of its kind, without .py.
- `--sentence` — The person's own sentence that asked for the work, as they typed it; never your wording.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--changed-from`, `--search-overrun-reason`, `--chance`, `--change`, `--considered`, `--idea`, `--label`, `--vary`, `--tried-in-scripts`, `--choices`, `--wait`, `--list-next`, `--next-from`.

### model list

Lists the models that score stocks here, those that ship and those added.

Lists installed and extension Alpha models, each with its review packet.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice model list
```

### model new

Writes a new model file that already runs, to be changed into the model that is wanted.

Write a model's file that runs as it stands into the workspace's models folder; the author then writes how it scores each name on a day.

- `--output` — Save the full answer.
- `<name>` — The model: its file's name in the workspace's models/, without .py.
- `--like` — Start with a ridge ranker that tunes on purged folds of its training days.

- Other cases — `strategy new` for a rule that says what to hold.
- Next — Try it with `model check`.

**Example**

```sh
alphalattice model new --like=tuned-ranker calm-ranker
```

### model sandbox

Try a model on a copy of the workspace at rest: one Alpha study, every saved object of the copy read before and after it, recorded for a person's activation.

- `--output` — Save the full answer.
- `<id>` — The model, as its declaration names it.
- `--file` — An Alpha study declaration to run, with this model in place of the one it names; when omitted, the workspace's latest completed Alpha study that names a model.
- `--keep` — Keep the copy for inspection.

**Example**

```sh
alphalattice model sandbox calm-ranker
```

### model scaffold

Write a new Alpha model's adapter, declaration and contract test from its YAML declaration.

- `--output` — Save the full answer.
- `--file` — The model's YAML declaration.
- `--save-declaration` — Write a declaration to edit, from the contract and an installed model's; scaffold nothing.

**Example**

```sh
alphalattice model scaffold --save-declaration=calm-ranker.yaml
```

### model show

Shows the settings a judged model was tuned to.

Read the tuning settings kept for a judged model's trial.

- `--output` — Save the full answer.
- `--trial` — The judged model's trial id.

**Example**

```sh
alphalattice model show --trial=01a2bfb2-020
```

### plugin library

Say which packages a data plugin's library takes from PyPI, how many megabytes and where it may go; with the person's yes to that plan, install it apart from the product.

- `--output` — Save the full answer.
- `<name>` — The plugin: its folder under the workspace's plugins/.
- `--confirm` — Install this exact plan. Use only with the person's approval.
- `--person-said` — With --confirm, the person's own approval.
- `--asked` — With --confirm, the question as asked to the person.

**Example**

```sh
alphalattice plugin library fed-rates
```

### plugin list

Lists each installed capability: its plugin, effect, state and input schema.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### plugin new

Write a plugin's manifest, entry module, sample and test into the workspace's plugins folder, a factor's or a source of data's; the author then writes only its logic.

- `--output` — Save the full answer.
- `<name>` — The plugin: its folder under the workspace's plugins/.
- `--kind` — What it is: a value for each name and day (factor), or a source of prices or figures that asks its own addresses (data).

**Example**

```sh
alphalattice plugin new --kind=data fed-rates
```

### plugin record

Ask a data plugin's real addresses once for what its sample names and keep their answers beside it; it names the addresses first and needs the workspace's network open.

- `--output` — Save the full answer.
- `<name>` — The plugin: its folder under the workspace's plugins/.

**Example**

```sh
alphalattice plugin record fed-rates
```

### plugin run

Runs one installed capability with parameters its input schema admits; answers its receipt.

- Required `<id>`.
- Optional `--params`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### plugin verify

Run a workspace plugin in its guarded child on its sample, never on the network: each check passes, or the first fault names what is wrong and what to change.

- `--output` — Save the full answer.
- `<name>` — The plugin: its folder under the workspace's plugins/.

**Example**

```sh
alphalattice plugin verify fed-rates
```

### study compare

Sets two finished portfolio tests side by side over the same data, and leaves the choice open.

Compares two completed Portfolio books on the same input and support; names no winner.

- Required `--left`, `--right`.
- Optional `--session`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `analyze compare` for two stocks or strategies.

**Example**

```sh
alphalattice study compare --left=01a2bfb2-020 --right=01a2bfdd-5cb
```

### study continue

Continues a saved study by drafting, planning and running its next version in one request.

- Required `<id>`.
- Optional `--sentence`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### study controls

Shows the controls and an editable declaration for a new study on a research input.

- Optional `--component`, `--kind`, `--preparation`, `--binding`, `--lifecycle`, `--input`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--save-declaration` — Write the answer's editable declaration to this file, to edit and plan.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### study draft

Copies a completed study's declaration for editing, onto its own input or a chosen one.

- Required `<id>`.
- Optional `--binding`, `--input`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--save-declaration` — Write the answer's editable declaration to this file, to edit and plan.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### study export

Exports a verified study as JSON, YAML and HTML with an export hash.

- Required `<id>`.
- Optional `--session`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--save-declaration` — Write the answer's editable declaration to this file, to edit and plan.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### study list

Lists the studies run here with what each tested.

Lists every study Task with its kind, input and declared choices.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice study list
```

### study plan

Plans a study from its declaration and keeps the plan for an hour; nothing runs.

- Optional `--receipt`, `--factor-study`, `--binding`, `--origin`, `--sentence`, `--recovery-task-hash`, `--recovery-task-id`, `--input`.
- Required `--file`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### study promote

Runs an explored study's declaration on its whole universe as a Task, or reuses it.

- Required `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### study run

Runs a planned study and judges it on days it was not fitted on: whether factors predict later returns, what a model makes of them, or how a portfolio built on them would have done.

Runs a kept plan as a Task, optionally testing a stated hypothesis.

- Required `--plan`.
- Optional `--hypothesis`, `--sentence`, `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `strategy judge` for a rule that says what to hold.
- Next — Follow it with `activity wait`, then `study show`.

**Example**

```sh
alphalattice study run --plan=blake3:4109b7592132
```

### study show

Shows what a finished study found, or what a planned one would test.

Shows a kept plan by its hash: available, expired, invalid or missing, and what follows.

- Required `--plan`.

Shows a saved study verified against its sealed evidence, its standing first.

- Required `<id>`.
- Optional `--session`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--save-declaration` — Write the answer's editable declaration to this file, to edit and plan.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice study show 01a2bfb2-020
```

### study summary

Shows a completed Alpha study's recorded model, training facts and metrics, without re-verifying evidence.

- Required `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### study verify

Checks a saved study still matches the installed code and evidence; recomputes nothing, admits no Task.

- Required `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice study verify 01a2bfb2-020
```

### study verify-all

Verifies every saved study's sealed evidence in full, as a Task that yields to waiting work.

- Optional `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### training plan

Plans model inputs for a component on a research input; fitting and validation follow in the Alpha study.

- Required `--component`, `--input`.
- Optional `--binding`, `--lifecycle`, `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### training run

Prepares planned model inputs as a Task, or reuses them; no model is fit or validated.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### training show

Shows the model-input preparation Task, sources and support; fitting and validation are later Alpha study work.

- Required `--task`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### trial list

Lists feature trials with their state and current step.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### trial run

Starts or reopens a trial: builds a planned feature, screens it, reruns a finished study.

- Required `--plan`, `--task`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### trial show

Shows a feature trial's steps and, once complete, its comparison; changes nothing.

- Required `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

## Small questions, answered in seconds

### analyze compare

Says which of two or more stocks, funds or strategies did better over the same days, and whether the difference is real or could be chance.

Which did better, and is the difference real?

- Required `<name>`.
- Optional `--since`.
  - `<name>` — One to five: a company's symbol or name, `SPY`, `book` (the strategy at work), `strategy:<name>`, `sector:<name>`.
  - `--since` — The day to count from, at its close (YYYY-MM-DD).

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Use it — Compare returns and risk for several subjects on a shared period.
- Other cases — `analyze look` for one name alone.

**Example**

```sh
alphalattice analyze compare EXA EXB
```

**Answer excerpt**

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

Gives the range a price may move in over the next day, week or month, and how often such ranges held in the past.

How far may it move next, and how sure is that?

- Required `<name>`.
- Optional `--ahead`.
  - `--ahead` — How far: `day` (the next session), `week` (5 sessions) or `month` (21).
  - `<name>` — One to five: a company's symbol or name, `SPY`, `book` (the strategy at work), `strategy:<name>`, `sector:<name>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Use it — Measure what the workspace can support about a named subject’s forward returns.

**Example**

```sh
alphalattice analyze foretell EXA --ahead week
```

**Answer excerpt**

```json
{
  "subjects.0.figures.high_price.value": 120.71,
  "subjects.0.figures.low_price.value": 113.11,
  "subjects.0.name": "EXA",
  "subjects.0.settles": "2026-08-07"
}
```

### analyze gap

Says whether two prices that have moved apart tend to come back together, and how long that took before.

Does the gap between two prices close again?

- Required `<name>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `analyze compare` for which of the two did better.

**Example**

```sh
alphalattice analyze gap KO PEP
```

### analyze look

Shows how a stock, a fund or a strategy at work has done: its return, its ups and downs and its deepest fall.

How has it done, and how does it move?

- Required `<name>`.
- Optional `--amount`, `--since`.
  - `--amount` — Dollars put in at that close, to say what they are worth now. above 0
  - `<name>` — One to five: a company's symbol or name, `SPY`, `book` (the strategy at work), `strategy:<name>`, `sector:<name>`.
  - `--since` — The day to count from, at its close (YYYY-MM-DD).

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Use it — Inspect a share’s returns and recent price movement.
- Other cases — `analyze compare` to say which of several is better.

**Example**

```sh
alphalattice analyze look EXA
```

**Answer excerpt**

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

Says what a stock moves with, the whole market or its sector, how strongly, and whether that has changed lately.

What does it move with, and has that changed?

- Required `<name>`.
- Optional `--since`.
  - `<name>` — One to five: a company's symbol or name, `SPY`, `book` (the strategy at work), `strategy:<name>`, `sector:<name>`.
  - `--since` — The day to count from, at its close (YYYY-MM-DD).

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Use it — Check how daily returns have moved together.

**Example**

```sh
alphalattice analyze relate EXA EXB
```

**Answer excerpt**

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

Works out a question over many stocks at once: makes a column, sorts by it, and says what came after and whether chance would explain it.

Answers a question over one share, a few or the whole list in steps: describes a column, makes new ones, and says what came after a signal and whether chance alone would bring it.

- Required `<id>`.
- Optional `--keep-always`, `--save-as`, `--steps`.
  - `--keep-always` — With --save-as, keep the saved table indefinitely instead of seven days.
  - `<id>` — What the table begins from: the name of one kept here, a SELECT over the views `data show` lists with `symbol` and `day` among its columns, or the full path of a CSV or Parquet file.
  - `--save-as` — The name to keep the table under, for a later question to begin from.
  - `--steps` — Steps in order: transform adds columns or declares a model with made_by, describe reads columns and optional expected keys, check reads data coverage and limitations without counting a look, sort groups by a signal, regress tests a numeric signal (on) against a forward return (outcome) with one to six controls (beside), and test compares outcomes or a sort spread by regime.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Use it — Run a sequence of analysis steps on dated rows.
- Other cases — `data ask` for a plain query; `strategy judge` for a rule to be held.
- Next — Go on from the saved table by its name.

**Example**

```sh
alphalattice analyze table 'SELECT symbol, day, close FROM price ORDER BY symbol, day LIMIT 10' --steps '[{"do":"describe","columns":["close"]}]'
```

**Answer excerpt**

```json
{
  "found.0.columns.close.mean": 101.376,
  "found.0.do": "describe",
  "table.rows": 10
}
```

### script run

Runs a Python file that uses these commands as functions, and keeps what it printed as one step of the work.

Run a Python file of your own that calls these commands as functions (`from alphalattice import script`), as one step of the work: each call is counted as if typed, and what the file printed is kept.

- `--output` — Save the full answer.
- `<file>` — The Python file.
- `<args>` — What the file reads as its own arguments.

**Example**

```sh
alphalattice script run output/try-widths.py
```

## Portfolio

### book draft

Drafts a Portfolio book declaration from one candidate of a completed Alpha study.

- Required `--candidate`, `--task`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--save-declaration` — Write the answer's editable declaration to this file, to edit and plan.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### book export

Puts a date's positions, how they compare, their risk and their review into one report file.

Exports one delivery report binding a selected book with its comparison, Risk link and review.

- Optional `--commentary`, `--question`, `--left`, `--review`, `--right`, `--risk-report`.
- Supply one set of arguments (`--task` and `--receipt` and `--session`) or (`--update` and `--update-publication` and `--basis`).

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice book export --update=01a2bfb2-020 --update-publication=blake3:4109b7592132 \
  --basis=OBSERVED_RESEARCH_ENTRY
```

### portfolio risk

Says how much a date's positions could lose, what that risk comes from, and what past falls would have cost.

Shows how a dated book could lose, and how much: what carries its risk, what past falls would have cost, and whether the model was right.

- Required `<id>`.
- Optional `--beside`.
  - `--beside` — The Task of another dated update, whose own whole answer stands under `beside`.
  - `<id>` — The Task, by its id.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Use it — Read a book's risk using the Task ID from a dated Portfolio update.
- Other cases — `portfolio show` for the positions themselves.

**Example**

```sh
alphalattice portfolio risk a1fa0001-000
```

**Answer excerpt**

```json
{
  "companies": 2,
  "covered_weight": 1.0,
  "risk_as_of": "2026-07-31",
  "status": "BOOK_RISK"
}
```

### portfolio show

Shows a date's positions with their report, or how those positions have done since.

Reads one exact book's saved report or latest Forward composite.

- Required `<id>`.
- Optional `--performance`, `--portfolio-scope`, `--session`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `portfolio risk` for what they could lose.

**Example**

```sh
alphalattice portfolio show 01a2bfb2-020
```

### release freeze

Freezes a saved development result, by its hash, as a candidate for finalization.

- Required `--result`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### release show

Shows a frozen candidate's release state and next permitted action; grants nothing.

- Required `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### result compare

Compares two saved installed-strategy results: which controls differ and how metrics compare; no winner.

- Required `--left`, `--right`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### result export

Returns the export manifest of a saved result; recomputes nothing.

- Required `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### result list

Lists result metadata, for one Task when selected; opens no reports.

- Optional `--task`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### result show

Opens a saved result's report: window, book, controls and readouts; reruns nothing.

- Required `<id>`.
- Optional `--session`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### risk-link add

Attaches a completed Risk study's report to a Portfolio book as evidence; weights unchanged.

- Required `--risk-study`, `--task`.
- Optional `--scope`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### risk-link export

Exports one linked Risk report of a Portfolio book as HTML with its hash.

- Required `--risk-report`, `--task`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### risk-link list

Lists the Risk reports linked to a Portfolio book, each with its export request.

- Required `--task`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### strategy activate

Runs eligible installed research strategies forward in Daily with the sizing of their selected Portfolio book when one is installed.

- Required `<id>`.
- Optional `--dir`, `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

### strategy build

Run the research strategy's required Alpha and Risk studies on the workspace's one input with their defaults, the Risk study beside the next Alpha study once its window is named, then prepare and install the strategy, following each Task to its end; the first stop is the answer.

- `--output` — Save the full answer.
- `--study` — The continuation's, written by the build's own wake rerun, not a choice to make: a study Task the build started before the wake, whose outcome the rerun reads.
- `--max-wait` — The only timer, in seconds, at most an hour (3600); omitted, it is the hour.
- `--notify` — At the first running Task, register its wake with the Host for this Codex thread (CODEX_THREAD_ID) and return; the wake names this command to run again, which reuses each finished step.

### strategy check

Tries a strategy file on a few made-up days and says whether it runs, or what is wrong and how to mend it.

Run a strategy's file on a few made-up days in its own guarded process: it passes, or the first fault names what is wrong and what to change.

- `--output` — Save the full answer.
- `<name>` — The strategy: its file's name in the workspace's strategies/, without .py.

- Use it — Check that a strategy file can load and run on a small guarded sample. On success, tried_before gives earlier tries on the same list in this workspace, including goal and loose tries. Failures and worse outcomes come first, then newer entries within each group. Each row gives the label, change, outcome and original chance. omitted counts tries left out by the five-row or 1,200-character limit.
- Other cases — `strategy judge` to learn whether it is any good.
- Next — Judge it with `strategy judge`.

**Example**

```sh
alphalattice strategy check example
```

**Answer excerpt**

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

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### strategy days

Writes what a strategy sees on each past day to files, for research of one's own; the last year is kept back.

Writes what a strategy's file is given on each day of a span to a folder of Parquet files, for your own research; it ends a year before the last session.

- Required `--first-day`, `--last-day`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice strategy days --first-day=2020-01-02 --last-day=2025-06-30
```

### strategy deactivate

Stops a strategy that is at work; its history stays readable.

Stops the strategy that runs, or the one named; its history stays readable; a person's.

- Optional `--person-said`, `<id>`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice strategy deactivate '--person-said=<their words>' \
  '--asked=<the one-line question as you asked it>' strongest-twenty-f7f044115561
```

### strategy deploy

Puts a tested strategy to work each day, once the person has said yes to what starts and what stops.

Asks the person one question about putting a strategy to work: what starts, what stops, from which session and what the daily schedule does; their yes starts it.

- Required `<id>`.
- Optional `--dir`, `--person-said`, `--beside`, `--in-place-of`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `strategy judge` for one that is not tested yet.
- Next — Ask the person the question it gives.

**Example**

```sh
alphalattice strategy deploy low-swings-30
```

### strategy install

Installs a prepared strategy as non-default research in this workspace; the running service serves its packages at once.

- Required `--task`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### strategy judge

Runs a strategy over the past and says whether its lead over holding the whole list is more than chance.

Judges a checked strategy or model file, or up to thirty versions of a strategy as one set; a bare repeat reads the latest scorecard, or goes on after a stop or with a month of new days.

- Required `<name>`.
- Optional `--changed-from`, `--sentence`, `--search-overrun-reason`, `--change`, `--considered`, `--vary`, `--tried-in-scripts`.
- `--idea`, `--label`, `--chance`. Supply all three to enter a new judgement. Omit all three to read or resume the latest judgement of the same file contents.
  - `--changed-from` — Use the earlier try ID, or a strategy file name for the bytes it holds now.
  - `--sentence` — The person's own sentence that asked for the work, as they typed it; never your wording.
  - `--search-overrun-reason` — Why this goal's search needs one more version beyond its declared limit.
  - `--chance` — The chance, from 0 to 1, that a strategy beats holding its list after costs, or that a model's scores rank what follows. from 0 to 1
  - `--change` — The one thing changed from that try: what it is now and what it was before, in the language of the person's sentence; two versions of a research never share one.
  - `--considered` — What was considered and not run, up to five ideas, each with why; an empty list says that nothing was.
  - `<name>` — The file to judge: its name in the workspace's folder of its kind, without .py.
  - `--idea` — The idea a new file tries, in one sentence in the language of the person's own; written down before its first day.
  - `--label` — A few words that name this version by what sets it apart, in the language of the person's sentence; two versions never share one.
  - `--vary` — A line at the top of the one strategy named, and the values to try in it: `names=10,20,30`.
  - `--tried-in-scripts` — How many versions your scripts compared before this file was chosen, 0 where they chose nothing. from 0 to 1000000

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Use it — Enter a checked strategy for judgement or read its existing judgement. The first strategy reply gives tried_before with the same list scope, order and omitted count as strategy check. An unresolved predecessor can include up to three nearby tries and a command to retry using the first ID.
- Other cases — `strategy check` only tries whether the file runs.

**Example**

```sh
alphalattice strategy judge example --idea 'Hold the sample list' --label 'Example strategy' --chance 0.5
```

**Answer excerpt**

```json
{
  "next_requests.status.operation": "STATUS",
  "status": "ADMITTED"
}
```

### strategy limits

Shows the limits set on every strategy: the most in one company or sector, the most traded in a day, the deepest fall allowed.

Shows the owner's limits on every strategy's book, with each one's last change, and the strategies that buy nothing because of a fall.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Next — Change one with `strategy set-limit`.

**Example**

```sh
alphalattice strategy limits
```

### strategy new

Writes a new strategy file that already runs, to be changed into the rule that is wanted.

Write a strategy's file that runs as it stands into the workspace's strategies folder; the author then writes what it holds each day.

- `--output` — Save the full answer.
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
- Next — Change its rule, then `strategy check`.

**Example**

```sh
alphalattice strategy new example --like hold-the-list
```

**Answer excerpt**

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

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### strategy reproduce

Works a past verdict on a strategy out again from the prices known then, and says whether it comes out the same.

Works a kept verdict out again from the prices known when it was judged and says whether it comes out the same; it enters no try and changes no result.

- Required `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice strategy reproduce 01a2bfb2-020
```

### strategy run

Prepares the planned strategy's Portfolio inputs from its Alpha and Risk studies, as a Task.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### strategy set-limit

Sets how much one company or sector may weigh, how much may be traded in a day, or how deep a strategy may fall; a first or a wider limit needs the person's yes.

Proposes a limit on every strategy's book, or that a strategy buys again after a fall: asks the person one question and does it on their yes; a narrower limit needs none.

- Optional `--deepest-fall`, `--largest-name`, `--largest-sector`, `--open-again`, `--remove`, `--person-said`, `--traded-a-day`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `strategy limits` to see those that stand.

**Example**

```sh
alphalattice strategy set-limit --largest-name=0.05
```

### strategy show

Shows a strategy preparation Task, what it prepared and what is still missing.

- Required `--task`.

- `--trial` — Read the fit settings for a judged strategy's trial.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### strategy watch

Says whether each strategy at work still does what its test showed, or since when it has fallen short.

Compares settled results with each running strategy's historical range to show when a sustained shortfall began, with daily results for a named strategy.

- Optional `--package`.
  - `--package` — The installed strategy package, by its id.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Use it — Read the state of strategies the workspace tracks.

**Example**

```sh
alphalattice strategy watch
```

**Answer excerpt**

```json
{
  "status": "WATCHED",
  "strategies": []
}
```

### strategy-book controls

Lists the controls of an installed strategy's Portfolio book, with defaults and limits.

- Optional `--package`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--save-declaration` — Write the answer's editable declaration to this file, to edit and plan.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### strategy-book preview

Previews an installed strategy's book from its controls: window, reuse and work; nothing runs.

- Required `--file`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### strategy-book review

Run or reuse an installed strategy's whole-support book, or with --update read a date's published positions, prepare their Evidence and write every Analyst bundle, following each Task to its end; the first stop is the answer.

- `--output` — Save the full answer.
- `--package` — The installed strategy package whose book is reviewed.
- `--dir` — A new/empty folder or this review's own output, one subfolder per unit.
- `--cro-dir` — The CRO's bundle folder, new/empty, chosen now: the road writes the CRO's bundle there once the Analysts' answers are in, else beside --dir's folder.
- `--update` — Review this update Task's published positions, bound by their publication, in place of the strategy's whole-support book.
- `--as-of` — The time Evidence is prepared as of, in ISO 8601.
- `--preparation` — The Evidence preparation's binding, by its hash.
- `--max-wait` — The only timer, in seconds, at most an hour (3600); omitted, it is the hour.
- `--notify` — At the first running Task, register its wake with the Host for this Codex thread (CODEX_THREAD_ID) and return; the wake names this command to run again, which reuses each finished step.

**Example**

```sh
alphalattice strategy-book review --package=strongest-twenty-f7f044115561 --dir=output/review
```

### strategy-book run

Runs an installed strategy's book from its controls, or reuses an identical saved result.

- Required `--file`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

## Evidence and CRO

### analyst-reads set

Relays the person's answer on who reads a review's Analyst bundles; it stands for later reviews within the limits of the question they answered.

- Required `--bundles`, `--mode`.
- Optional `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice analyst-reads set '--mode=<SUBAGENTS or IN_SESSION, as they said>' --bundles=8 \
  '--person-said=<their words>' --question-code=review.analyst_reads --question-id=01a2bfb2-020
```

### analyst-reads show

Shows how the lead reads a review's Analyst bundles, the person's standing answer, and the bundle count it covers.

- Optional `--bundles`, `--analyst-reads-bytes`, `--dir`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### bundle prepare

Writes the folder of material that one specialist reads, an analyst or the risk officer for example, and says where the answer goes.

Writes or continues a specialist's complete bundle in its own directory; names its answer file.

- Required `--role`, `--dir`.
- Optional `--unit`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--task`, `--tryout-ranking`, `--update-publication`, `--update`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Next — Give the folder to that specialist, then `bundle submit`.

**Example**

```sh
alphalattice bundle prepare --role=CRO --dir=output/review/cro --update=01a2bfb2-020
```

### bundle submit

Hands in a specialist's answer; it is accepted, or each thing to correct is named.

Submits an agent's answer to its bundle; the Host accepts it or names each problem.

- Required `--file`, `--dir`.
- Optional `--key`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `review continue` to hand in every answer of a folder.

**Example**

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

Offers the person's Daily committee question without changing the workspace setting.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### committee daily

Sets the person's relayed committee choice for later Daily dates without a floor, where off offers the PM's view and a committee on request, while existing floors continue to their reports and first use convenes its own committee.

- Required `--enabled`.
- Optional `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice committee daily --enabled=true '--person-said=<their words>' \
  --question-code=committee.daily --question-id=01a2bfb2-020
```

### committee open

Begins the investment committee's discussion of a date's positions, or shows the one already open.

Opens the investment committee on a date's published positions, or reads the one open; offers each member's bundle, which `bundle prepare` writes into a new, empty or matching directory.

- Required `--update`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Next — Write each member's material with `bundle prepare`, then start that member.

**Example**

```sh
alphalattice committee open --update=01a2bfb2-020
```

### committee show

Shows how far the committee's discussion is: who has spoken, what is disputed, and what was decided.

Shows the committee's floor: its stage, members, tension points and the messages a member has not seen.

- Required `--update`.
- Optional `--key`, `--role`, `--seen`, `--wait-seconds`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `committee wait` to wait until something is for one member.

**Example**

```sh
alphalattice committee show --update=01a2bfb2-020
```

### committee submit

Puts one member's message into the committee's discussion: a stance, a challenge, a reply, a ruling or the verdict.

Sends one member's message to the committee's floor, checked by its rules.

- Required `--key`, `--file`, `--role`, `--update`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice committee submit --update=01a2bfb2-020 --role=RISK \
  --key=0123456789abcdef0123456789abcdef --file=committee-message.json
```

`committee-message.json`:

```json
{
  "kind": "<PASS or STANCE or another kind the turn takes>",
  "text": "<what this seat has to say>"
}
```

### committee verdict

Sends one member's message to the committee's floor, checked by its rules.

- `--file` — required unless --from supplies it; One committee message, as its YAML or JSON file. (YAML or JSON; `-` reads stdin).
- `--key` — required unless --from supplies it; That member's key, from its bundle, or from the PM's own open.
- `--role` — required unless --from supplies it; The committee member who speaks or reads. (one of PM, ALPHA, RISK, CRO)
- `--update` — required unless --from supplies it; The Portfolio update Task a book comes from.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### committee wait

Waits, as one member of the committee, until something in the discussion is for that member.

Wait, as one committee member, for what its floor addresses to it: the revealed stances, a challenge, a reply or ruling on its message, or the close.

- `--output` — Save the full answer.
- `--update` — The date's update Task.
- `--role` — The member this wait is for: PM, ALPHA, RISK or CRO.
- `--key` — That member's key: a specialist's is in its bundle, the PM's in the open's answer.
- `--seen` — The last floor message seen, as the floor names it or its number (M7 or 7).
- `--max-wait` — The only timer, in seconds, at most an hour (3600); omitted, it is the hour.
- `--notify` — At the first running Task, register its wake with the Host for this Codex thread (CODEX_THREAD_ID) and return; the wake names this command to run again, which reuses each finished step.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.

**Example**

```sh
alphalattice committee wait --update=01a2bfb2-020 --role=RISK \
  --key=0123456789abcdef0123456789abcdef --seen=4
```

### evidence continue

Admits one more bounded source-reading session over a prepared packet, as a Task.

- Required `--continues`, `--spans`, `--session-limit`, `--task`, `--window-limit`.
- Optional `--unit`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### evidence documents

Lists the SEC filings kept on this computer, the newest first.

Lists the workspace's retained SEC documents, newest first, a page at a time; fetches nothing.

- Optional `--page`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `evidence search` to find new ones at the SEC.

**Example**

```sh
alphalattice evidence documents --page=1
```

### evidence export

Exports a published CRO review with its dossier and verified evidence spans.

- Optional `--citation-entity`, `--citation-page`, `--citation-unit`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--prior-review`, `--result`, `--review`, `--update-publication`, `--update`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### evidence install

Installs an Evidence source package in the running Host as a Task: its environment, model, acquisition, index and publication; served at once.

- Required `--setup`.
- Optional `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

### evidence ledger

Reads a book's issuer-topic reading ledger from its sealed packets, twenty groups a page.

- Optional `--receipt`, `--study`, `--handoff`, `--page`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### evidence packet

Delivers one prepared evidence packet for an Analyst, whole, in parts or as a chosen detail.

- Required `--task`.
- Optional `--context`, `--budget`, `--part`, `--detail`, `--unit`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`, `--view-entity-id`, `--view-from`, `--days`, `--view-to`, `--view-topic`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### evidence preview

Previews a book's evidence preparation: scope, sources and prerequisites; no Task or acquisition.

- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--recovery-task-hash`, `--recovery-task-id`, `--result`, `--update-publication`, `--update`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### evidence quote

Opens filings that a search found, or puts a company on its list by a sentence quoted from its filing.

Opens filings a search found, or places a company on its list by a sentence its filing holds letter for letter.

- Required `--file`, `--search`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice evidence quote --search=01a2bfb2-020 --file=filing-quotes.json
```

`filing-quotes.json`:

```json
{
  "0000320193-26-000026": null
}
```

### evidence refresh

Requests an evidence refresh; the product runs no model, so use `bundle prepare`.

- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### evidence run

Prepares Evidence for a book or the five-minute trial's ranked holdings as a Task: acquires, reads and seals sources; no findings.

- Optional `--as-of`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--preparation`, `--recovery-task-hash`, `--recovery-task-id`, `--result`, `--tryout-ranking`, `--update-publication`, `--update`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### evidence search

Finds which companies' SEC filings use a phrase, and when the SEC accepted each.

Asks the SEC's own full-text search which filings of a list of companies hold a phrase, and reads when each was accepted; opens the text of none.

- Required `--file`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Next — Open what it found with `evidence quote`.

**Example**

```sh
alphalattice evidence search --file=filing-question.json
```

`filing-question.json`:

```json
{
  "phrases": [
    "single customer",
    "major customer"
  ],
  "companies": "NASDAQ100",
  "filed_from": "2025-12-28",
  "filed_to": "2026-12-28",
  "forms": [
    "10-K"
  ]
}
```

### evidence select

Records which published analysis a book's review reads; refuses one that is not eligible.

- Required `--analysis`.
- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### evidence show

Shows what the analysts and the risk officer found in the filings of a date's holdings, and how far the review is.

Shows a book's Evidence and CRO state, from preparation to published review.

- Optional `--citation-entity`, `--citation-page`, `--citation-unit`, `--detail`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--review`, `--update-publication`, `--update`, `--view-entity-id`, `--days`, `--view-topic`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice evidence show --update=01a2bfb2-020
```

### evidence submit

Submits an Analyst's answer to a prepared packet; accepted findings publish as a Task.

- Required `--file`, `--context`, `--task`.
- Optional `--unit`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--tryout-ranking`, `--update-publication`, `--update`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### evidence-consent set

Sets the consent to official SEC acquisition: documents per issuer, in all, and bytes.

- Required `--per-issuer`.
- Optional `--bytes`, `--documents`, `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice evidence-consent set --per-issuer=3 '--person-said=<their words>' \
  --question-code=network.daily_updates --question-id=01a2bfb2-020
```

### evidence-consent show

Shows the consent to official SEC acquisition and the budget it admits.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### review continue

Hands in the answers of the analysts and the risk officer in a folder and takes the review on, up to the question whether to start the strategy.

Submit every specialist answer in a folder and follow each publication; after the Analysts, write the CRO's bundle; after the CRO, read the review and the strategy's activation offer. The first stop is the answer.

- `--output` — Save the full answer.
- `--dir` — A bundle folder with its answer.json, or a folder of such bundles.
- `--cro-dir` — A new/empty folder, or one an earlier CRO bundle holds: this one then goes in a folder inside it. A review road took its CRO folder at its start (strategy-book review --cro-dir); it refuses another.
- `--package` — After the CRO's answer: the installed strategy whose activation offer to read.
- `--max-wait` — The only timer, in seconds, at most an hour (3600); omitted, it is the hour.
- `--notify` — At the first running Task, register its wake with the Host for this Codex thread (CODEX_THREAD_ID) and return; the wake names this command to run again, which reuses each finished step.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.

- Other cases — `bundle submit` for one answer alone.

**Example**

```sh
alphalattice review continue --dir=output/review
```

### review dossier

Delivers a book's CRO dossier and answer contract, in parts when it is large.

- Optional `--budget`, `--part`, `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--dossier`, `--read-at`, `--update-publication`, `--update`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### review finding

Delivers one CRO finding with its verified cited evidence.

- Required `<id>`.
- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--dossier`, `--review`, `--read-at`, `--update-publication`, `--update`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### review request

Requests a CRO review of a book; the product runs no model, so use `bundle prepare`.

- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--update-publication`, `--update`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### review submit

Submits a CRO's answer to its dossier; accepted risks publish as a Task.

- Required `--file`, `--dossier`, `--policy`, `--schema-hash`.
- Optional `--receipt`, `--study`, `--handoff`, `--session`, `--basis`, `--result`, `--read-at`, `--update-publication`, `--update`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

## Data and updates

### automation set

Turns the daily update of the strategies at work on or off.

Set --enabled with --packages to schedule updates, or --capital-usd with --package to declare one book's capital for the committee.

- Optional `--person-said`.
- Supply one set of arguments (`--enabled` and `--packages`) or (`--package` and `--capital-usd`).

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

- Next — Read it back with `automation show`.

**Example**

```sh
alphalattice automation set --enabled=false '--packages=["strongest-twenty-f7f044115561"]' \
  '--person-said=<their words>' '--asked=<the one-line question as you asked it>'
```

### automation show

Says whether the strategies at work are updated each day, which ones, and when the next update is due.

Shows whether the daily research update is on, its packages and next due time.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice automation show
```

### calibration plan

Plans calibration of a package's Portfolio input from a published score snapshot; fits nothing.

- Required `--snapshot`, `--package`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### calibration run

Prepares a package's Portfolio input from a calibration plan as a Task, or reuses it.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### calibration show

Shows a calibration Task, or a strategy's latest, and the Portfolio input it published.

- Optional `--package`, `--task`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### data-update confirm

Approves a proposed data change by plan hash, admitting its Task; `run` then applies it.

- Required `--plan`.
- Optional `--later`, `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

### data-update plan

Plans a data update: due source checks, Data and Feature upkeep, any membership change; fetches nothing.

- Optional `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### data-update run

Runs a planned data update as a Task, within the workspace's network access.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### data-update show

Shows the workspace's data state and the latest data update Task, or the one named.

- Optional `--task`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### direction keep

Remembers how the person wants later research to go, in their own words.

Keeps the person's own words on how research should go from now on, which every later research is handed as it opens; it grants nothing and starts nothing.

- Required `--said`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `direction list` for what stands already.

**Example**

```sh
alphalattice direction keep '--said=<their words>'
```

### direction list

Shows what the person has asked of all later research, and what they took back.

Lists what the person said of how research should go, in their own words: the directions that stand, the newest first, and those they took back.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice direction list
```

### direction take-back

Takes back one thing the person had asked of later research.

Takes back a direction of the person's, by their own words: no later research is handed it, and it stays in the record.

- Required `--direction`, `--said`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice direction take-back --direction=01a2bfb2-020 '--said=<their words>'
```

### experience about

Corrects what a recorded lesson is about, so that later work on the same finds it: the list given takes the place of the one it has.

- Required `--about`, `--lesson`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### experience brief

Reads what to know before new work on a goal within a token budget at the chosen time, with current decisions and lessons ahead of saved reviews and the goal's own reviews ahead of reviews from goals of the same kind in the workspace.

- Required `--goal`.
- Optional `--budget`, `--known-at`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### experience class

Reads every trial of a trial's class, across goals, workspaces and agents, as known at a time: each member and its measures, each metric's spread and the search's size.

- Required `--of-trial`.
- Optional `--known-at`, `--width`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### experience list

Reads saved reviews alongside recorded trials, measures, conclusions and lessons.

- Optional `--hypothesis`, `--method`, `--from-workspace`, `--goal`, `--limit`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### experience recall

Finds what earlier work here taught that bears on a question.

Recalls the experiences best by relevance to a query, recency and importance in a workspace, as known at a time, each with its text, its trials' classes and any cited fact that no longer stands; until the retrieval models are installed, from its full-text half alone, naming the missing vector half and its install.

- Required `--query`.
- Optional `--known-at`, `--limit`, `--from-workspace`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `experience research` to read one research whole.

**Example**

```sh
alphalattice experience recall '--query=does last month'"'"'s loss turn around the month after'
```

### experience record

Keeps what a finished piece of work taught, so later work can find it.

Records a review's note on an ended trial or Task, or on a goal, with its verdict; the Host renders the note into an experience, and each of its lessons stands by itself.

- Required `--file`, `--reviews`, `--verdict`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice experience record --reviews=goal:01a2bfb2-020 \
  '--verdict=<success or failure or inconclusive>' --file=review-note.json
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

Tells one research whole: what it asked, everything that was tried, what came of each and what it taught.

Reads a goal's research whole, as known at a time: its question, what it taught, and each strategy file or study tried for it, in order, with what it came to and the mark it had to pass; without a goal, the tries made for none.

- Optional `--known-at`, `--goal`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice experience research --goal=01a2bfb2-020
```

### experience sql

Answers a question put to the record of past research and trials, written as one SQL query.

Answers one read-only SELECT, as `data ask` does, over the history's views and the market's.

- Required `--statement`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `experience recall` to ask in plain words.

**Example**

```sh
alphalattice experience sql \
  '--statement=SELECT method, count(*) AS trials FROM experience GROUP BY method ORDER BY trials DESC'
```

### experience weigh

Records what a later work or lesson found of an earlier lesson: that it says the same or stands apart after all, or that what it says holds or fails there, and why, which counts once that work has ended and only from a session of that work.

- Required `--by`, `--found`, `--lesson`, `--why`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### history list

Lists past studies, installed results, updates and CRO reviews, a page at a time.

- Optional `--as-of`, `--cursor`, `--entry`, `--kind`, `--limit`, `--binding`, `--input`, `--package`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### input confirm

Confirms a planned research input capture, which seals a new input version as a Task.

- Required `--plan`.
- Optional `--person-said`, `--recovery-task-hash`, `--recovery-task-id`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

### input list

Lists each research input and its versions, naming any that cannot be read.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### input plan

Plans sealing a new version of a research input from the local sources; no network.

- Required `<id>`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### input show

Shows an input capture Task and the input version it published.

- Required `--task`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### issue confirm

Settles a problem in the data by one of the choices offered for it.

Records a data issue's option; for a company the book holds, on a person's yes or grant.

- Required `<id>`, `--evidence-hash`, `--option-hash`, `--option`.
- Optional `--grant`, `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

- Next — Go on with the update that waited for it.

**Example**

```sh
alphalattice issue confirm --evidence-hash=blake3:0f93d1c8ab42 '--option=<option_it_offers>' \
  --option-hash=blake3:4109b7592132 blake3:6be1a2045c7f
```

### issue delegate

Grants automation the right to confirm one option for a preparation blocked on data review.

- Required `<id>`, `--evidence-hash`, `--option-hash`, `--option`, `--task`.
- Optional `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

### issue list

Lists the problems found in the data, what speaks for each and how each may be settled.

Lists data issues with evidence, options, decisions and grants by page or exact case.

- Optional `--case`, `--cursor`, `--limit`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Next — Settle one with `issue confirm`.

**Example**

```sh
alphalattice issue list --limit=10
```

### issue preview

Previews one data-issue option's consequences; nothing is applied.

- Required `<id>`, `--evidence-hash`, `--option-hash`, `--option`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### issue reopen

Brings back a company that the person had set aside because its price looked wrong.

Takes back a person's decision to set a company aside for its price.

- Required `<id>`.
- Optional `--data-issue-quarantine-hash`, `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice issue reopen '--person-said=<their words>' \
  '--asked=<the one-line question as you asked it>' RKLB
```

### issue revoke

Revokes a data-issue grant by its hash.

- Required `--grant`.
- Optional `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice issue revoke --grant=blake3:9c02e7d1b6a4 '--person-said=<their words>' \
  '--asked=<the one-line question as you asked it>'
```

### portfolio-update plan

Plans a Portfolio update that settles observed sessions for an installed package; fits nothing.

- Required `--package`.
- Optional `--through`, `--prepared-input`, `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### portfolio-update run

Runs a planned Portfolio update as a Task, or reuses the identical published one.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### portfolio-update show

Shows a Portfolio update Task, or a strategy's latest, with the book it published.

- Optional `--package`, `--task`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### preparation confirm

Starts a planned workspace preparation: the CLI starts one under the workspace's first-use goal, or resumes one under a person's grant.

- Required `--plan`.
- Optional `--grant`, `--person-said`, `--recovery-task-hash`, `--recovery-task-id`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

### preparation plan

Plans first-use workspace preparation, or recovery of a stopped one; acquires nothing.

- Optional `--recovery-task-hash`, `--recovery-task-id`, `--names`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### preparation preview

Shows what a running preparation has so far: its universe, then a preliminary market view over the listings loaded; never an input.

- Optional `--task`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### preparation show

Shows the latest preparation Task, or the one named, and the inputs it published.

- Optional `--task`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### record judge

Keeps the person's word on a finished piece of work: adopted, to be done again, or dropped.

Records the person's word on a finished research, factor test or backtest, that it is adopted, to be redone or dropped; it changes no result, starts nothing and is told to their agent.

- Required `<id>`, `--word`.
- Optional `--person-said`, `--replaces`, `--said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice record judge '--word=<adopted or redo or dropped, as they said>' \
  '--person-said=<their words>' '--asked=<the one-line question as you asked it>' 01a2bfb2-020
```

### record list

Lists everything done here with what was asked, what it came to and what it taught, the latest first.

Lists everything done in the workspace, the last moved first and a page at a time: each entry's id and title, what was asked, what it came to, what it taught, how it stands and how many files it tried.

- Optional `--cursor`, `--limit`, `--kind`, `--state`, `--words`.
  - `--cursor` — Where a list reads on: the `next_cursor` its previous page answered.
  - `--limit` — How many entries one page reads, 1 to 50. from 1 to 50
  - `--kind` — Only the entries of this kind. one of research, backtest, factor, day
  - `--state` — Only the entries that stand so; `open` is a goal nobody closed and nothing works on. one of running, open, finished, stopped, dropped
  - `--words` — Only the entries whose id, title, question, conclusion or lesson holds each of these words.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Use it — Find saved research entries before opening a specific record.
- Other cases — `task list` for what is running now.
- Next — Read one with `record show`.

**Example**

```sh
alphalattice record list
```

**Answer excerpt**

```json
{
  "entries.0.title": "Compare two sample shares",
  "status": "RECORD",
  "total": 1
}
```

### record show

Shows one finished or stopped piece of work whole: its answer, what it rests on, what was not done and what comes next.

Shows one entry whole by its id, or the id's last eight characters: what it rests on, what was not done, what it taught, what comes next, and where it stopped with the request that goes on; with --export, its report as one page too.

- Required `<id>`.
- Optional `--export`.
  - `--export` — Whether the entry's report is composed too, and kept as one page in the workspace's `output` folder.
  - `<id>` — An entry's id, as `record list` gives it, or the id's last eight characters.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Use it — Open one saved record by its ID.

**Example**

```sh
alphalattice record show 00000102
```

**Answer excerpt**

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

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### research-update run

Brings the strategies at work up to the latest day: new data, new positions, and what changed.

Runs a planned research update as one Task, or reuses the identical completed one.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `research-update show` for the last update's result.
- Next — Follow it with `activity wait`, then `research-update show`.

**Example**

```sh
alphalattice research-update run --plan=blake3:4109b7592132
```

### research-update show

Shows how a strategy's latest update went and the positions it gave.

Shows a research update Task, or a strategy's latest, with the book it published.

- Optional `--package`, `--task`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice research-update show --task=01a2bfb2-020
```

### score plan

Plans scoring of a package's models for a formation session; nothing is scored yet.

- Required `--package`.
- Optional `--component`, `--session`, `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### score run

Runs a planned scoring as a Task, or reuses the identical published score.

- Required `--plan`.
- Optional `--recovery-task-hash`, `--recovery-task-id`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### score show

Shows a scoring Task, or a strategy's latest, and the score snapshot it published.

- Optional `--package`, `--task`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

## The workspace's care

### backup list

Lists the kept backup generations and the backup root; makes none.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### backup restore

Restore a backup generation of the held state onto a new directory, from the backup root alone.

- `--output` — Save the full answer.
- `--dir` — A new or empty directory the held state is restored onto.
- `--generation` — The generation to restore, by its hash; the newest when omitted.
- `--workspace-id` — The workspace's identity, when its manifest cannot be read.
- `--root` — The backup root, when not ALPHALATTICE_BACKUP_ROOT or the default.

**Example**

```sh
alphalattice backup restore --dir=restored
```

### backup run

Backs up what the workspace cannot rebuild, outside it, keeping the newest generations.

- Optional `--keep`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### cpu-budget set

Sets the CPU budget (auto or a core count) or how many Tasks may wait.

- Optional `--cores`, `--running`, `--queue`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice cpu-budget set --cores=8
```

### cpu-budget show

Shows the CPU budget, the machine's load and how many Tasks may wait.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### host stop

Stops this workspace's Host at safe points and retains Tasks for resumption.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### incident list

Lists the supervisor's incident records, open first, with what was done about each.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### incident remediate

Performs one remedy the Host offers for an open incident: cancel, recover or re-plan.

- Required `<id>`, `--remedy`, `--task`.
- Optional `--expected`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### network set

Turns this workspace's access to the network on or off.

Turns this workspace's network access on, or off by the person's own words alone: `network set --enabled false --person-said "<their words>"`.

- Required `--enabled`.
- Optional `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

- Other cases — `network show` to see how it stands.
- Next — To turn it off, their own words are enough. To turn it on without their yes, it is answered with the question to ask them and its id: ask it, and send the call again with their words, the question's code and its id.

**Example**

```sh
alphalattice network set --enabled=false '--person-said=<their words>'
```

### network show

Says whether this workspace may use the network, and whose decision that is.

Shows whether this workspace may reach the network and what decided it.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice network show
```

### source forget

Show what a data source of yours has brought and ask before deleting it, its copies in the backups included.

- `--output` — Save the full answer.
- `<name>` — The source, by its name.
- `--confirm` — Apply this exact plan if it still matches. Use only with the person's approval.
- `--person-said` — With --confirm, the person's own approval.
- `--asked` — With --confirm, the question as asked to the person.

**Example**

```sh
alphalattice source forget fed-rates
```

### storage cap

Shows the operator storage cap, its automatic estimate and free disk.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### storage confirm

Applies a storage plan: deletes the Panel chunks, missing workspace or source's rows it names.

- Required `--plan`.
- Optional `--person-said`, `--source`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice storage confirm --plan=blake3:4109b7592132 '--person-said=<their words>' \
  '--asked=<the ask_now of that plan, word for word>'
```

### storage pin

Refuses: a research input takes no pin and the retrieval store keeps no evidence index.

- Required `--binding`, `--pinned`.
- Optional `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

### storage plan

Plans a storage clean-up of Panel chunks, one of each missing workspace, or a source's rows, to confirm.

- Optional `--source`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### storage rebuild

Deprecated: refuses; the retrieval store keeps no evidence index.

- Required `--index`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### storage reclaim

Show the exact storage cleanup plan and ask before applying it.

- `--output` — Save the full answer.
- `--confirm` — Apply this exact plan if it still matches. Use only with the person's approval.
- `--person-said` — With --confirm, the person's own approval.
- `--asked` — With --confirm, the question as asked to the person.

### storage set

Sets the workspace storage cap to auto or a positive whole byte count; preserves retained work.

- Required `--cap-bytes`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice storage set --cap-bytes=50000000000
```

### storage show

Shows storage use, evidence bytes, pending clean-up and missing workspaces.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### upgrade acknowledge

Records the installed identities you saw on the upgrade overview, by their set hash.

- Required `<id>`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice upgrade acknowledge blake3:4109b7592132
```

### upgrade show

Shows what the installed upgrade changed: saved studies, reviews and waiting Tasks.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### usage-reading set

Turns reading the bound agent Sessions' usage on or off for this workspace.

- Required `--enabled`.
- Optional `--person-said`.

- `--asked` — With --person-said: the one-line question you asked the person, as asked; with --question-code, the words you showed them, kept beside its registered words.
- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--question-code`, `--question-id`, `--repeat`, `--choices`, `--wait`, `--list-next`, `--next-from`.

**Example**

```sh
alphalattice usage-reading set --enabled=true '--person-said=<their words>' \
  '--asked=<the one-line question as you asked it>'
```

### usage-reading show

Shows whether the Host may receive and read native agent telemetry, and what it keeps.

This command has no command-specific arguments.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

## The CLI itself

### answer show

Reads an answer that was saved to a file, whole or one part of it.

Read a saved full answer locally, without a Host or fresh verification. Both views print the selected reading whole. --output saves the full snapshot reading, including the original answer; saved next requests are never sent.

- `--output` — Save the full answer.
- `--file` — A full owner answer saved by --output, as JSON or YAML (at most 4 MiB).
- `--section` — Read one saved part by its dotted path, list index or slice, with its unit.
- `--list-sections` — List the saved answer's root paths.
- `--format`

**Example**

```sh
alphalattice answer show --file=output/answer.json --list-sections
```

### demo

Opens a finished example in the browser, with nothing to set up and nothing to decide.

Open a finished example of the Workbench: no data, no agent and nothing to answer.

- `--port` — The port; the system picks one.
- `--no-browser` — Print the link alone.

**Example**

```sh
alphalattice demo
```

### demo show

Its research as a model of a good one, to read before a first research; no evidence.

### event declare

Records an event this client declares about its own work in the activity feed.

- Required `--file`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### operation list

Lists every operation with its required and allowed fields, and the request schema.

- Optional `--schema-operation`, `--package`.

- `--from` — Start from a saved answer (- is stdin): a draft's plan, the answer's next request for this operation, or its Task; the fields given fill it.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- `--section` — Print one part of the answer by its dotted path (result.evidence_report), a list's items from the fourth as items.3: (omitted_sections names each part the compact view left out); --output still saves it whole.
- [Shared options](#shared-options) — `--choices`, `--wait`, `--list-next`, `--next-from`.

### problem report

Writes a report of something that went wrong, without private details, for the person to read before it is sent anywhere.

Write a redacted problem report for review; sending needs the person's yes.

- `--output` — Save the full answer.
- `--sentence` — Safe template: Report the <OPERATION> problem to the developers.
- `--expected-route` — Expected registered operation names; omitted means untriaged.

- Next — Show it to the person; it is sent only on their yes.

**Example**

```sh
alphalattice problem report --output output/report.json --sentence \
  'Report the RESEARCH_UPDATE_RUN problem to the developers.'
```

### request

Send one whole request document, or one next request of a saved answer.

- `--file` — The whole request, or with --from the selected operation's declaration (- is stdin).
- `--from` — A saved answer, or -.
- `--action` — Which of that answer's next requests; never implicit.
- `--output` — Save the owner's full answer, in --format; --from reads it.
- `--format` — How --output writes the answer: json or yaml whole, html as its report.
- `--save-declaration` — Write the answer's editable declaration to this file, to edit and plan.
- `--max-wait` — The waiter's only timer, in seconds, at most an hour (3600); omitted, it is the hour. A wait that reaches its cap ends and the work continues.
- [Shared options](#shared-options) — `--choices`, `--wait`.

### schema show

Gives the whole card of a command: every field, its meaning and the form of what it takes and answers.

A command's request schema (each branch of a two-operation command), its answer's and a YAML template.

- `--output` — Save the full answer.
- `<command>` — A command as you run it (`study plan`) or an operation's name (`EXPERIMENT_PLAN`, as `operation list` gives it).

**Example**

```sh
alphalattice schema show 'strategy judge'
```

### search docs

Say in a sentence what you want to do or know: the section of the documentation, the commands, the way out of a refusal or the knowledge nearest to it. It needs no Host or workspace and changes nothing.

- `<sentence>` — What you want to do or to know, in your own words.

### serve

Starts the service that runs the work and shows the Workbench for this workspace.

Start the Local Web Host on this workspace.

- `--stop-on-stdin`
- `--detach`
- `--resident` — Keep the Host resident after it becomes idle.
- `--no-resident` — Use the default idle shutdown for this launch.
- `--no-browser`
- `--use-this-copy` — Only on the person's yes: work in this copied folder from now on, in place of the workspace it was copied from.
- `--port`
- [Shared options](#shared-options) — `--new-research`.

- Next — Open the link it prints for the person, once.

**Example**

```sh
alphalattice serve --no-browser --detach
```
