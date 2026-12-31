# Privacy and native usage reading

Last checked: 2026-12-29 against 0.3.3.1 at develop `1a1e5d1908a8ce9a1dc996c268b393d81b5b76ff`

Your data stays on your computer. This page says what leaves it, to whom, when nothing does, and how to
turn it all off.

## Is my data sent anywhere?

Not to us. AlphaLattice sends nothing to its makers, and your workspace, prices, research and backups stay on
your computer. Two things do leave it:

| What goes out | To whom | When |
| --- | --- | --- |
| Your questions, and what your agent reads to answer them, your positions included | Your agent app's model, under that app's own privacy terms | Whenever you talk to your agent |
| The symbols, companies, dates and search words of a request | The [data sources](third-party-and-data.md), such as Yahoo Finance for prices and the SEC for reported figures and filings. When Yahoo fails for the moment, the symbol of a US share goes to Market History for its daily closes | When you ask about a company, a fund or an index by name, and in work you agreed to, such as the daily update |

**When nothing goes to a data source:** when what the answer needs is already on your computer and up to date,
when a study is worked out, and whenever you have turned the network off.

**To turn it all off,** tell your agent "Turn AlphaLattice's network off", or do it in **Settings**. From then on
AlphaLattice answers from what is on your computer, until you turn it on again. Your agent app is a program of
its own: it still talks to its model, and it may search the web by itself.

