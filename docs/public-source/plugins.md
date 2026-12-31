# Write and verify a plugin
Last checked: 2026-12-29 against 0.3.3.1 at develop `1a1e5d1908a8ce9a1dc996c268b393d81b5b76ff`

AlphaLattice supports workspace factor plugins, workspace sources of data and
installed Evidence source plugins. A provider whose answers need code of your
own to read is under [Add a source of data](#add-a-source-of-data). The first
part uses the installed CLI to build a custom factor that
multiplies each session's dividend-adjusted close by its raw volume. Replace
`<dir>` with your workspace directory.

Evidence sources use the `alphalattice.evidence_sources` entry-point group.
The bundled `evidence.recorded` source reads the admitted library through the
Host. Factor scaffolding and fingerprint approval below apply to workspace
factors.

## Scaffold and verify

Both commands require a research workspace manifest. Without it they return
`plugin_new.workspace_absent` or `plugin_verify.workspace_absent`. To create a workspace,
start the Host in a new or empty folder, then scaffold the plugin in that
same folder. If this project has completed first use in another workspace,
add `--new-research` to `serve` only if you intend to start separate research.

```powershell
alphalattice --workspace "<dir>" serve --no-browser --detach
alphalattice --workspace "<dir>" plugin new my-factor
```

`plugin new` creates `plugins/my-factor/` with `plugin.json`, `my_factor.py`,
`sample.json` and `test_my_factor.py`. It refuses to overwrite an existing
plugin. Names start with a lowercase ASCII letter and may contain lowercase
ASCII letters, digits, hyphens, underscores and dots. Each dot separates
nonempty parts. Windows-reserved names are refused. Hyphens and dots in the
plugin name become underscores in the generated Python module name.

Keep the generated manifest and sample. Replace `my_factor.py` with this
implementation.

```python
def run(params, context):
    del context
    values = [
        [
            close * volume if close is not None and volume is not None else None
            for close, volume in zip(close_row, volume_row, strict=True)
        ]
        for close_row, volume_row in zip(params["close"], params["volume"], strict=True)
    ]
    return {"dates": list(params["dates"]), "values": values}
```

```powershell
alphalattice --workspace "<dir>" plugin verify my-factor
```

Once the workspace exists, authoring works with the Host stopped. Verify reads the named plugin
directly, so you can run it before enabling or approving the plugin. A
`PASSED` answer includes the `fingerprint` and the checks in `passed`. A
`FAILED` answer gives the first failure in `failed.check`, `failed.code`,
`failed.what` and `failed.change`. Make the change and verify again.

## Tune a model on its training days

`alphalattice model new NAME --like tuned-ranker` writes a ridge ranker that tunes with
scikit-learn's `RandomizedSearchCV`. `day.folds(n)` gives row indices for expanding training and
validation blocks of whole sessions. A label ends at the open `ahead + 1` sessions after its row.
Its last price must precede the training or validation boundary. The starter uses three folds,
one thread and a fixed seed.

The search uses data from before the first judged session. Judged refits use the same
`day.fixed_settings` and report when those settings were chosen. Each scheduled live fit can
search again. The fit keeps up to 4 KB describing the settings it tried, the chosen and first
settings' validation scores, and up to three alternatives from the starter. The judge counts one
try for the file. Read the saved reports with `model show --trial ID` or
`strategy show --trial ID`. If the search reaches its time or memory limit, lower `n_iter`
(`TRIES` in the starter).

## The custom-factor slot

AlphaLattice does not pick up a factor because its folder is there. It runs only the names you list in the
workspace's `plugins.toml`, each with the fingerprint that Verify returned: see
[Enable and approve](#enable-and-approve). A factor that is a formula needs no plugin, only a
[formula](formula-factors.md).

Research refers to this factor with `formula_ref` set to
`factor.plugin.my-factor`. It runs once over the build's whole session and
listing slice. The manifest must declare `READ_ONLY` and require `dates` and
`symbols` on input and `dates` and `values` on output.

| Field | Shape |
| --- | --- |
| `dates` | Input array of ISO dates in ascending session order. |
| `symbols` | Input array of listing identifiers in the slice's column order. |
| `close`, `volume` | Input arrays of rows. Each row holds a number or `null` for each listing. `close` is the close adjusted for later splits and dividends, computed from the stored prices (a workspace made by 0.2.15.2 or earlier keeps the provider's own), and `volume` is raw volume. |
| Returned `dates` | The input dates in exactly the same order. |
| Returned `values` | One row per date and one cell per listing in the input column order. Return finite numbers or `None` for undefined cells. `None` becomes JSON `null`. |

The slot supplies the fields you mark as required in `input_schema`. Besides
`close` and `volume`, it recognizes `open_raw`, `high_raw`, `low_raw`,
`close_raw`, `volume_raw`, `open_split_adjusted`, `high_split_adjusted`,
`low_split_adjusted`, `close_split_adjusted` and `provider_adjusted_close` by
their own names. To request another supported field, add its nullable
number-matrix schema and include it in `required`. Keep the output axes even
when a value is missing. Research checks the schemas and rejects an answer
whose dates or matrix dimensions differ from its input slice before it
records any values.

Research checks its own column-buffer budget before it runs the factor. The
check includes memory used to decode the slice. If research returns
`feature_research.new_column_buffer_budget_exceeded`, use a smaller slice or
request fewer source fields. The plugin lease governs the guarded child.

### The sample slice

The generated `sample.json` has 12 weekday dates and three sample symbols.
Use at least four dates and a different number of symbols for a replacement
sample. Keep the fields and row shapes declared in your manifest. The
prefix check shortens each top-level array whose length matches the date
count. Different axis lengths keep the symbols intact.

Verify runs the same sample twice for determinism and cancels a guarded run
to check it ends within one second. It then removes the last three sessions
and compares the retained values
with the same dates in the full answer. Compute each value from that session
and earlier ones. Verify runs with network disabled, even if the manifest
declares network access for future use.

## Manifest, contract and lease

The workspace manifest is `plugins/<name>/plugin.json`. Set `entry` to
`<module>:<callable>` and list the entry module and all plugin-owned source
files in `files`. Use paths relative to the manifest directory with forward
slashes. Keep those paths inside the directory and free of links. The
scaffold sets `entry` to `my_factor:run`. The callable takes `params` and
`context`, and returns a JSON-shaped answer object.

The Host constructs an `ActionSpec` from the manifest and the verified
plugin identity.

| `ActionSpec` field | Meaning |
| --- | --- |
| `capability_id`, `plugin_id` | The workspace plugin's name for both fields. |
| `code_role_hash` | The tagged BLAKE3 fingerprint of the name, entry, manifest and listed files. |
| `effect_mode` | The declaration of what the capability can change. |
| `execution_mode` | `SANDBOX_SUBPROCESS` for workspace plugins, and for Evidence sources and agent hosts, bundled or installed. Other built-in capabilities use `TRUSTED_POOL`. |
| `lease` | The resources and network permission declared for one run. |
| `input_schema`, `output_schema` | The JSON Schemas of the inputs and answer. Use schemas whose references resolve locally without fetching remote resources. |
| `inputs` | Optional catalog table names, empty by default. |
| `as_of_param` | Optional parameter name for catalog callers that supply a date. Leave it unset for workspace custom factors and use the slice's `dates`. Verify and the custom-factor slot supply no date for injection. |
| `schema_version` | The record schema version, currently `"1"` by default. |

Set `effect_mode`, `lease`, `input_schema`, `output_schema`, `entry` and
`files` in the manifest. Keep the scaffold defaults for the custom-factor
example. The Host sets the identifiers, fingerprint and execution mode.

The lease gives positive `memory_bytes`, `threads` and `timeout_ms`, with
optional `network` defaulting to `false`. The scaffold starts at 512 MiB,
one thread and 30 seconds. The guarded child applies the thread budget to
native libraries. An `ExecutionContext` carries the invocation and catalog
snapshot IDs, the read-only data root, `staging_dir`, the lease, priority and
the speculative flag. The example needs only `params`.

## Staging, commit and effects

| Effect mode | Meaning |
| --- | --- |
| `READ_ONLY` | Computes an answer without publishing an artifact or changing the ledger. The custom-factor slot uses this mode and records approved values through the research owner. |
| `STAGING_WRITE` | Prepares output for the Host to validate and commit. |
| `LEDGER_COMMIT` | Declares a data-layer write. Direct `plugin run` refuses this effect. |

Return the answer from `run`. A guarded child stages the returned JSON.
Write any scratch file only inside `context.staging_dir` and use direct
paths. For a supported staging write, the Host checks the answer and staged
files, rechecks the declared input versions and publishes the result with
its receipt. The Host owns the commit. Verify uses temporary staging and
publishes no workspace result. Workspace custom factors run through research.
Direct `plugin run` currently executes built-in capabilities.

## Enable and approve

Copy the verified fingerprint into the workspace's `plugins.toml` under
`[enabled]`. Add the key to the existing table if it already exists, and
replace the placeholder with the full `blake3:…` value that Verify returned.

```toml
[enabled]
"my-factor" = "<fingerprint-from-verify>"
```

The Host uses the explicit names and fingerprints in this table. Leaving
out the file or the entry leaves the plugin disabled. Stop and start the Host
once the table is saved: `plugin list` shows the plugin from then on.
Enablement alone gives no approval. A person confirms the plugin name and exact fingerprint for
the requested effects. Confirm `result` for a staging write or custom-factor
results, `network` for a lease that grants network, and `data_layer` for a
ledger write. A read-only invocation that records no result and has network
disabled needs no effect approval. An attended request can ask for approval.
A background request with missing approval is refused.

Edits to the manifest or any listed source file change the fingerprint. Run
Verify again, update the pin, and have the person confirm the new fingerprint
before recording results or using any other effect that needs approval.
An approval covers only the effects it names.

## Add a source of data

Write one when a provider's answers need code of your own to read; it is not
the place to begin. A source is one declaration and one function. The declaration says what the
rows are and which addresses are asked. The function asks and hands the rows
over. The Host holds the addresses, the pace, the limits and the person's key,
so none of them depends on what the function does.

```powershell
alphalattice --workspace "<dir>" plugin new my-prices --kind data
```

This writes a source that passes `plugin verify` as it stands, with a made-up
answer beside it in `recorded.json`. Change three files, then record and
verify.

1. In `plugin.json`, fill in `source` from the table below.
2. In the module, write `fetch(ask, get)`.
3. In `sample.json`, name a few things the provider holds and a short range of
   days. For prices, choose a company and days with a split in them.

```python
def fetch(ask, get):
    rows = []
    for name in ask.names:
        body = get(
            "https://api.example.com/daily",
            symbol=name.lower(),
            start=ask.first_day,
            end=ask.last_day,
        )
        if body is None:  # the provider does not hold this name
            continue
        for bar in body["bars"]:
            rows.append(
                {
                    "name": name,
                    "day": bar["date"],
                    "open": bar["o"],
                    "high": bar["h"],
                    "low": bar["l"],
                    "close": bar["c"],
                    "volume": bar["v"],
                    "split": bar["split"],
                    "dividend": bar["dividend"],
                }
            )
    return rows
```

`get(url, name=value)` answers what the provider's JSON holds, or its text for
another type. It reads each following page by itself where `pages` is declared
and then answers the list of pages. A login page, a rate limit, a redirect or
any other answer that is no answer ends the run by name, so the function never
has to look for one. Return the figures as the provider wrote them. Fill,
adjust and drop nothing.

```powershell
alphalattice --workspace "<dir>" plugin record my-prices
alphalattice --workspace "<dir>" plugin verify my-prices
```

`plugin record` is the one step that asks the real addresses before the source
is enabled. It names them first, needs the workspace's network open and writes
the answers to `recorded.json` without the key. `plugin verify` runs the
function again from that file and never uses the network. Then enable it with
the fingerprint, as above. Save what to ask for in `params.json`, in the form of
`sample.json`: the names, the first day and the last.
`plugin run my-prices --params "@params.json"` asks the person to confirm
that fingerprint for `network` and `result`, and reads the workspace's network
setting again as each request leaves.

### The person's key

A key belongs to the one host it is sent to, and its variable's name says so:
`ALPHALATTICE_KEY_` and the host in capitals, a dot as one underscore and a
hyphen as two. The key for `api.tiingo.com` is
`ALPHALATTICE_KEY_API_TIINGO_COM`. The person sets it where AlphaLattice
starts, and by that says where the key may go. A source cannot name a variable,
so it can ask for no other secret. A provider's own name for the key, such as
`TIINGO_API_KEY`, is not read. The Host adds the key to that host's requests
alone; the function never sees it.

### Terms for files and endpoints

For a configured source, open `source.terms.page` in the plugin's `plugin.json`.
Use the terms of the OpenBB vendor named by `source.library.openbb.provider`, or
the exchange named in the plugin's CCXT `candles` call. For AKShare, check the
upstream sites for `stock_zh_a_hist_tx` and `stock_history_dividend_detail`
against the hosts declared in `source.reach`. For your own endpoint, use its
owner's terms. For a file, consult the original data provider's terms.

### Let a library do the asking

Where a library already reads the provider, a source needs no code that asks.
It names the library, and a map of ours turns what the library answers into
rows. Three come with AlphaLattice:

| Library | Its module here | What it reads |
| --- | --- | --- |
| [OpenBB](https://docs.openbb.co) | `openbb` | Prices, splits, dividends and series of the vendors and public offices it has a provider for |
| [akshare](https://akshare.akfamily.xyz) | `akshare` | Daily prices, splits and dividends of Shanghai, Shenzhen and Beijing |
| [ccxt](https://docs.ccxt.com) | `ccxt` | Daily candles of the coin exchanges |

Write the source as above, add `library` to `source` in `plugin.json`, and make
the module this short:

```python
from alphalattice.protocols.plugin_contract.openbb import fetch
```

For OpenBB the declaration says which vendor and which of its standard models.
One map reads them all, so another vendor changes these lines and no code:

```json
"library": {
  "packages": ["openbb-core==2.0.1", "openbb-fred==2.0.0"],
  "sends_by": "python",
  "openbb": {"provider": "fred", "model": "FredSeries"}
},
"key": {"host": "api.stlouisfed.org", "name": "fred_api_key", "location": "library"}
```

akshare's module gives the same `fetch`, with `actions` declared `apart`. For
ccxt the module names the exchange:

```python
from alphalattice.protocols.plugin_contract.ccxt import candles


def fetch(ask, get):
    return candles(ask, get, "kraken", at_once=300)
```

A pair the exchange does not have, or a day it does not answer, has no row.

```powershell
alphalattice --workspace "<dir>" plugin library my-prices
```

This asks PyPI what the library takes and installs nothing. It answers with the
question for the person: which packages, how large, and which hosts will be
asked. After their yes, the same command with `--confirm PLAN` (the plan the
command printed), `--person-said` and `--asked` installs them at exactly those
versions, into an environment under the data root and never into AlphaLattice's
own. Sources that declare the same packages share it.

The library runs in a process of its own. That process reaches only the hosts
in `reach`, through a gate that counts its connections, bytes and seconds
against `limits`. The key goes to that process alone, by the setting that
`key.name` gives with `location` as `library`, and is taken out of every error
and kept answer. A library that is given a key may name only that key's host in
`reach`. No library's process starts while the workspace's network is off. One
that sends through native code can go around the gate if it ignores the proxy it
is given. Declare it as `native`: the question then tells the person so, before
anything is installed.

### Read a file of your own

A CSV of your own is a source too. Nothing is asked and nothing is sent. Name the file in place of
an address and, in `columns`, which of its columns is which of ours, ours first:

```json
"source": {
  "serves": "prices",
  "names": "tickers as in the file",
  "file": "C:/Books/Mine/prices.csv",
  "answers": "text/csv",
  "columns": {"name": "Ticker", "day": "Trade Date", "close": "Adj Close", "volume": null},
  "public_on": "close",
  "may_change": "never",
  "market": {"calendar": "XNYS", "currency": "USD"},
  "prices_are": "split_adjusted",
  "volume_is": "shares",
  "actions": "none"
}
```

Its module is one line:

```python
from alphalattice.protocols.plugin_contract.csv_file import fetch
```

`columns` works for every source, so a `fetch` can hand over a provider's rows as they are. A
column left out goes by our own name, and `null` says that a file has no volume. A day is written
year first, `2026-08-03`. The file stands on this computer. On Windows a file on a
network share is not read; elsewhere a folder you have joined counts as this computer's.

### Read a database of your own

“My prices are in my own database. Can you read them for me?”

A database source runs one declared, read-only SELECT against SQLite, PostgreSQL or MySQL.
It records prices or series rows through the usual data source workflow. Use one declaration
per kind of row. For example, put this in the source section of a data plugin manifest.

~~~json
{
  "serves": "series",
  "names": "as asked",
  "public_on": 1,
  "may_change": "versions",
  "database": {
    "engine": "sqlite",
    "file": "D:/data/rates.sqlite",
    "select": "SELECT ticker, CAST(observed_on AS DATE) AS day, rate FROM source.main.rates WHERE ticker = ANY($names) AND CAST(observed_on AS DATE) BETWEEN $first_day AND $last_day"
  },
  "columns": { "name": "ticker", "value": "rate" }
}
~~~

The plugin module has one line.

~~~python
from alphalattice.protocols.plugin_contract.database_source import fetch
~~~

Use the `source` catalog in the SELECT. For SQLite its schema is `main`. PostgreSQL commonly uses
`public`. Bind names with `ANY($names)` and dates with `$first_day` and `$last_day`. If the SELECT
has none of those parameters, it needs `"whole": true`. Give the database an index on name and day
if scans need it. The limits apply to the run and returned rows, not to the engine’s scan. The
defaults are 100,000 rows, 16 MiB and 120 seconds. Only the declared row columns are recorded.
A run that crosses a bound publishes no rows. If a single cell exceeds the byte limit, the
refusal names its column.

The Host reads a copy of a standalone SQLite file up to 4 GiB and never opens the original in
SQLite. Close the writer or export from your own SQLite connection with
`VACUUM INTO 'source-copy.sqlite'` if a journal is active. Export just the needed tables when the
file is too large.

For PostgreSQL or MySQL, replace `file` with `host`, `port` and `database`, and set `engine` to
`postgres` or `mysql`. Set the Host key variable for that host to `user:password` in its process
environment. Keep that value out of the plugin, command line and conversation. Use the host-variable naming rule above. Remote connections verify TLS by default.
Use `"encrypted": false` only when the person approves an unencrypted connection. Loopback
connections default to no TLS. MySQL uses `127.0.0.1` when the declaration says `localhost`.

Run `plugin library NAME` for PostgreSQL or MySQL. It plans just the matching scanner wheel and
gives the person its size before installation. SQLite already has its scanner. Run
`plugin record NAME`, have the person answer the request for this fingerprint, then repeat
`plugin record NAME` and use `plugin verify NAME`. Verification reads the recording offline.
The usual source tables and `source forget` work with these rows.

Return dates, numbers or text. The SELECT and the database session use the price market’s zone
or the series’ declared `zone`. That zone also determines the day of a zoned timestamp.
For a timestamp without a zone, return the intended day with
`CAST(clock AS DATE)` or attach its actual zone with `clock AT TIME ZONE 'America/New_York'`.
A publication timestamp in a series keeps its instant.

SQLite and PostgreSQL were exercised against local databases. The MySQL path has no live-server
verification. The packaged MySQL 5.5 server predates the required read-only transaction mode.

### Ask what your sources brought

Whatever brought them, prices are asked by the same columns, and so are series:

```powershell
alphalattice --workspace "<dir>" data ask "SELECT source, symbol, day, close, currency, prices_are FROM source_price ORDER BY symbol, day"
```

| View | One row |
| --- | --- |
| `source_price` | A source, a name and a day: the price, its volume and what that counts, a split or dividend of that day, the currency, `prices_are`, and when it was public. |
| `source_value` | A source, a series, a day and a release: the value, its unit, when it was public and when a later release replaced it. |
| `source_row` | A row that no form describes, in the source's own columns as JSON. |

Use the same SELECT with `data take` to export the rows. `data show` lists the columns.
Factor, model and strategy studies continue to use the workspace's prepared market
data. Use these views to inspect or export the rows from a custom source.

- **What a source has beyond these columns** stands in `beside`, under its own names, and in
  `beside_action`, by `split` and `dividend`, for one told apart from the price. What it lacks is
  empty.
- **Two sources are never set side by side unawares.** Where the ones you ask about are adjusted
  differently, or stand in different currencies, the answer says which is which.
- **A row that a source corrects later** stands once, with the newest figures, `corrected`, and
  `read_at`, the reading that brought them. So does a day whose split or dividend is corrected, or
  told only after its price was. If a later reading covers that name and day and omits the
  price, split, or dividend, its value is empty and `ended_at` gives the time of that reading.
  Judge it from `known_day`.
- **One name on two markets** is two things: `market` tells them apart.
- **A row the form does not take** is left out, and the run's answer names it with its day, what
  it held and why. A day still open is one of them. `plugin verify` fails on a row that is the
  source's own fault.
- **A bar is a day's.** Shorter ones are not taken yet: prices whose days have an hour, or whose
  `bar` is not `1d`, are left out and named.

### Forget a source

```powershell
alphalattice --workspace "<dir>" source forget my-prices
```

This says how many files the source brought, the sample in `recorded.json` among
them, and how many backups hold them, and asks the person. The question ends with
a mark of its own, and their yes is good for that question alone. On it every row the source brought is
deleted, from the workspace and from each backup, and every backup can still be
restored. The
library installed for it goes too, unless another source uses it. What was
worked out from the rows stays, and so do the source's declaration and code.

### What a source declares

| Field | What it says |
| --- | --- |
| `serves` | `prices` or `series`. |
| `names` | In a sentence, how a name is spelled there. |
| `market` | For prices: `calendar`, a code of the exchange_calendars package such as `XNYS`, `XSHG` or `24/7`, and `currency`. |
| `prices_are` | For prices: `raw`, `split_adjusted`, or `adjusted` for splits and dividends both. |
| `volume_is` | For prices: `shares`, `lots`, `coins` or `money`. |
| `actions` | For prices: splits and dividends come `with` each price, `apart` in a second call where `ask.part` is `actions`, or not at all, `none`. With `none` the prices are for looking at only: a split in them reads as a fall, and each answer says so. |
| `public_on` | When a value was public: `close` of its day, a number of days after its day, or, for a series, the row's own `public` day (`field`). |
| `may_change` | `never`, or `versions` where the provider revises a value. |
| `columns` | Which of the source's columns is which of ours, ours first. |
| `file` | Your own CSV, by its whole path, in place of `reach`, `pace` and `terms`. |
| `unit`, `currency` | For a series: what its values count, where no column named `unit` or `currency` says so. `unit` is a name of 2 to 32 characters, in lower-case letters and underscores, such as `count`, `percent` or `index_points`; any name of that form is accepted. Money also names its currency. A series that says no unit is kept in its own columns. |
| `zone` | For a series: the time zone of its `public` days and times, such as `America/New_York`. With none, a day is public once it has ended everywhere, and a time with no zone of its own is refused. |
| `reach` | The exact hosts that are asked, over HTTPS. No pattern. |
| `pace` | The most requests a second, from 0.01 to 50. Where several sources ask one host at once, the slowest pace holds for all of them. |
| `key` | The person's own key: the `host` of `reach` it goes to, which may be left out where there is one, and the `name` and `location` (`query`, `header` or `cookie`) it is sent as. A library's has `location` `library`, and its host is then all of `reach`. |
| `library` | The library that asks, where one does: its `packages`, each at one exact version, the `python` it needs, `sends_by` (`python` or `native`) and, for OpenBB, `openbb` with its `provider`, `model` and what else it is asked in `asks`. |
| `answers` | The type of every answer, `application/json` unless declared. |
| `absent` | Statuses that say a name is not held, 404 unless declared. Never 401, 403, 407 or 429, which a wrong key or too many requests give. |
| `no_value` | What the provider writes where a value is missing, such as `"."`. |
| `pages` | How the next page is asked for, in dlt's words: `offset`, `page_number`, `cursor`, `json_link`, `header_link` or `header_cursor`. |
| `limits` | The most one run may use: `requests`, `bytes` and `seconds`. |
| `terms` | The provider's terms: their `page`, and `may_keep`, whether its rows may be kept. Your own source is kept like any other: its terms are between you and the provider. |

Rows of prices have `name`, `day`, `open`, `high`, `low`, `close` and `volume`,
and `split` and `dividend` where they come with the price. Rows of a series have
`name`, `day` and `value`, and `public`, a day or a time, where `public_on` is
`field`. Either may say its own `currency`, a series its `unit`, and a price its `bar`. The Host
adds when each row was public.

What a run brings is kept with the workspace, under the source's name and
fingerprint, one file for each kind of row, and the answer shows its first rows
and the SELECT that reads them. When the source changes or goes, its rows stay.
`plugin list` says that they are not kept up, the last day the source brought any
and, where the change is on record, since which day. **Data** in the Workbench
lists each kind with whose it is and the day it goes to. Rows kept before their
kind was recorded stand in `source_row`. No factor, model or
strategy reads any of them.

### When a source is refused

| Code | What to change |
| --- | --- |
| `task_control.source_request_invalid` | Call `get` with an address and plain query values. |
| `task_control.source_host_refused` | Ask only the hosts in `reach`, over HTTPS. |
| `task_control.source_redirected` | Ask the address it was sent to, and put its host in `reach`. |
| `task_control.source_rate_limited` | Lower `pace` and run it later. |
| `task_control.source_status_refused` | Correct the request. A status that says a name is not held goes in `absent`. |
| `task_control.source_type_refused` | It may be a login page. Correct the request, or `answers`. |
| `task_control.source_limit_reached` | Ask for less, or raise the limit in `limits`. |
| `task_control.source_network_closed` | The person opens the workspace's network; `network show` says who decides. |
| `task_control.source_key_absent` | The person sets the variable it names to their key for that host, of at least 8 characters, where AlphaLattice starts. |
| `task_control.source_unreachable` | Run it again. Nothing is asked again by itself. |
| `task_control.source_library_absent` | The library a source is read by is not installed here. Run `plugin library`: it says what the library takes from PyPI, and installs it on the person's yes. |
| `task_control.source_library_replanned` | The plan has changed since the question was asked. Run `plugin library` again and ask about the plan it gives now. |
| `task_control.source_library_unmade` | uv could not find or install the packages, and its last words are in the answer. Correct `library.packages`, or run it again. |
| `task_control.source_library_failed` | The library a source is read by says what went wrong. Correct what is asked, or the key, or run it again later. |
| `task_control.source_not_recorded` | Run `plugin record` again, then verify. Where `recorded.json` is a link, remove it yourself first. |
| `task_control.source_row_not_asked` | Return only the names and days in `ask`. |
| `task_control.source_rows_invalid` | Return each row with the columns it must have, once for each name and day. Correct what the answer names, or which column `columns` says is which. |
| `task_control.source_file_unread` | Name in `file` a CSV that stands here, by its whole path. |
| `task_control.source_database_file` | Give `database.file` the full path to a readable local SQLite file. |
| `task_control.source_database_format` | Point the declaration to a valid, standalone SQLite database. |
| `task_control.source_database_snapshot` | Close the writer, or give the source a standalone copy made with `VACUUM INTO`. |
| `task_control.source_database_copy_limit` | Export the required tables to a SQLite file no larger than 4 GiB. |
| `task_control.source_database_parameters` | Use only `$names`, `$first_day` and `$last_day` as bind parameters. |
| `task_control.source_database_whole` | Bind names or dates. Declare `"whole": true` if you intend to read the whole table. |
| `task_control.source_database_statement` | Give `database.select` one valid `SELECT` statement. |
| `task_control.source_database_surface` | Query tables in the `source` catalog using ordinary SELECT expressions and conversions. |
| `task_control.source_database_password` | Check the database login in the Host key environment variable. |
| `task_control.source_database_tls` | Check that the server presents a trusted certificate for the declared hostname. |
| `task_control.source_database_table` | Check the schema and table in the declared database. |
| `task_control.source_database_column` | Give each selected column an unambiguous name and match it in the `columns` map. |
| `task_control.source_database_types` | Convert the result columns to dates, numbers or text in the SELECT. |
| `task_control.source_database_naive` | Return the existing business date with `CAST(clock AS DATE)`, or assign the timestamp its actual zone with `AT TIME ZONE`. |
| `task_control.source_database_day_zone` | Declare the series' `zone` or return a `DATE` from the SELECT. |
| `task_control.source_database_secret_result` | Exclude results that contain the login credential, including any column aliases containing it. |
| `task_control.source_database_limit` | Request fewer names or days. If the refusal names an oversized column, shorten or omit it. |
| `task_control.source_database_read` | Check the declared database and SELECT, then retry the read. |
| `task_control.source_market_unknown` | Give `market.calendar` a code the package has. |
| `plugin_verify.source_empty` | Name something the provider holds in `sample.json`, then record again. |
| `plugin_verify.changed_form_accepted` | Read what must be there by its name, never with a default. |
| `plugin_verify.key_recorded` | Delete `recorded.json` and record again. |
| `plugin_verify.market_closed` | Name the market the prices are made in, and give each day as that market counts it. |
| `plugin_verify.split_contradicts` | Correct `prices_are`, or ask for the prices it declares. |

Where the recording has no split, a passing verify names `splits` under
`unproved`: nothing yet shows that `prices_are` is true.

## Installed Evidence sources

Register an installed source under the Evidence entry-point group in its
distribution's `pyproject.toml`.

```toml
[project.entry-points."alphalattice.evidence_sources"]
"acme.archive" = "acme_archive.source:read"
```

Ship `acme_archive/plugin.json` and all declared source files with the
distribution. The entry point names the callable. The manifest supplies the
schemas, offline lease and source paths relative to `acme_archive`.

`read(params, context)` receives the review's ordered, versioned reads and
the Host's admitted material for each unit. Select within each unit's
issuer and cutoff bounds. Return one result per unit in the same order
with that unit's supplied material references. The Host checks and
publishes each unit through its Evidence owner. The installed recorded
source uses this contract for local recorded documents.

The built-in SEC EDGAR source selects filings and normalizes Companyfacts
in the guarded child. The Host enforces SEC consent and limits, fetches
the admitted resources, and commits each filing.

A user-installed entry needs a workspace fingerprint pin and the person's
approval for recorded results. The Evidence lease keeps the network off.

## Imports and runtime guards

Import from Python's standard library, the installed environment or the
plugin's files declared in the manifest. Use dependencies present in the
environment that will run the plugin. Undeclared workspace helpers and
modules found only outside that environment are outside the import boundary.
Keep all computation in `run` without starting child processes or forking.

On macOS the guards are best-effort. They use Python auditing and import
checks, POSIX CPU and open-file limits, redirected home and temporary
folders, and a supervised process group with sampled resident memory.
Use code you trust. These guards catch accidental violations and provide no
security boundary for hostile code.

## Verify failures

| `failed.code` | `failed.check` | What to change |
| --- | --- | --- |
| `plugin_verify.name_invalid` | `schema` | Choose a name that follows the scaffold naming rules. |
| `plugin_verify.manifest_invalid` | `schema` | Use the generated manifest as a model. Check the effect, lease, schemas, entry and listed files. Keep the files inside the plugin directory. |
| `plugin_verify.sample_unreadable` | `schema` | Put a readable JSON object in `sample.json` inside the plugin folder. Use a direct path. |
| `plugin_verify.sample_invalid` | `schema` | Match the sample keys and value types to `input_schema`, or correct the declaration. |
| `plugin_verify.output_invalid` | `schema` | Return a JSON object matching `output_schema`, or correct the declaration. |
| `plugin_verify.import_outside_environment` | `schema` | Use an installed module or include the helper's file in the manifest. |
| `plugin_verify.failed` | `schema` | Fix the reported exception or return a serializable answer. Rerun `plugin verify <name>` with the installed CLI to repeat the generated test's check. |
| `plugin_verify.network` | `network` | Remove network calls from the verified computation and use the supplied inputs. Verify always disables network. |
| `plugin_verify.subprocess` | `network` | Perform the work in the plugin process without spawning or forking. |
| `plugin_verify.write_outside_staging` | `write_outside_staging` | Return the answer and keep any file writes inside `context.staging_dir`, with direct paths. |
| `plugin_verify.nondeterministic` | `deterministic` | Answer from the supplied input in stable order and types. Remove clock, unseeded randomness and unordered iteration from the result. |
| `plugin_verify.memory_cap` | `memory_cap` | Compare the bytes the run held with the bytes the lease declares, which the refusal names. Reduce memory use, or raise `lease.memory_bytes` in `plugin.json`. |
| `plugin_verify.timeout` | `memory_cap` | Reduce runtime or raise `lease.timeout_ms` for the required workload. |
| `plugin_verify.cancel_unproved` | `cancel` | Rerun Verify. If it recurs, report the system where the guarded run could not be observed. |
| `plugin_verify.cancel_slow` | `cancel` | Remove threads, processes or native work that outlive `run`. |
| `plugin_verify.look_ahead` | `look_ahead` | Derive each value from that session and earlier sessions. Remove centered windows, future shifts and whole-slice normalization. |
| `plugin_verify.look_ahead_unproved` | `look_ahead` | Give the sample at least four sessions and a different number of symbols. Return the supplied dates exactly and one output row per date. |
| `task_control.plugin_guard_unavailable` | `schema` | Run under standard CPython with its audit hook available. |
| `task_control.plugin_confinement_failed` | `schema` | Rerun and report the system if the guard still cannot start. |
| `task_control.plugin_staging_unlabelable` | `schema` | On Windows, run as the account that owns the workspace folder, with the right to change its permissions. |
| `task_control.plugin_staging_label_uncleared` | `schema` | On Windows, run as the account that owns the workspace folder, with the right to read and change its permissions. |
| `task_control.plugin_staging_unentered` | `schema` | Move the workspace to a shorter folder, or enable Windows long paths. |
| `task_control.plugin_staging_unproved` | `schema` | Replace the link in the workspace's staging folder with a folder and rerun. |
| `task_control.plugin_child_unanswered` | `schema` | Rerun and report the system if the child still exits without a valid answer. |

A refusal without `failed.check` can occur before Verify answers. Use the
command's refusal code. `local_client.plugin_unavailable` means the CLI lacks
the plugin command binding. An unexpected file or value error can carry the
shared `plugin_new.refused` incident prefix even on the Verify command.

See [CLI](cli.md#installed-capabilities) for listing and running built-in
capabilities, and [Extending](extending.md) for other extension options.
