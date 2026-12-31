# Research dependencies and results
Last checked: 2026-12-28 against 0.3.3 at develop `92931ecdad2b8684efcf76f305608dbb3f691273`

State the question you want answered. A prepared workspace or installed strategy starts from its strategy controls; new Factor, Alpha, Risk or Portfolio exploration follows the dependencies below. The [research-agent guide](../../AGENTS.md#choose-the-path-by-intent) owns the steps your agent takes from `workspace show` and each answer's offered requests.

Factor studies screen returns over 1, 5 or 21 trading sessions, with 1 as the default.
To study a roughly monthly holding period, set `factor.prediction_horizon_sessions`
to `21` in the declaration from `alphalattice study controls`. The report uses that
horizon, accounts for overlapping returns and adjusts for the full factor family.

The studies follow one another, and each reads what the one before it published:

1. **Research input:** the prices, members and sectors of the list, fixed for the study.
2. **Factor:** which signals predicted the returns that followed.
3. **Curation and handoff:** which of them go on, and why.
4. **Alpha:** a model of the factors kept.
5. **Portfolio:** holdings from the model's scores.
6. **Evidence and CRO:** the holdings against their companies' filings.

**Risk** reads the same input beside them. Portfolio reads Risk where its allocation asks for it.

## Before writing a research script

Use the Python environment from the AlphaLattice install. Consult the
[script library list](../../src/alphalattice/foundation/resources/script-libraries.json)
for a library's import name and purpose. This is the list checked in the installed release.

<!-- script-libraries -->

Keep the tool calls and outputs needed to reproduce your work. Report how many variants
your script compared before presenting a result for a formal verdict.

## Choose the research question

A first use on the Nasdaq-100 covers that list alone. A new research workspace covers the S&P 500, the Nasdaq-100 and the Dow (DJIA) together.

Preparation and updates can publish immutable inputs. Each study retains its input, evaluated sessions, decision cutoff, method and execution bounds; newer data does not revise an earlier result. Controls show completed prerequisites, gaps and offered choices. An available study is not automatically the selected one.

| Question | Required evidence and expected answer |
| --- | --- |
| Does this Factor warrant further study? | Research input; coverage, screening and factor evidence |
| Does its Alpha candidate predict? | Curated Factor evidence and its handoff; scores, folds, support, comparisons and limits |
| What Risk does the input support? | The same research input, alongside Factor and Alpha; diagnostics and support |
| What book does this candidate produce? | Completed Factor-handoff Alpha and an explicit candidate; compatible Risk when the allocation rule reads it |
| What challenges that book? | Completed book; cited Evidence findings followed by a CRO assessment |
| Does a formula change the research result? | Compatible completed Factor-handoff Alpha, or a Portfolio built on it; a [formula trial](formula-factors.md#trial-and-review) |

Read Factor coverage, evidence class and `reason_codes` before curation, and Alpha's support before drafting a book. The reason code `DIRECTIONALLY_POSITIVE_NOT_BY_CONFIRMED` always means positive direction without confirmation at the study's false-discovery threshold. Newly classified evidence puts it in `DIRECTIONAL_NOT_CONFIRMED` and keeps `POSITIVE_OOS_EVIDENCE` for confirmed direction; a study saved before that class keeps it under `POSITIVE_OOS_EVIDENCE`. The curation receipt and exact Factor Task remain in the handoff lineage; this research does not activate the daily factor catalog. Family qualification covers the declared development family and nominated candidates, preserving other attempts. A favorable study alone does not qualify an installed strategy.

Alpha family qualification includes a positive direction in `POSITIVE_OOS_EVIDENCE`
only with Holm confirmation. `DIRECTIONAL_NOT_CONFIRMED` retains the directional
evidence and leaves the candidate outside the positive and development-admissible sets.
An earlier sealed assessment can show the same direction in the former positive
class with the reason `DIRECTIONALLY_POSITIVE_NOT_HOLM_CONFIRMED`.

An activated agent model can be qualified with its declared family. Its current refit seals the state produced by its own adapter and binds the numerical configuration and projection. For kinds other than `LINEAR` and `TREE`, stability compares training error and the current scores' mean, spread and coverage with the development folds. An agent-projected tree is refused as `ALPHA_CURRENT_REFIT_AGENT_TREE_UNSUPPORTED`. The [model extension path](extending.md#alpha-model-extension) describes its contract, sandbox and activation requirements.

Risk can run in parallel on the same input. An allocation that reads Risk requires a compatible completed study in `portfolio.risk_task_id`; the equal-weight tranche rule refuses that field. A report-only Risk link can describe an equal-weight book without recalculating its weights or claiming covariance-based sizing. Compare books on compatible support and read metric units with values.

## Say how research should go

Tell your agent what you want of research from now on, as in "stay away from
the very volatile ones" or "look at small companies more". It keeps the sentence
in your own words and says so in one line. Every later research is handed up to the
newest five of your directions before anything else, fewer when its answer has no room for all five, whichever agent does it, and says at its end
which it followed, or why not. Say that one no longer holds and your agent takes
it back.

The Research log shows them at its head. The Experience page lists each with the
day it began and how many studies were given it, and withdraws one with a press.
A direction chooses what is studied: it gives no permission and changes no
verdict. A wish for one piece of work is for that work alone and is not kept.
Your directions stay on this computer: a backup has them, and no report, export
or trace does.

```powershell
alphalattice direction keep --said "Look at small companies more."
alphalattice direction list
```

## Say what becomes of a finished research

A research, a factor test or a backtest that came to a result is listed on the
Workbench's **Evaluation** page for 30 days, and takes your word by its id after
that. Read its conclusion there and adopt
it, ask for it again or drop it, with a sentence if you like. You can also tell
your agent, which passes on your words and never a judgment of its own. A daily
update does not wait there.

Your agent is told once, in your words, with the next command it runs, in a session
that is open already too. A research that does the work again names the first as its
parent, and the page then links the two. A later research
on something near a work you dropped is shown that work first, with your sentence.

Your word changes no result, count or threshold, and adopting a research puts
nothing to work. You can change it later: both words stay in the record, and a
backup has them. A work's report leaves them out.

## Know which instructions a research ran under

Your agents work from files in your project: the guide, each member's card, the
skills, and what you added in `.alphalattice/user`. When a research opens, a
daily update is admitted or a review begins, AlphaLattice keeps each of these
files that changed as a new version, whether you, your agent or an upgrade
changed it. The work does not wait for this: AlphaLattice looks right after it
began, and the work names the versions that stood at that look. Where a file, or
a folder that holds them, was written to in between, the work's record says
`later`, since it may have begun under the text before. Nothing is written into
your project.

The texts stay on this computer: a backup has them, and no report, export or
trace does. A file with a credential in it is kept as its fingerprint alone. A
file over 256 KB, and what a project has beyond 200 files or 2 MB, is named and
not kept. The agents and skills in your home folder are not read.

The **Team** page shows each member and skill with what it does and, where its
part is recorded, how many studies it took part in. Open one to read what it is
told, to compare two of its versions word by word, and to see the studies done
under each. The page changes nothing: its menu copies a request, for a change or
for an earlier version, that you paste into the chat with your agent.

## Change what your agents are told

Tell your agent what should be different:

```text
Have the chief risk officer look harder at customer concentration.
```

Your agent writes it into a file of yours in the project's `.alphalattice/user` folder: `cards` for one
specialist, `skills` for one skill, `guide.md` for the agent you talk to. You can also edit these files
yourself. They are read beside AlphaLattice's own from the next session on, and cannot give a specialist
more permissions.

No upgrade writes in that folder. Leave the files AlphaLattice ships as they are: setup never writes over
one that you changed, so it stops there and names the file.

## Reuse lessons from research

A new research starts with what earlier ones found. As your agent opens it, the
answer hands over up to three earlier works nearest its question, those you
dropped first, with your sentence, then those that failed: what each asked, what
it taught, what it came to and the next steps it left open. They are earlier conclusions, never a reason for a strategy
to pass. A research also ends with what it taught: the product asks for one to three lessons, each
with the tries it rests on, or for why there was nothing new. Work that
ended without a review is not found this way, and the answer counts it.

To search by another sentence, use `experience recall` in the
served workspace. Recall returns the text of similar experiences and their linked
trial classes. Until the retrieval model packs are installed it matches words alone,
and its `vector_half` names the missing models and the command that installs them. Use what they show
about earlier methods, failures and lessons to decide what to test.

```powershell
alphalattice experience recall --query "momentum after costs" --limit 5
```

Record an experience after reviewing an ended trial or Task, or after reviewing
a goal. Use `experience record` for the hypothesis, method, conclusion,
lessons and verdict. A lesson can cite the facts it was learned from, by the
`event_id` of an event or the `artifact_id` of an artifact in the workspace;
the experience shows each lesson beside those facts, and marks a lesson that
cites none as uncited. It can also say what it is `about`, each thing a `kind`
and a `name`, such as an `instrument`, a `factor` or a `filing`. One about a
`command` is for later agents, and no page shows it. One about an
entry of what is known takes the two halves of its name (`trap/best-of-many` is
the kind `trap`), and `search_docs` tells it beside that entry. The answer then
names up to three earlier lessons about the same; `experience about` corrects
what a lesson is about. A later goal records what it
found of an earlier lesson with `experience weigh`: whether a later lesson says the same (`same`) or stands apart after all (`apart`), and whether the lesson holds (`holds`) or fails (`fails`).
That counts once the later work has ended with its result, and only from a session of that work; until then it is kept and changes nothing.
Until a later goal bears it out, a lesson is unverified; a
brief relies on verified lessons, offers at most one unverified to test, and
leaves out a broken one. Find saved experiences in `experience list` alongside
trials and notes. The list shows the reviewed subject, verdict, lessons,
facts and whether those facts still stand. A Goal's `experience brief`
reads its experiences before those of other Goals of the same kind and
counts any left out by the budget. Use the brief's `--known-at` for an
earlier cutoff. `experience research` reads the strategy files and studies
tried for a Goal, in order, with what each came to and the newest lesson saved;
without `--goal` it reads those tried for none. `data ask` reads
the same history in one read-only SELECT.

## Ask how something has done

`analyze look` answers in seconds how a share, an industry, the S&P 500, a strategy or your
book has done, how much it swings and what its bad days have cost:

```
alphalattice analyze look NVDA --since 2026-09-22 --amount 10000
```

A new folder answers too, before any first use and with no list prepared: the command opens the
workspace named there and says so once. What only a list gives, a company's industry or its place
among others, is told as missing.

It takes up to five names and sets them side by side over the days all of them have: a
symbol, `SPY`, `book`, `strategy:<name>` or `sector:<name>`. With no day named it counts the
last 252 sessions, about a year, and tells the year so far beside them. Each number says which
days it rests on. The answer also says when it deceives and what those days cannot tell. It is no
advice and no forecast.

`analyze compare` sets things side by side and says how sure the difference is:

```
alphalattice analyze compare JPM BAC --since 2023-12-22
```

Each name's yearly lead over the first comes with its error and one word: better, worse, not
told apart, or too short. Where two are not told apart, it says how many more years would tell.
With no day named, the returns are of the last 252 sessions and the lead is of all the days they
share, since a difference takes years to show.

`analyze relate` says what one thing moves with:

```
alphalattice analyze relate XOM
```

It sets a company beside the market, then beside its industry without the company itself, then
beside up to three more names of yours. It tells how much each explains, how far the company
moves for each 1% of the market, whether that has changed over the last 63 sessions, and what
the market's worst days did to it.

## Ask whether a price gap closes

Use [`analyze gap`](commands.md#analyze-gap) for two named securities on shared dates. It fits
a relationship between adjusted prices on the first half and reads the second half against
that fixed fit. Read the fitted dates, omitted sessions, later recrossings and any sign of a
break. The result describes those prices and dates. It does not establish a trading edge.

## Ask how far something may move

`analyze foretell` answers in seconds where a share, an industry or the S&P 500 will likely end
the next day, week or month:

```
alphalattice analyze foretell AAPL --ahead week
```

It gives a range meant to hold 8 times in 10, the price at both ends, how large the swing is and
how much money may trade. Beside it stands how often such ranges held over the last ten years, or
as far back as prices are held here, each worked out from the days before it alone. It never says
whether a price will rise or fall: from a share's own past, that came out right on 51% of days.

Each range is written down once and marked when its day has come, so the next time you ask, the
answer says what it told you before and whether that held. Once the market has opened again after
the last close held here, a range is still given but not written down, and the answer says so. It
knows past prices and no news, and it is no advice.

## Ask the market in one sentence of SQL

`data show` lists what stands here: each day's prices and returns, the factor values,
the companies, the index lists and the filings, with a line for every column, the days
covered and questions already put to it. `data ask` answers one SELECT over them:

```
alphalattice data ask "SELECT symbol, name FROM company WHERE name ILIKE '%berkshire%'"
```

A symbol outside your index lists can be fetched on demand. A price question such as
`analyze look` or a named export with `data take --names` can fetch the missing prices
when the workspace allows it. The answer reports the dates covered and any missing
data. A SELECT reads stored data. Its `notes` can name a missing symbol and give the
command to fetch it. `data fetch` requests ten years of daily prices from Yahoo for up to 20 symbols.

```
alphalattice data fetch RKLB
```

Ask by the symbol. A company's name is understood once the workspace has the SEC's file of
companies, which a research's filings bring; before that, the answer asks for the symbol. Where
Yahoo has no price of a symbol, the answer says so.

You can also ask about Shanghai and Shenzhen shares and symbols such as BTC-USD,
EURUSD=X and ES=F. The answer gives the latest completed day in the market's own
time zone. Currency quotes are indicative rates, and futures chains span contracts.
Mainland share days with zero reported volume appear as gaps. In the price view,
`currency` and `quote_scale` tell you how to read the quote amount.

It needs the workspace's network, and asks you once where nobody has turned it on. What
is here already is not asked for again, and a later fetch brings the days that are
missing. No list, strategy or daily update reads these companies. When one of your
index lists takes such a company in, the prices you fetched stay in their own store, apart from the list's prices.

For two shares in different markets, compare uses the first share's close in UTC
and pairs it with the latest close of the second share already available at that cutoff.
The answer shows the number of pairs and each listing's return in its own currency and
in USD. Missing rates leave the affected USD values unavailable. H.10 noon rates are
shown separately when the Federal Reserve has published them.

Share prices are in today's shares and stand under today's symbol. `total_return` holds
dividends. The `close` excludes them. Each return counts from `since`'s day: from that day's close, or from the last close before it when the day has none; a basis that runs open to open counts from the first open after it.
An index list is known from the day your copy first saw
it, and the answer says so. A statement it cannot answer is told what to change.
Questions are answered one at a time, each within 20 seconds, 1 GB and an answer of
4 MB. One that needs more is stopped, no page waits for it, and the answer says how to
make it smaller. A long answer shows its first rows, each with every column, and the
count of all; `--section rows.26:` reads on from the 27th, and `--output` keeps them all. The last year's prices and factor values are open here, and a strategy test still
judges a file without that year. An idea you chose after looking at it has seen that year. See the [command reference](commands.md).

`data ask` gives at most 1,000 rows inside its answer. `data take` writes the whole table to one
CSV file, for a script or a spreadsheet:

```
alphalattice data take --list SP500 --fields close --first-day 2016-12-27
alphalattice data take "SELECT day, avg(total_return) AS market FROM price GROUP BY day ORDER BY day"
```

`--names "NVDA, Coca-Cola"` takes companies in place of a list, and `--as parquet` writes Parquet.
The answer names any requested company with no rows in the requested dates. It gives the
file, what each column holds, the SELECT behind it and a line of Python that
opens it: a CSV with Python's own library, a Parquet file with DuckDB. Days are in ISO form, numbers are in full and an empty field is
no value. A file holds up to 5,000,000 rows in the workspace's `output/taken` folder; it is yours,
and nothing deletes it. Take factors by a SELECT over `factor`. `strategy days` writes them as
each day knew them, for a span that ends a year before the last session.

## Ask for factor values in SQL

Starting in AlphaLattice 0.3.4, `factor` holds the factor values your workspace uses, a row a
share and day, with a column for each factor of its own catalog, yours included:

```
alphalattice data ask "SELECT symbol, mom_252_21 FROM factor WHERE day = (SELECT max(day) FROM factor) ORDER BY mom_252_21 DESC LIMIT 10"
```

Only the workspace you ask in answers, with the values it chose. The answer's `notes` say of
each factor whether its values are the machine's, which your workspaces share, or of a factor of
your own; the days they stand on, with any trading day between that has none; and the day the
newest were told. `known_since` gives that day for a row. Nothing is worked out for a question: a
factor with no value yet is refused by name.

## Use these commands from a script of your own

Your agent writes a Python file that calls these commands as functions, mixes their answers with
any library it has, and runs it with one command:

```python
# spread.py
from alphalattice import script

prices = script.data_take(names=["JPM", "BAC", "WFC"], first_day="2022-01-03")
closes = prices.pivot(index="day", columns="symbol", values="close")
print(closes.pct_change().corr())
for name in ("JPM", "BAC", "WFC"):
    print(name, script.analyze_look(name, since="2025-01-02")["lacks"])
```

```
alphalattice script run spread.py
```

A command's words joined by `_` are its function: `analyze look` is `script.analyze_look`, and
its options are the arguments. `help(script.analyze_look)` lists them and `dir(script)` lists every
function. An answer is a dict; `data_ask` and `data_take` give a pandas table, whose numbers are never
rounded: a decimal of more than 15 digits is a `decimal.Decimal`. A refusal raises
`script.Refused`, with its `code`, its `words` and its `next_step`. What starts work, waits, writes
or needs your yes is no function: it is typed.

The file runs on your computer as any program your agent starts there, with the libraries this
installation has. Each call is recorded and counted as if it had been typed, a look at a return
ahead among them, and one process makes at most 1,000. The research's page shows the run with what
it printed.

Trying many versions of an idea in a script and judging the best one is luck until it is counted.
Where a script of a research read prices, `strategy judge` asks how many versions the scripts
compared, and counts them among the tries:

```
alphalattice strategy judge best --idea "..." --label "..." --chance 0.3 --tried-in-scripts 500
```

The number is your agent's word, and the answer says so. It is 0 where the scripts chose nothing.

## Put a question of your own in steps

`analyze table` takes the rows of one SELECT, works on them in steps, and says what came
after. It answers for one share, a few, or the whole list:

```
alphalattice analyze table "SELECT day, symbol, sector, total_return FROM price" --steps "@steps.json" --save-as losers
```

with `steps.json` holding the question. This one asks whether last month's largest losers come
back:

```json
[
  {"do": "transform", "new": {"past": "ts_sum(log(1 + total_return), 21)"}},
  {"do": "sort", "by": "past", "outcome": "after_21", "groups": 10}
]
```

The next question begins from the table it left: `alphalattice analyze table losers --steps ...`.
A table is kept for seven days, or for good with `--keep-always true`. The rows may also come from
a CSV or Parquet file of yours, by its full path.

| A step's `do` | What it takes |
|---|---|
| `transform` | `new`: a name and its formula, in the language factor files use. `left`: what is left of a `column` once the columns `of` are taken out, a day at a time, called `new`; `size`, the money traded over 21 days, and `beta` are worked out where asked for. `groups`: a `column` in `count` groups, called `new`. `join`: `columns` of another `table`, each from the day it was known. `after`: a list of how many sessions ahead, with `"less": "market"` to take SPY out. `known`: for a file's own columns, how many sessions after its day each was public; until it is said of one, nothing of the file is a signal |
| `describe` | `columns`: how each is spread, and for one share where its last value stands among those before |
| `check` | `columns` names what the question uses, or all columns if omitted. `expected` takes the same list, symbols or dated roster as `describe`. It checks expected rows, price gaps, open data issues, suspicious prices and the columns' timing. It takes no look at returns ahead. |
| `sort` | `by` one signal or two crossed, the `outcome`, and how many `groups`. `beyond_our_factors` also says what is left of the signal once the factors held here are taken out |
| `regress` | `on` a numeric signal, `beside` the controls, and the forward `outcome`. It compares daily cross-sectional slopes with and without the controls on the same usable rows. Read the number of omitted days, the slope's uncertainty and its threshold. |
| `test` | `when` a condition holds, such as `rank(past) < 0.1`, and the `outcome`. Of 2 to 29 shares, `moves_first` with `total_return` says whether one's day tells anything of another's next |

A signal or a condition is a column or a formula. An outcome can name a saved forward return, or `after_21` for the next
21 sessions with dividends. `after_21_less_market` subtracts the market return.

When a language model supplied a score in a file or a script, declare it in a `transform`
step with `{"do": "transform", "made_by": {"score": {"model": "ExampleReader",
"knowledge_ends": "2023-12-31"}}}`. Give both fields. A derived column inherits the
latest date among its inputs. `sort` and `test` show the sample through that date apart
from the later sessions. Read the verdict from the later sample alone. If that span is too
short, the answer gives the missing sessions instead of a verdict. The strategy judge also
uses only later sessions for a file that reads such a score. For `regress`, restrict the
input to those later dates before running the step.

What keeps an answer honest:

- Each column says when its value was known. One that a later day may have entered, such as a
  `LEAD` in the SELECT, can be described and is refused as a signal. So is every column of a table
  whose rows a later day may have chosen. A formula reads no later day.
- A row is set beside what is like it: a share's days beside its other days, the names of a day
  beside each other.
- A difference comes with its error and with the bar it must pass. The bar counts every look at
  what came after that this goal has taken, and each look raises it for the next; a question that
  is refused takes none. Under thirty months of days no word is given.
- Read what the answer says would mislead. Today's list omits companies that have left it.
  When using recorded historical membership, read the dates it actually covers.
- Read `warnings` for overlapping returns, work done outside the Host's look counter, and
  kept tables made before a later market admission. In `checks`, `not_run` means an
  applicable check was skipped or lacked the data it needed.

## Find any earlier work

Everything done in a workspace stands in one list: each research, each backtest,
each factor screen and each day's positions. `record list` shows them all, the
last moved first, with what was asked, the conclusion, what it taught and how it
stands. Tell your agent which one by its name, as in "go on with the low
volatility study", and `record show` opens it whole by its ID.

```powershell
alphalattice record list --kind research --words "low volatility"
alphalattice record show 3f9a21bc --export
```

A page and a report show the last eight characters of the ID, and those are
enough for the command. If two works end in the same eight, the command names
both.

`--export` writes the entry's report as one page in the workspace's `output`
folder. Every report has the same parts: the question, the conclusion, what it
rests on, what was not done, what it taught and the next steps. Work that
stopped or was dropped has one too, which says where it stopped, why, and what
to tell your agent to go on. A day's positions keep their own report.

Some things are known only while the work happens, so they are kept as it
happens: the sentence you typed, which program did the work and the model it
reported, what was considered and not run, what was changed from an earlier
strategy file, and which next step a later work took up. A day in the list says
what its review came to, or that it was not reviewed. Your own sentence, which
the Workbench shows on this computer as the question, and when you first opened a work there, go
into no report that is handed on. What an earlier version did not keep reads as not known.

Work done before this version is in the list too. For a while after an upgrade, a goal from
before this version may show as still being read, until AlphaLattice has read its record.

## Read an installed strategy's book and positions

A date's positions are reviewed on their own publication. Take the review the published date offers: `strategy-book review`, with the package in `--package`, its folder in `--dir` and the date's Task in `--update`, starts it or joins the open one. Then follow the directory and next step in the answer. The Host carries the review through Analysts and the CRO to publication and answers at each checkpoint. For historical evidence, the whole-support book's review replays the complete supported interval. [Review guide](../../AGENTS.md#review-the-dates-positions)

An open first-use goal delegates activation within 24 hours of opening, and activation admits the first update for the first use's date in the same act; the [guide](../../AGENTS.md#run-the-first-use-from-the-persons-sentence) explains the delegation and the person's decisions. The person stops it by telling their agent, which runs `alphalattice strategy deactivate`; **Daily update** in Settings turns the automatic updates off. Activation of an installed strategy binds the component models, required calibration and sealed last book state; it performs no fit and publishes no future result, and a changed package needs a new whole book and activation. A judged file starts another way: the year kept from the judge is run first, then its first day.

Before activation, inspect `strategy_dates.information_cutoff` and the conditional `first_actionable_session`. The cutoff combines required component information; an unknown cutoff stays `null`, with sources, detail and a known lower bound. The first forward decision can precede actionability. The first actionable session is the planned entry strictly after activation, or after the current clock in a conditional offer. Earlier forward sessions through the cutoff are causal replay inside the research window, never out-of-sample evidence.

The activation offer's `review_holdings` are the book's last sealed holdings with their decision and entry sessions (`BOOK_LAST_HOLDINGS_NOT_NEXT_POSITIONS`); read its `review_standing` separately. The first forward update publishes the next positions. A published review stands for its day's positions until the next day's take their place, however many hours pass; its readback says to what hour its filings were read (`filings_read_to`), and the book's Evidence preview reads what was filed since when you ask for it. Hold positions only from the first actionable session; read each publication's basis, dates and `claim`, with its Risk and CRO status. These are research positions, never orders or advice. Read the [guide's forward path](../../AGENTS.md#run-an-installed-strategy-forward) for updates and the returned horizon, about eleven months after the latest completed session at activation. A newer book is needed beyond it. A first-use yes enables Daily for the running strategy when first use closes. Change or stop it in **Settings** or through your agent. A separate daily-network yes remains the person's permission after the first-use delegation ends; each admitted network step names that permission in its answer and in activity when observation is available. See [Privacy](privacy.md#workspace-network-and-consent) for the exact question, default SEC budget and how to stop it.

For the daily road, name the date on which the positions will be entered. A plan's `positions_for` distinguishes that trade date from the preceding formation close; follow its offered run and read the published positions before preparing their review. The workspace data rule can decide an update's data cases and dividend-related history audits within the authority and bounds described in [Data and care](data-and-care.md#updates-and-data-issues).

On later days, Analysts receive the new filings alone; what was read before is carried forward where its recorded inputs still match, and is no new evidence to cite. A day on which nobody filed anything new still has its review, which says what was carried forward, for which companies it found nothing new within what it reads, and up to what hour it read. Changed inputs require a fresh selection, and coverage gaps remain explicit.

When the admitted SEC filings include an amendment for the same report period, typed disclosures read each section from the latest filing that carries it. A Part III amendment leaves the original's financial sections effective. The packet identifies the filing for each typed observation and records the amendment's declared scope alongside it. Both filings remain available in source history.

## Read review standing and claim limits

Evidence preparation reports admitted source scope and gaps. Analysts provide cited issuer findings; the CRO separately challenges the exact book against them. Both give judgment on the given weights. A company objection has one reason, up to eight English words or fourteen Chinese characters. Approved bundles preserve source restrictions. Read review standing, contrary evidence, citations and coverage together: a published review may be incomplete.

Result standing separates comparison, execution, contract, evidence and activation. A completed study is not activation. Its [temporal statement](temporal-statements.md) distinguishes evaluation, earlier input history, membership backfill, survivorship, Sector treatment and price basis. Pre-T0 history is not complete point-in-time membership or Sector history; fixed costs are not a capacity model. Development comparisons, qualification and publication establish no future returns or trading service.