Installing and upgrading download files from PyPI and GitHub. Anything else is sent only if you set up a
[trace export](#optional-trace-export) yourself.

### What changed in 0.3.3.1

Up to 0.3.3, AlphaLattice asked you once before it read anything from the network. From 0.3.3.1 on, a question
that names its companies, funds or indexes is itself the yes to read what is public of those names, for that
question alone. A workspace whose network you had turned off stays off, and so does one where you
had answered no to that question.

## What is kept of your agent's usage

The workspace Host accepts native agent OTLP on its existing authenticated loopback
socket. Before storage it discards prompt and tool text, bodies, opt-in attributes and
unknown fields. DuckLake keeps only numerical usage, times and attribution: conversation, session,
agent, goal and trial identifiers when provided, plus the vendor, event name, model,
reasoning effort, response id, agent role, parent agent id, and trace and span ids. Unplaced records
are counted; missing exports, counts, parents and member claims remain unmeasured.
Native observation grants no research or membership authority.
Only known native event and metric names are retained; other names become unplaced.
The authenticated workspace binds event identity and scopes session and trial readings.

## Workspace network and consent

Three things decide whether AlphaLattice goes to a data source: the question you ask, your yes to work that goes
on, and your own setting that turns the network off, which stands above both.

### A question that names its companies

Ask how a company, a fund or an index has done, and AlphaLattice reads the daily prices of the names in your
question from Yahoo without asking first. Ask what a company has reported or filed, or have a company added to
your data, and it also reads that company's reported figures and its list of filings from the SEC. Neither
source needs a key.

Three public things may be read beside them: the prices of SPY, the fund that follows the S&P 500, to compare
with; the SEC's public list of companies, to find the one you named; and, where you compare shares of two
countries, the exchange rate between their currencies.

When Yahoo fails for the moment, the daily closes of a US share may come from Market History
(`getmarkethistory.com`), which needs no key either. Only the symbol is sent, and the answer names the source.

The text of a filing is not read. A review reads it, and asks you before.

If a question names more than twenty companies whose prices are not on your computer, AlphaLattice reads none of
them and says so.

The answer says in one line what was read, and the record of activity names your question as the ground for it. The permission ends with
the answer. It is not saved, it opens nothing for a later question, and no daily update or background work runs on
it. What was read stays on your computer. A later question asks for the days that are missing. After a split or a
dividend it reads that company's prices again from their first day, since the earlier ones change with it.

Your own setting stands above it. With the network off, the answer says that it is off by your setting and how to
turn it on. If you stopped the reading of SEC filings alone, prices are still read and reported figures are not.
`ALPHALATTICE_NETWORK_DISABLED=1` and a research run's offline hold refuse it too.

### What it still asks

Your agent asks before a first use and the daily update, before it prepares a whole list, before helpers read
filings for you, and before it downloads a model outside a first use. It asks before it uses a source of your own
or one that needs a key, and before anything of yours is exported or shared.

At first use, it asks once, in the product's exact words:

> May AlphaLattice keep this workspace up to date until you say stop? Each day it downloads new market data and SEC filings, within 3 filings per company, 600 documents and 3 GB overall, and takes the changes an index makes to its own companies, naming them in that day's report and asking you only about an unusual one. Your agent reads the filings with up to three helpers, usually in under 10 minutes, on your own agent plan's usage. You can change any part by saying so, now or later. If you say no, this first use still finishes, asks before any helper reads, and no daily updates follow.

An app that starts no helpers is asked in its own words: there the same agent reads the filings itself.

Your relayed yes sets the default SEC acquisition consent, who reads the filings and the workspace network. It is your own continuing permission, separate from the first-use goal's 24-hour delegation. The delegation never overwrites your network setting, including a setting that keeps it off. A research run's offline hold and the operator's offline switch still take precedence.

A five-minute trial asks no question: your own request for it, such as "Show me a five-minute trial." or "Start the trial.", lets your agent open the network of the trial's own workspace, for its prices and up to 3 SEC filings for each stock it reviews. That lasts until the trial ends, at most 24 hours, and closes by itself. A question about the trial, or a sentence that asks for anything beside it, opens nothing, and the agent asks you. A setting of yours that keeps that network off stands.

An admitted network step reports `network_use`, with `under` naming whose setting allowed it and `words` giving the one-line disclosure. When a network step reports its `under`, activity records the same permission source.

### Turn the network off

Say "Turn AlphaLattice's network off" to your agent, or turn it off in **Settings**. Your stop also blocks SEC acquisition before its next request; a data update already fetching finishes its current stage unless its Task is cancelled. It also turns off the daily update that your yes at the first use turned on. A delegation cannot reopen your setting after that stop. A later change needs your decision again. Earlier inputs, Evidence and activity records remain available. Source and model terms are in [Downloads and data terms](third-party-and-data.md).

## Optional trace export

The Host keeps its history locally. To also send traces and metrics to an OTLP/HTTP backend, set `OTEL_EXPORTER_OTLP_ENDPOINT` to the collector's base URL in the Host process environment before starting the Host. The Host appends `/v1/traces` and `/v1/metrics` to that base. To use a specific URL, set `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` or `OTEL_EXPORTER_OTLP_METRICS_ENDPOINT` to the full URL. It takes precedence over the base URL. Use an HTTP or HTTPS URL without credentials or a query string. The metrics are the duration of each traced Host request (`http.server.request.duration`, by method and route). A request is traced when it writes or comes from an external client on a traced route; the Workbench's own polling reads open no trace, and the CLI's operations route is not traced. A point's exemplars carry the trace and span ids of sampled requests in it, so a slow point opens its trace. With no endpoint, the Host opens no export connection and records no metric. The workspace network control and the operator's offline switch still apply, including when the network is turned off after startup. While offline, the Host sends only to a receiver at a literal loopback address (`127.0.0.1` or another `127.x.x.x` address, or `::1`), and only while the workspace's own network control is on; such a send never uses a proxy, so it does not leave the machine. A host name, even `localhost`, is refused.

When a goal is submitted or abandoned, the Host also sends it to the traces address as one trace: the work, and under it each step its page shows, up to 500, with its name, its times and how it ended; the first of them says whether the goal was submitted (`alphalattice.goal.state` is `COMPLETE`) or abandoned (`ABANDONED`), and a step the goal left open is marked `alphalattice.left_open` and claims no end. It goes in one request once the Host is idle, so ending a work does not wait for the receiver, and stopping the Host waits at most half a second for it. A work the receiver took is not sent again, unless its answer came after the Host's log had closed; that work is sent again after the next start. One that did not arrive, because the receiver could not be reached, the network was off, or the work's own record could not be read just then, is sent again after the Host's next start. The log says what failed when a send raised an error, a work was too large, or the export was refused; a send the receiver did not take without an error, and a work whose record could not be read, write no log line. A work over 20 MB is left out whole, and the log says so. The names are OpenInference's (`openinference.span.kind`, `session.id`, `input.value`, `output.value`). What a step took and gave is content, so it is sent only with the setting below; without it a receiver still sees the steps' names, a strategy file's own among them. A work sent again has the same ids.

Any receiver of OpenTelemetry traces can take it, MLflow for one. MLflow takes traces, so before the Host starts name the traces address alone and the experiment they go to: `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://127.0.0.1:5000/v1/traces` and `OTEL_EXPORTER_OTLP_HEADERS=x-mlflow-experiment-id=1`.

Local command history keeps schema-typed inputs, including product identifiers and names resolved by their owners, and agent SELECT statements up to 2,000 characters, when the whole input line stays within 4,096 bytes; otherwise none of its values is kept. Other inputs and exported command inputs keep only field names.

`alphalattice script run <file.py>` keeps the script's file and what it printed, at most the first and last 32 KB of each and with credentials taken out, in the local history: as long as the research it was run for, or seven days where there was none, unless the setting `ALPHALATTICE_RETENTION_DAYS` sets another window. An agent reads both back with `record show`; the Workbench shows what was printed and never the code. The code reaches no report, export or span, and the printed text reaches an exported span only when content capture is switched on, as below.

Exported span attributes are checked for credentials and redacted. Prompt, message and result content is left out by default. Set `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=span_only` in the Host environment only if you choose to include content in exported spans. Credential redaction still applies when content is enabled. In a finished goal's steps, their names included, a file or folder of a computer is also taken out. A folder's name may hold spaces, so everything from where a path begins to the end of its line, or of the double quotes it stands in, reads `[path]`. Restart the Host to apply changes to export settings. The local history remains the record of truth.

## Native export and readings

Start the Host, then run `alphalattice session exporters --workspace <explicit-workspace>` to
print Claude Code's exporter environment and the Codex user-configuration lines. Only
after the person's yes, add `--configure-claude` to merge that environment into the
project's local Claude Code settings. Other project keys remain; no user settings are
opened. Codex's configuration is always printed for the person to apply. Run the command
again after a Host restart because its existing loopback port and credentials change.

No receiver component or extension download is needed: the Host decodes OTLP with its
installed protocol dependency and commits each accepted batch through StorePort, the
catalog's one writer. A repeated delivery of the same batch keeps the same event rows; a record sent again in a different batch becomes a new row. Vendor usage maps
to one GenAI reading; counter snapshots are not added to their corresponding events.
The same response's later observation replaces its counts. A trial's close records its
observed native sums in the log, or explicitly records UNMEASURED.

Research requires no product hook. Milestones and `alphalattice session usage` publish
snapshots of the exact bound conversation, with only explicit parent links. There is no
transcript token reader or polling timer. Reads are cached for ten seconds; failures
are named and do not stop research. No native tool command is parsed for a member key.
Existing keyed product submissions retain their original recorded authority, but
telemetry alone cannot attribute a Claude subagent to a committee member.

The Codex binding authorizer still reads only the bounded first `session_meta` record
to prove a thread's parent. It never reads turns or token records. Two other readings open
the same file at its start, each for one setting: the list of tools the app gave the session,
to find the one that starts helpers, and whether its first turn's sandbox may only read. Each
stops at that record, at most the sixteenth, and nothing a person or an agent wrote is kept,
returned or sent. This authorization
source is separate from observational lineage in the catalog. The product allocates no transcript-reading checkpoints.

Offline developer checks can still read explicitly supplied native evidence files to
verify recorded token counts and member-key evidence. These checks do not run in the
research Host, watch live conversations, or allocate transcript-reading checkpoints.

Counts and model time are observations, not billing or completion proof. Missing or
impossible numerical fields do not become a complete zero total; parent and child
totals are not combined as if their non-overlap had been proved.

## Privacy controls

Reading starts enabled. Either control disables it:

- The workspace's switch controls all Sessions bound to it. Add `#page=settings&row=usageReading` to the Workbench's address to open it. `alphalattice usage-reading show` reads this setting. Only a person changes it; an unreadable or invalid switch record reads as off.
- `alphalattice session bind --usage off` disables ingest matching that Session and its usage reading. Another Session cannot enable it. Automatic binding uses `--usage read`.

To change your Session's workspace, usage or roles, run `alphalattice session unbind`, then bind again with the explicit workspace. Unbind removes only your own record and keeps workspace history. See [native sessions](../../.agents/skills/alphalattice-research/references/native-visibility.md) for the binding contract. Earlier readings and product records remain, and neither control changes the native host's storage.

## Separate launch counter

A valid agent-session identifier permits the CLI to append a constant `1` to a temporary counter under `alphalattice-cli-launches/`. Help and schema launches count. This reads no session files and writes nothing to the research workspace. `--usage off` does not disable it; optional `session_launches` includes the current launch and is omitted if the identifier or writable counter is unavailable. See [CLI](cli.md).
