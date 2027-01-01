# Workspace extension reference
Ask your agent to fix a runtime defect or propose a strategy, Alpha model or Feature. The editable checkout is your workspace to change. Explain the intended behavior and inspect the resulting contract, research evidence and eligibility before deciding on activation. The [research-agent guide](https://github.com/xinglin-li/alphalattice/blob/main/docs/agents/change-the-checkout.md) owns code recovery and the [person's decisions](https://github.com/xinglin-li/alphalattice/blob/main/AGENTS.md#what-only-a-person-decides).

Use the [plugin author guide](../guide/handbook/plugins.md) to scaffold and verify a workspace factor with the installed CLI, then enable the verified fingerprint and obtain the person's approval for recorded results.

[Where a change goes](../guide/handbook/where-a-change-goes.md) names, for each kind of change, its place, the example to copy and what refuses a mistake. This guide says how the larger ones are done.

## Source owners and expected changes

Extend the existing declaration and execution path. A new file alone does not register a capability.

- **Strategies:** [installed_strategies.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/policies/installed_strategies.py) declares packages and score sources through `install_frozen_strategies`. [strategy_package.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/investment/portfolio_strategy_lab/application/strategy_package.py) owns the package, score-source and installed-binding contracts. Each capability binds the identity of its admitted evidence. Historical four-component replay takes a BLAKE3-sealed manifest that binds the installed strategy, support axes and each component's score array. Installation produces a package. Its reviewed whole-support book and forward positions follow the [strategy research path](../guide/handbook/research-flows.md#read-an-installed-strategys-book-and-positions).
- **Alpha models that ship with the product:** [model_scaffold.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/alpha_modeling/model_scaffold.py) creates an adapter and `.model.yaml` under `capabilities/alpha_modeling/extensions/`, plus its contract test under `tests/alpha_research/`. The author implements `fit` and `predict`; the model's contract and sandbox determine its eligibility.
- **Features:** [factors/registry.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/feature_engine/producers/factors/registry.py) owns `RegisteredFeatureKernel`; [factors/catalog.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/feature_engine/producers/factors/catalog.py) registers kernels and recipes. [arithmetic_identity.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/feature_engine/producers/arithmetic_identity.py) identifies the code that computes each Factor by its rule, and [factors/specifications.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/foundation/feature_engine/producers/factors/specifications.py) declares formula, boundaries, clock and admission. Registration adds no columns to a sealed Panel.
- **Tools:** each answers a question asked by a command. [Add a tool](#add-a-tool) says how. These stand today:

<!-- tools: written from their declarations -->
| Command | What it answers | Its declaration |
|---|---|---|
| `portfolio risk` | Shows how a dated book could lose, and how much: what carries its risk, what past falls would have cost, and whether the model was right. | [book_risk](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/book_risk/tool.json) |
| `direction list` | Lists what the person said of how research should go, in their own words: the directions that stand, the newest first, and those they took back. | [directions](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/directions/tool.json) |
| `analyze table` | Answers a question over one share, a few or the whole list in steps: fetches the prices missing for a symbol its SELECT names, describes a column, makes new ones, and says what came after a signal and whether chance alone would bring it. | [table](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/table/tool.json) |
| `analyze compare` | Which did better, and is the difference real? | [compare](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/compare/tool.json) |
| `analyze foretell` | How far may it move next, and how sure is that? | [foretell](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/foretell/tool.json) |
| `analyze gap` | Does the gap between two prices close again? | [gap](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/gap/tool.json) |
| `analyze look` | How has it done, and how does it move? | [look](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/look/tool.json) |
| `analyze relate` | What does it move with, and has that changed? | [relate](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/relate/tool.json) |
<!-- /tools -->

Your agent checks the changed owner and its consumers in the checkout's locked environment. Keep the original Goal, Task and error for recovery; a lawful refusal remains a limit to respect. A changed computation produces new method and Program identities and result evidence. Earlier sealed results retain their method, inputs and artifacts when their integrity bindings remain valid; current reuse or replay can be refused if the recorded method is no longer admitted. Equal meaning across an identity change requires an explicit successor record.

An identity or evidence-binding refusal is resolved at its source or input cause. Do not edit stored results, receipts, hashes or bindings to force a pass; the store refuses edits to sealed recipes and definition versions. A new computation supplies evidence for changed methods or inputs.

## A strategy of your own

A strategy is one Python file in the workspace's `strategies/` folder. Two commands take you from an idea to a file AlphaLattice accepts:

```powershell
alphalattice --workspace "<dir>" strategy new my-idea
alphalattice --workspace "<dir>" strategy check my-idea
```

`strategy new` writes a file that already works: it holds every name of its list, each the same. Add `--like momentum` to start from the 35 names that rose most over the year before its last month, with half the money in cash while the last month has been rougher than the year as a whole, or `--like slow-ridge` for one that [learns from past days](#let-it-learn-from-past-days). To change one of your own, give its name: `strategy new my-idea-2 --like my-idea` copies it, and the copy notes which version it came from. Then change `positions(day)`, which answers each day with a share for each name to hold from the next open:

```python
name = "Quarterly rising days"
universe = "us-current-index-research"
reads = 17
parts = 1
largest_name = 0.12


def positions(day):
    history = day.returns.tail(reads)
    if len(history) < reads:
        return day.held
    previous, today = history.index[-2:]
    if previous.to_period("Q") == today.to_period("Q"):
        return day.held

    complete = history.dropna(axis=1)
    rising_days = complete.gt(0).sum().sort_index()
    return dict.fromkeys(rising_days.nlargest(8).index, 0.10)
```

- **When to choose.** The `to_period("Q")` comparison selects at the first trading close of a new quarter, for the next open, and `return day.held` keeps the targets on the other days or when the window is short.
- **What to rank.** After `dropna(axis=1)` skips incomplete histories, `complete.gt(0).sum().sort_index()` counts rising sessions in the 17-close window and puts names in order for ties.
- **How to divide the money.** `dict.fromkeys(rising_days.nlargest(8).index, 0.10)` gives each of up to eight names a tenth of the book and keeps the rest in cash.
- **How much one name can take.** `largest_name = 0.12` caps a name's target share of the whole book at 12%.


- **`day`** gives that day's `date`, `names`, `factors`, `ranks`, `sector`, `returns`, `scores` and `held`. `factors`, `ranks`, `returns` and `scores` are pandas DataFrames; `sector` and `held` are Series by name. The file you start from says what each one is, and `strategy new` prints the formula of each factor. A past day holds no `scores` yet, so `strategy judge` refuses a file that asks for them, before it is entered or counted.
- **`universe`** is the list whose names the file may hold. `us-current-index-research` is your workspace's own list. Where that is the Nasdaq-100, the file is judged on the companies the index held on each day. A file can also be judged on [another list](#judge-it-on-another-list).
- **`parts`** splits the money into equal parts, and one is due each session. `positions` answers for the part that is due.
- **`largest_name`** is the most one name may be of the whole book. What is above it goes to the part's other names, and what fits nowhere stays cash.
- **A share** is a number from 0 to 1, and a day's shares add up to at most 1. The rest is cash.
- **A name that leaves the list** can be kept or sold, not bought. `return day.held` leaves the part as it is, that name included.
- **A name with no price that day** cannot be traded: the part keeps what it holds of it, and what was asked of it beyond that goes to the part's other names on the list, up to their limits. What none of them can take stays cash.

`strategy check` runs the file in a process of its own on made-up days, a dozen or one more than its `parts`, asks the same days again in another order, and stops at the first fault with its line, its day and what to change. A strategy has only `day`: it cannot open files, reach the network or keep something between days. Its process has 2 GB of memory, one thread and 10 seconds for a day. This guards against a mistake in your own file or your agent's, not against a file written to do harm, so read a stranger's file before you run it. On macOS the memory is watched, and the answer says so. On Linux the check needs a systemd user session, which is what holds the process to its memory; without one it says so and runs nothing.

The exact bytes that pass are kept under their hash, and an edit makes another strategy. A passed check says that the file runs. It says nothing about returns; `strategy judge` does.

### Start from a table's column

Where a table you kept with `--save-as` gives each name a score a day, one command writes the strategy that holds the highest of them:

```powershell
alphalattice --workspace "<dir>" strategy new best-ranks --from-table Ranks --score rise --names 20 --keep 30 --days weekly --largest 0.05
```

It holds the 20 names with the highest `rise`, the same share of the money in each, and a held name stays while it ranks among the first 30. `--days` is `daily`, `weekly` or `monthly`, at the first close of the week or month. `--largest` is the most one name gets when the rule trades, and `--cash` a share kept aside; what neither gives out stays cash. The scorecard and the strategy's page say the rule in one sentence, for as long as the file's code is the rule's own.

A file of your own reads a table the same way. It names the tables and their columns, and each day gives the rows:

```python
tables = {"Ranks": ["rise"]}
rows_within = 0


def positions(day):
    best = day.tables["Ranks"]["rise"].nlargest(20)
    return dict.fromkeys(best.index, 0.05)
```

- **A day gets each name's newest row that was known by its close**, never a later one. A name with no row has no value, and neither has one whose newest row is empty: nothing is filled in. `rows_within` is how many sessions old a row may be, 0 being a row of that very day; without it a row counts until the next one.
- **A row is the company's that bore its symbol.** A table made from the prices calls a company alike on all its days, by its symbol when the table was made. A table from your own file has the symbol of each row's day, so a symbol that passed to another company brings it none of the first one's rows, and a row of a day between the two, or after the last one gave it up, is no company's.
- **The check binds the rows.** The judge uses those same rows, and stops with `strategy.table_moved` if the table was made again with others: check the file again. A verdict is of the rows it was given on, so the file asked for by its name then says that its table holds others, and is judged on them as a try of its own. A column that looks ahead, or whose day of being known nobody said, is refused at the check.
- **Declare the model when an external score comes from one.** In the first transform of `analyze table`, give `made_by` for the score column with both `model` and `knowledge_ends` in YYYY-MM-DD format. A derived score inherits the latest `knowledge_ends` date of its inputs that declare one. Sort and test show the earlier sample separately and judge only later sessions. A strategy using the score also needs a full year of eligible research sessions after that date. If it has too few, the judge gives the date when it can be asked again.

- **It is judged on the days and names the table has.** The judged days begin with the table's first row, for the strategy and for its list alike, and the scorecard shows the day each table begins to count. With less than a year of them the judge stops with `strategy.table_starts_late` and the latest day that would do. A table with no row for more than a tenth of the days of the list's members is refused: `strategy.table_misses_members` names those it lacks, since a table of today's companies alone picks among the ones that stayed. Once the earlier prices of a named list such as the Nasdaq-100 are here, `price` has the companies that left it as well. At a tenth or less the scorecard names them.
- **At work the table is made again for each day**, by its own steps, from the prices known then. If it cannot be made, has no row for the day, or now gives other values for the judged days, that strategy waits and says why, and the table under that name stays as it was; the others go on. A table from a file or a script cannot be made again, so a strategy that reads one can be judged and not deployed.
- **The rows are kept** for 30 days after a judgement, and for good once a strategy passes or is put to work.

A file names at most 5 tables and 20 columns of numbers in all.

### Let it learn from past days

A file can fit a model of its own. `strategy new my-idea --like slow-ridge` writes one that works, a ridge over every factor that learns again each quarter:

```python
fit_every = "quarter"


def fit(day):
    x, y = day.learn(sessions=1260, ahead=21)
    ...
    return pd.Series(slope, index=columns)


def positions(day):
    score = day.ranks.fillna(0.5) @ day.model
    ...
```

- **`fit(day)`** is asked on the first day, then at the pace `fit_every` names: `"quarter"`, or a number of sessions from 21 to 252. What it returns is `day.model` until the next fit.
- **`day.learn(sessions=, ahead=)`** gives the past days, once in a fit and with both numbers written out. `x` holds their ranks, a row for each name on each day. `y` holds the return that followed each row, from the next open over `ahead` sessions. A return that had not ended by the fit's own open, or that a name's missing price leaves unknown, is left out and counted.
- **A fit has the clock of its day.** On a day AlphaLattice lived through with you, it learns from everything as it stood then: a price corrected later enters the next fit and changes no earlier one. On any other day it learns from the history as it was fetched later, corrections included. Either way no return that ended after the fit's own open is learned from.
- **It returns at most 16 MB:** numbers, a table, or a fitted model of scikit-learn or statsmodels. It has five minutes, and the past days must fit in the 2 GB of its process. The same past days must give the same bytes, so give any random draw a fixed seed; `strategy check` makes one fit twice to see.
- **A fit that fails keeps the last one in use,** and the day's record names the day that fit was due and its cause. When the first fit fails, the file did not run.
- **It is one try, however often it learns.** Its judged span starts later, after the days its first fit needs: `slow-ridge` needs five years more of prices.

### Research its days with your own tools

`strategy days` writes what `day` holds for a span of past sessions to a folder, as Parquet files that pandas, Polars or DuckDB reads:

```powershell
alphalattice --workspace "<dir>" strategy days --first-day 2024-01-02 --last-day 2024-12-31
```

- **`factors`**, **`ranks`** and **`returns`** are the three tables, each a folder of files. `pandas.read_parquet("<folder>/factors")` reads one whole. `about.json` says what each table holds and which version of each input its days were read from. The returns are simple returns with dividends; a factor made from returns, such as `mom_252_21` or `vol_63`, is made from log returns.
- **A past day is given as it was known at its close.** A day that AlphaLattice lived through with you is read as it stood when its book was made. If it has no book made in time, but its factor values were there by the next open, it is read as it stood at that open. Any other day, an earlier one or one that AlphaLattice was off for, is made from the history as it was fetched later, and `about.json` says so. A value that the store can no longer give back as it was is refused by name, never replaced with today's.
- **The last year stays shut.** An export ends one year before the last session your workspace holds. That year is for a strategy you have settled on, and an idea chosen after seeing it would be judged on what it already knew.

### Judge it on another list

The `universe` line can name a list taken from your workspace's own. Nothing is fetched or prepared for it, but the prices of a name written by hand that no list holds, which are asked for once when the file is judged. A line has one form, in the store's own spelling:

| Line | The list |
|---|---|
| `"index: SP500"` | The members of an index on each day, as your store knew them. The large list holds `SP500`, `NASDAQ100` and `DJIA`. |
| `"industry: Technology"` | The companies of one industry, as known on each day. |
| `"names: SPY"` | The names you write, the same on every day: up to 400. A strategy needs one or more, such as SPY alone or two funds it chooses between. A model needs 30 or more, since it is judged by how it ranks them. |
| `"largest: 200"` | On each day, the 200 companies most money was traded in over the 21 sessions before it. |

- **The lead is over the same names.** The file is set beside holding that list in equal shares.
- **Names chosen today flatter the past.** So do today's industries, and they flatter the file and its list alike. The scorecard says so before any number.
- **An index is known from a day on.** Your store learns an index's members when it first reads its list. For the days before, those first members stand in, so companies that had left by then are missing. The scorecard says this before any number, with on how many days they stand in and from which day the members are known. A company that index list names and your store has no prices of is counted as missing from the day of that list on.
- **A list made by a rule has 30 names or more on every day,** and so has one a model ranks. A list you write for a strategy needs one name a day. With few names the error beside its lead is wide. If over a tenth of its names' days have no price or no factor here, nothing is entered, and the answer names those companies. Companies missing below that are named on the scorecard.
- **`day.ranks` follows the list.** With 100 names or more a name is ranked inside its industry, as on your workspace's own list. With fewer, or in a single industry, it is ranked across the whole list. The scorecard says which. A list of 100 names or more is refused where no company's industry is known on one of its days, and the answer names the first such day.
- **Factors stay as they were prepared.** Each installed factor is made from a company's own prices, some beside SPY, so it is the same on every list. A factor you add that compares companies compares those of your workspace's own list.
- **Each list is another try.** The line is part of the file, so the same rule on three lists counts as three files, and each raises the bar.
- **A list that changes is judged anew.** If a correction gives the list other names, `strategy judge` refuses to judge the file, and no day is judged; judging it again enters it on the list's new names.
- **On the Nasdaq-100 workspace** a line takes an industry or the largest from the index's own companies, or any names you write, and no other index. For the days before your workspace saw the index, the first industry known of each company stands in.

A file on such a list [goes to work](#put-it-to-work) like any other. `strategy days` exports the days of your workspace's own list alone.

#### Hong Kong names

For a prepared Hong Kong list, use `names:` followed by its tickers, such as
`0700.HK` and `0005.HK`. Keep every name on the same market. The workspace
needs the list's prices and factors and `2800.HK` prices. The strategy is
judged against its own list held in equal shares. `2800.HK` is shown alongside it.

The [HKEX workbook](https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx) is optional. Open the link in your browser
and save the file as `data/ListOfSecurities.xlsx` in your workspace. Where the
workbook supplies no board lot, the book sizes orders in single shares and
charges stock stamp duty.

The paper book starts with HKD 1,000,000. With recorded terms it buys in
whole board lots and says what that left in cash. It uses the exchange's recorded open, applies each fee
and stamp-duty rate in force that day, and releases sale proceeds on the second
Hong Kong settlement day after the trade. New fills use this rule, and open
receivables use the dates already recorded in the book.

Half days traded without settling
through 28 January 2027. The earliest exchange notice we verified is from
2007, and the replay applies the same rule to earlier dates. Half days
count for settlement starting 29 January 2027.
[2007 CCASS notice](https://www.hkex.com.hk/-/media/HKEX-Market/Services/Circulars-and-Notices/Participant-and-Members-Circulars/HKSCC/2007/cc305_2007.pdf)
[2027 rule change](https://www.hkex.com.hk/-/media/HKEX-Market/Services/Circulars-and-Notices/Participant-and-Members-Circulars/HKSCC/2026/ce_HKSCC_SET_044_2026.pdf)

Before 23 September 2024, days the exchange closed for severe weather counted
for neither trading nor settlement. Starting on that date, trading and
settlement continue during severe weather.
[HKEX severe weather arrangements](https://www.hkex.com.hk/News/Market-Communications/2024/240618news?sc_lang=en)

Historical fills use the recorded workbook terms available to the study.
Filings and Committee review are unavailable for these listings.

### Judge it beside its own list

`strategy judge` runs a checked file over the past, one day at a time, and shows one scorecard: what the file earned beside simply holding every name of its list, the same amount in each.

```powershell
alphalattice --workspace "<dir>" strategy judge my-idea --idea "Count rising sessions to rank names" --label "Quarterly rising days" --chance 0.45
```

Before the first day you give the idea in a sentence, a short label, and the chance you think it has to beat its list. They are written down with the file, so nobody can change them once the result is known. When the run ends, the scorecard says whether the chance came true, which is when the file ends ahead of its list, whatever the word, and how far off you were: 0 is best and 1 is worst. A span too short to tell, or a file that did not run, scores nothing.

Two more things are known only while you work, and nobody can say them later. `--change` says in one sentence what you changed from the try named in `--changed-from`. A copy from a judged file already carries its parent try. `--considered` lists up to five ideas you weighed and did not run, each with why, as `'[{"idea": "Weight by size.", "why": "It is the list again."}]'`, or `[]` for none. A file is judged without them too, and the answer names what was left out under `not_given`.

`--sentence` hands over your question as you typed it, where no research goal of your own was opened with it. The report of the work shows it above the idea, on this computer alone. The first one given stands. The scorecard says how many versions of the question stand and how many are left, and what held a failed one back. Once the question is answered, hand in the conclusion and its lesson, in the question's language. Where none was given, the first answer says so once under `question_missing`, and a later version may bring it. `study plan`, `study run` and `study continue` take it too.

The scorecard opens with one word for the difference between the two, after costs of 5 basis points a side:

| Word | What it means |
|---|---|
| better | The lead is larger than luck gives, counting every file you tried, on a list whose members are known for each day. |
| cannot be told on this list | The lead is as large, on a list of today's companies. The scorecard shows it with its error and says why it proves nothing. |
| cannot be told from the files before it | The lead is as large, and files you judged earlier had already shown it. The scorecard says how much of it is the file's own, which files showed most of the rest, and what can tell. |
| worse | The file fell behind its list by more than luck gives. |
| cannot be told from luck | A file whose lead luck can give ends here, good ideas included. |
| the span is too short to tell | Fewer than two years were judged. You see the measures, and how many more sessions a verdict needs. |
| did not run | The file stopped on a day; the scorecard says which and what to change. |

- **Better needs the members of each day.** The large list is today's S&P 500, Nasdaq-100 and Dow, read back over the past. It holds companies in years before they joined it, often the years whose rise brought them in, and those that left are missing. A file that finds such companies leads by far and has found nothing. The Nasdaq-100's members are known for each day, so there a file can be called better, unless it learns: the sectors of the earlier days are not known.
- **A file made of earlier ones is no new find.** Joining the best of the files you tried gives a file that leads by the luck they were picked for, and counting files does not show it. So each file's daily lead is also set against those of the files judged before it on the same list. `before_it` on the scorecard is what is left: the file's own lead a year, with its error, and it has to pass the same bar. It is worked out on the days the files were all judged on, and the scorecard says how many those are where they are not all of the file's. An earlier file that would leave fewer than half of them is left out of the comparison. The scorecard says how many were and names the first three: the file may be the same idea as one of those, so `better` is said of its list and of the files it was compared with, and of no other. What can tell of such a file is the last year, which opens when you put it to work, and the days after.
- **Every file you try raises the bar.** Among a hundred ideas a few look good by luck alone. The bar aims at calling any of them better by luck five times in a hundred. The scorecard shows how many files this computer has tried and the word the file had when it was judged.
- **A run needs just over three years of prices in your workspace:** 252 sessions to show the file on its first day, 252 at the least to judge it on, and the last year, which stays shut. A word needs 504 sessions judged, so just over four years of prices; with less, the scorecard says the span is too short to tell. In each year judged, 85% of the member days of the workspace's own list must have a price; the first year with fewer is named, and nothing is judged.
- **The market beside it.** `sp500` is what an S&P 500 fund (SPY), dividends included, came to over the same days: its yearly return, its swings and its deepest fall. The lead stays the one over the file's own list. Days the fund has no price for are left out and counted, and the strategy and its list are then given over the days that are left. `alphalattice analyze compare` shows `SPY` and `strategy:<name>` side by side with no word on which is better: a judged file has one verdict, over its own list. A file judged on another exchange has that market's own fund beside it instead.
- **What costs would leave of it.** `at_costs` is the lead had each trade cost twice and three times what the scorecard charged: 10 and 15 basis points a side at the default of 5, each with its error. It changes no word. A scorecard that kept no trading figures does not have it, and neither has a span too short to tell.
- **The days nobody could have fitted it to.** `since_written` counts the sessions since the day these exact bytes were first entered to be judged. What a file's own date says is not read, since a copy can carry any. Once the file is judged on 504 of them, about two years, it gives the lead over those days with its error, for the whole of them and never a yearly one. An edit makes another file, so its count starts again. The last year stays shut, so judge the file again as the years pass.
- **The words assume an edge that holds over the whole span.** One that comes and goes for months is called better by luck more often than the bar aims for.
- **The same bytes are judged once over the same days, until a month has passed.** `strategy judge my-idea` alone shows the newest scorecard they have. With an idea, a label and a chance it shows that scorecard too, unless the span now ends a month or more later than the one they were judged on: then they are judged again, as a new try with the idea and chance you give now, and the file still counts once among the files tried. Once earlier years have come into the workspace the first day judged is another one. The verdict is then not given back for it: the answer names it and asks for an idea, a label and a chance, and the file judged from its new first day counts as one more file tried. An edit makes another strategy, with its own entry. So do other rows of a kept table the file names: checked and judged on them, the same bytes are another try, and putting that one to work never goes on with the book the earlier one ran on.
- **A verdict can be worked out again.** `alphalattice strategy reproduce <trial>` runs the judged bytes once more, as their scorecard says they were read: on the same days, by the prices known when they were judged. The answer is `SAME`; `DIFFERENT`, with each fact that differs, both values and the first day it does; or `CANNOT`, with what is missing. What it did not compare it names: for a verdict a backup brought to this computer the word itself, since how many files had been tried where it was judged is not known here. A verdict judged with another version of the factors, which is not here, is `CANNOT`. It is no new try and changes neither the result nor the bar. A price corrected since changes nothing, and it works the same from a restored backup, on another computer and with no network. In a workspace whose factors are built it takes about as long as the judgement did; a restored one that was not prepared yet first works every factor out from its prices, a few minutes for 500 companies.
- **A run that stops goes on from the day it reached,** with the same command, and reads every price and list as they stood when it began. It begins again, still as the same try, after an update that changes the factors. If one of those older values can no longer be given back, the run says so and stops, and the try stays open. To judge the idea on what is known now, edit the file and enter it as a new try.
- **A file is a try of the goal it was judged for.** Judge it while a goal is open in your session, or name one with `--goal`, and `experience research --goal <goal-id>` shows that research whole: its question, each file in order with its lead and the lead it needed, and what each was changed from. A file two goals ask for is judged once and is a try of both. A goal of its own never lowers the bar: it still counts every file this computer has tried.
- **The scorecard says which kind of evidence it is:** how many of its days, and of a learning file's fits, were read as they stood at the time, and how many from history fetched later. In a new workspace all of them are the second.
- **The last year stays shut here too.** No price of the last year your workspace holds is used, and the scorecard names the last session whose prices were.

A scorecard describes the past on one list. It is no promise, and nothing stops you from running a file whatever its word.

### Test a strategy seen elsewhere

`strategy check` with nothing named says what each kind of strategy needs. Given the full path of a file, it says which kind that is, and prints the commands that go on from there:

```powershell
alphalattice --workspace "<dir>" strategy check "/path/to/weights.csv"
```

| Kind | How it is tested |
|---|---|
| Words | Written as a file of your own, with what had to be assumed |
| Code of any framework | Read as text and written over as a file of your own. It is never run |
| Positions by day | Laid out by `analyze table` with the step `positions`, then `strategy new seen --from-table Seen --weight weight` |
| A curve alone, or what a backtest of your own returned each day, week or month | Answered at once by `strategy check "/path/to/returns.csv"`: what it made, and how that stands to cash, to an index and to luck, which is no verdict |

Give `strategy judge` what its publisher said as `--claim "@claim.json"`: the `source`, the day it was `public`, the `yearly` return as a share, its `costs` in basis points a side, the `first` and `last` day of the figure and how many versions were `tried`. Leave out what is not known.

- **The verdict comes first and is the same as for any file.** It counts as one try.
- **Then the same positions are priced again as the publisher priced them,** one difference at a time: the days, the costs, the close in place of the next open, and today's list where the file was judged on a dated one. It is worked out once and changes no verdict. A figure over days that were not all judged here is told over the days both have, with the others named and no part of the gap laid to them. Where a holding has no close that can be read, the step to the close is left out with how many there were.
- **How many versions its publisher may have tried,** for the lead still to pass, is said too. A count that they give raises the bar of this file alone.
- **A curve is set beside the same bar, and gets no verdict.** The CSV has a day and either what each row returned, as a share or in per cent, or what the account was worth, by the day, the week or the month. The answer begins with real or luck: how often luck alone does as well, how much of the record was judged and what a record alone can never show. It is told beside the pool where one is named, else beside cash and the index, and where those two part it says that it depends on what you would hold instead. Then comes what it made by itself and its error, and its leads: over cash, which is what BIL, a fund of Treasury bills, paid on the same days; over SPY, or `--beside` another symbol; and over the column of the file named with `--pool`. Each says for how many versions it is still past what luck gives the best of them; `--tries` says how many there were. Which of them counts is what the money would otherwise be held in, and the file does not say that. That holds only for versions fixed before any was tested. Where each was made from the best before it, luck goes far past such a mark, and only testing the rules here can tell. BIL has prices from 2007 on; for the days before, or where none of its prices stands here, nothing is taken off, and the answer says so. `--cash` gives a rate of your own, in per cent a year. The gain of each half of the record is told too, and among the first words where the two disagree. The leads over cash and over an index stop where the latest year begins, since those prices stay closed until a strategy is put to work; what it made by itself is told over all its days. Whether returns are shares or per cent is read from the numbers where they can only be one; where they could be either, the file is refused with both readings, and `--as share` or `--as percent` settles it. Then comes what a curve does not show: its list, its costs, its fills and what was known when. It counts as no try of a file.
- **What a curve cannot say, its answer names, with the way to settle it.** Versions tried elsewhere are given with `--tries`. It is judged on the whole file, the days its rule was chosen on included. A record by the day of two years or more that gains above cash more than three times its yearly swing is told first that so high a return most often comes from a price that was not yet known: move every decision one day later and run it again. Three is our own mark, above what long records by the day keep up; it is no proof of a mistake.
- **Money paid in or taken out is no gain.** A file is not judged where a column named `deposit`, `withdrawal` or `cash_flow` tells of a payment, nor what an account was worth where that leaps on a day as neither its other rows nor the index do. The answer names the column or the days, and asks for the account's return by day with the payments left out. A small payment does not stand out so, and in a file by the month even a large one may not: without a column of payments the answer says that any would count as gain or loss.
- **The unit is not guessed where two can be true.** A `%` sign, the column's name or `--as` says whether 0.5 is half the account or half a per cent. Without one, the reading is taken under which the account moves by at least 1% and swings by no more than 200% in a year; where both do, or neither, the file is refused with both readings. So is one in which a column fits per cent alone and another shares alone, with the names of the two.
- **Many versions in one file are one question.** The CSV has a day and a column of returns, or of what the account was worth, for each version. The answer takes the one that earned the most for its swings, or the one named with `--kept`, counts every column that holds a worth or a return as a try, names each column it did not read with why, and says how far luck alone takes the best of so many versions that know nothing: the level it passes half the time, and the one it passes one time in twenty. The mark is worked out as if no two versions were alike, so for versions that are much alike it is stricter than it need be. Whether more were tried than the file holds, nobody can read from it: `--tries` says so. The most ever told of a file is what counts, so asking again with fewer lowers nothing; the answer then adds what the version would need as one of those fewer, which is so where it was written down before the others were run.
- **A rule no file can hold is tested this way.** A file that sells short or borrows is refused by that name, and nothing here trades within the day. Write such a rule in your own code and hand over what it returned each day, or test the long half in a file of its own.

### What comes after a verdict

Every judged file that does not pass says how far it is from passing, the one or two causes that weigh most with their points a year, and what is known of each change that answers them.

- **Each change is one more try.** The answer says how many tries the question has had, how many are left and which has the highest lead against its error. A question has twelve unless you gave another number.
- **Where winning back all of its costs and its idle money would still leave a file behind its list, the answer says by how much.**
- **What comes next is not decided by the answer.** Whatever the verdict, the same two things can be done with the file: copy it for one change, or put it in an account with no real money, which asks you first. Your agent thinks through with you which of them, or neither, is worth it.

### Judge several versions at once

Does the idea hold with 10 names as with 40, weekly as monthly? Name every version before the first one runs, up to thirty, and one table answers.

```powershell
alphalattice --workspace "<dir>" strategy judge my-idea --vary HOLD=10,20,40 --vary parts=1,3 --idea "Fewer names lead by more." --label "how many names" --chance 0.3
```

`--vary` takes a line at the top of the file and the values to try in it. Each combination is written as a file of its own in `strategies/`, which you can read, edit and judge like any other. Versions you wrote by hand are named together: `strategy judge calm calmer calmest`.

- **The table** has a row for each version, in the order you named them: what it varies, its lead a year with the error, its deepest fall, what trading cost and how much stayed in cash. A sentence above it says how many passed. Ask for it at any time, from any coding app; until the last one has ended it says how far it is and when it should end.
- **The bar counts them all from the first run.** Eight versions raise it by eight, for every one of them, whichever ran first. So trying many values costs what it should, and none of them is picked afterwards.
- **It runs with your coding app closed,** one version after another. If the computer stops, it goes on inside the version it had reached.
- **A version you judged before** is not run again: its row shows the scorecard it has, with the bar it was held to then.
- **A version its check refuses** stands in the table with the reason. It saw no price, so it raises no bar. One that stops on a later day ends alone, and the next goes on.
- **You can end it early.** Those that ran keep their results; those that never began leave their bar and every later count. Ask for the same versions again and it goes on with the rest.
- **Each version runs on the list its own file names,** and is measured against that list. `--vary "universe=index: SP500,industry: Technology"` tries one rule on several lists. The table then has a column for the list and names no leader, since leads over different lists are not one contest. A list whose prices are not here is that version's own refusal; the others go on. Names written by hand go in a file of their own.
- **A research that said how many versions it will try holds a set to it.** A set that would pass the number is refused whole, with how many are left; leave some out, or say why with `--search-overrun-reason`.
- **The same versions are one set,** in whatever order you name them. One more version makes another set.

In the Workbench, the Research log shows the set as one entry, which opens on its table.

### Put it to work

`strategy deploy` asks you one question about a judged file: when it starts, what it takes the place of, and its scorecard's one line. Nothing starts before your yes.

```powershell
alphalattice --workspace "<dir>" strategy deploy my-idea
```

- **Your yes also opens the year that stayed shut.** The file is run over it before its first day, and you are shown what it and its list earned there. The day it was first opened is marked and stays marked; a later yes, on newer days or another version of its list, runs over it again. The result does not take your yes back: it is yours to weigh. To stop this file alone, take the deactivation your answer offers, or run `alphalattice strategy deactivate <package>` with the package it names; where several strategies are at work, the command without a name stops none of them and lists them. The others keep their accounts and their place on the daily schedule.

Add `--reason "why you stopped it"` to keep your words with the stop. You can
find them in the Record and see them with the stopped strategy using
`strategy show --package <package>`.
If the reason resembles a credential, the strategy still stops and the answer says the words were withheld.
- **It is a yes to those exact bytes.** An edited file is another strategy: check it, judge it and ask again. The one that ran settles what it decided, under its own name.
- **The old strategy comes back the same way,** by `strategy deploy` with its name.
- **It may run beside what runs now.** Answer the question with "beside it", or `--beside true` when an agent relays your yes. Each strategy then keeps its own book and record under the workspace's owner limits, and each starts from cash on paper. A limit holds for each strategy by itself. The new one joins the daily schedule when that is on; to leave it out, say so with your yes (`--off-schedule true`).
- **It runs on the list it was judged on.** Each day's list is read as the judge read it, and is compared with holding that list in equal shares. The question says how many companies the list has today and how many of them have prices here; the others stay out of the book. A list that changes needs no new verdict.
- **On a day the list falls short, the book stays as it was.** This happens when a list made by a rule has fewer than 30 names, or when more than a tenth of its names have no price or no factor. The day says so and names them. Nothing is filled in from another list.
- **Its risk is measured on your workspace's own list,** and the page says that too.
- **A file needs prices up to the last session.** If they end earlier, the answer says so and names the data update.

### Workspace limits on paper trades

[`strategy limits`](../guide/handbook/commands.md#strategy-limits) reads the workspace's caps on individual
stocks, sectors, daily purchases and sales, and drawdown. The daily record shows which
limits changed proposed trades. An existing holding can remain above a cap because the
limits do not force a sale. A drawdown pause prevents purchases while otherwise allowed
sales can continue. An agent may narrow an existing cap.

Use [`strategy set-limit`](../guide/handbook/commands.md#strategy-set-limit) to request a cap or resume
purchases. The Host asks for your decision before it sets a new cap, widens or removes one,
or resumes purchases after a pause.

## A model of your own

A model is one Python file in the workspace's `models/` folder. It says for each day which names it expects to earn more than the others, and holds nothing itself. Three commands take you from an idea to what it is worth:

```powershell
alphalattice --workspace "<dir>" model new my-model
alphalattice --workspace "<dir>" model check my-model
alphalattice --workspace "<dir>" strategy judge my-model --idea "Factors that paid lately go on paying." --label "ridge" --chance 0.3
```

`model new` writes a file that already works, a ridge over every factor that learns again each quarter. Change it as you like:

```python
name = "Slow ridge"
universe = "us-current-index-research"
ahead = 21
fit_every = "quarter"


def fit(day):
    x, y = day.learn(sessions=1260)
    ...
    return pd.Series(slope, index=columns)


def scores(day):
    return day.ranks.fillna(0.5) @ day.model
```

| In the file | What it says | |
|---|---|---|
| `name` | What a person reads. | required |
| `universe` | The list whose names it scores. | required |
| `ahead` | How many sessions it looks forward, from the next open. | required |
| `scores(day)` | A number for each name; the larger, the more it is meant to earn beside the others. | required |
| `fit(day)` | What it learns from past days, given back as `day.model`. | optional |
| `fit_every` | How often `fit` is asked. | with `fit` |

`day` is what a [strategy](#a-strategy-of-your-own) is given, without what a strategy holds, and `fit` learns [as a strategy's does](#let-it-learn-from-past-days); only `ahead` stands at the top, once for both. A file has no way to look ahead: it is given one day and nothing after it.

A name you leave out, or whose number is missing, has no score that day. `model check` also asks about a day for each factor on which no name has it, as when a source is late: the file may score some names or none, and must not break. `strategy judge` finds the file in `models/` or `strategies/`. If both folders have that name, give the workspace-relative path, such as `models/my-model.py`.

`strategy judge` asks the file about every past day and sets its scores against what each name then earned over the next `ahead` sessions. The scorecard opens with the same words as a strategy's, and one number stands behind them, the ranking:

- **The ranking** runs from -1 to 1. At 0 the scores say nothing about the order in which the names went on to earn, and 1 would be a perfect order. Good models stand at a few hundredths.
- **`first_names`** is what the 35 names it put first earned above the rest, before costs: what a book could hold.
- **`months`, `years` and `lately`** show whether it still works; `lately` is its last six months of days.
- **A day is read when enough of the list has a score and a return:** a hundred names, or four fifths of a shorter list. `names_read` and `days_left_out` say how many had them.
- **`since_written`** counts the sessions since its bytes were first entered, as a strategy's does, and gives its ranking over those it was judged on once there are enough.
- **It is one of the files tried.** A model and a strategy count together, since a strategy built on the best of fifty models is the fifty-first look at the same years.
- **Looking further ahead needs more years.** The returns after two neighbouring days share most of their sessions, so days are kept together in runs of 21 sessions, or of four times `ahead` where that is longer. A word needs at least 504 sessions and four such runs. We simulated a hundred models whose scores say nothing, over nine years at 21 sessions ahead: this rule called one of them better in 4 simulations of 100, and the t value an Alpha study prints would have in 36.

A scorecard says how a model ranked the past on one list. A book pays costs, which this does not count. The Workbench's Models page lists it beside the models a study trained, with each of its months.

## Add a tool

A tool answers one small question about the market or your book, such as "How much is Nvidia up this year?". Your agent asks that one with `alphalattice analyze look NVDA`. It needs no goal and no confirmation, and it changes nothing.

Add one when your agent keeps working out the same answer by hand. First ask the tools that stand, listed under [Source owners](#source-owners-and-expected-changes): a new option of one of them is often enough.

A tool is one folder under [tools](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/__init__.py), and for a question of this kind the folder's name is its command. [look](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/look/tool.json) is the example to copy.

| Step | File | How you know it is right |
|---|---|---|
| 1. Write the question, three ways a person would ask it in English and three in Chinese, what it can be asked about, its options, and each number it gives with its unit: `fraction`, `usd`, `count`, `ratio` or `years`. An option another tool has, such as `names` or `since`, is written `{}` and keeps its meaning. Its `shelf` is what the **Plugins** page says of it: what it does in one sentence, what it is not for, its glyph, and what it may read, write and reach. | `tool.json` | Step 6 names a missing part, a taken name or a field it does not know. |
| 2. Work the answer out. `answer` takes the options and the Host's readers by name, and returns a `Told`. | `work.py`, and one line in `__init__.py` | Its tests, step 7. |
| 3. Write the words of its sentence in both languages. | `words.json` | Step 6 compares the two languages. |
| 4. Say what the answer means and when it deceives. | `knowledge.md` | Step 6 refuses an empty entry, and writes "How it is used" from the declaration. |
| 5. Name the method each number rests on: `methods` in the `shelf` joins the answer's fields to [records of methods](#a-record-of-a-method), with `when` where a method is used only sometimes. A tool of several commands says in `given_by` which of them give a field, where it is not the first alone. A tool that works nothing out says `"NOTHING_WORKED_OUT"`. What an answer gives that rests on no method stands in `as_held`. | `tool.json`, and a file in `src/alphalattice/methods/` for a method that has none | `pytest tests/structural/test_method_records.py` names each number left without one. |
| 6. Bring it into the product, and again after each change of the declaration or the words: `python -m devtools.architecture.operation_registry --write`, then `python scripts/build_local_web_ui.py`. | None by hand | The first command prints nothing. The tool stands beside `look` in `alphalattice analyze --help`. |
| 7. Test it on prices you can work out in your head. Each test names what it proves, [registered first](https://github.com/xinglin-li/alphalattice/blob/main/tests/README.md). | `tests/unit/tools/<question>/test_work.py` | It fails when you change the arithmetic. |
| 8. Ask it of real data, and work each number out a second way, from the stored prices alone. | None | The two agree. |
| 9. Tell the agent when to ask it: one row with a person's words, the command and what to say of the answer. The first command of step 6 writes the Skill's index from it, and `python scripts/materialize_claude_host.py` the copy for Claude Code. | The rows under `guide` in [requests.json](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/interface/local_application/requests.json) | An agent given one of your three sentences asks your tool. |

**Work that commands do already** needs no code to stand on the Plugins page as a tool. Its folder has only a `tool.json`, with a name, the `commands` and a `shelf`, as [strategy_test](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/strategy_test/tool.json) has. A command belongs to one tool, so each use counts once.

**What the Host hands it.** Name the readers you need in `tool.json`:

- `courses(names)` gives what a dollar in each thing came to, a row a session. A name is a symbol, `SPY`, `book`, `strategy:<name>` or `sector:<name>`; the symbols and industries are those `data ask` reads. A company is asked for by its symbol; its name is understood once the workspace has the SEC's file of companies. The Host refuses an unknown name and offers the nearest. `courses(names, beside=True)` adds SPY and the first company's own Sector, in the same read. A company no list holds is brought here first: its course says `listed` false, and a name that has no price, or a strategy or an industry that is not here, is left out and told in `lacks`. `courses(names, every=True)` refuses instead, for a tool that needs every name.
- `book_now()` gives what the strategy at work holds.
- `last_filings(symbol)` gives a company's last filings.
- `session_after`, given a day and a count, names the session so many after it; and `said_ranges(of)` gives the ranges foretold before of a listing or a Sector.

**These rules apply to every tool.**

- **It counts from close to close.** With the book or a strategy among the names it counts everything from open to open, since a strategy trades at the open. The answer's `basis` says which.
- **The last day is the last session with a stored close,** never the clock's.
- **A number says what it rests on:** its days, how many, and its error where it has one. The declaration gives its unit.
- **Things side by side are told over the same days.** `together` in [readers.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/protocols/plugin_contract/readers.py) gives their returns on the sessions all of them have, and none across a gap.
- **What cannot be answered at all is refused by name:** raise `NotHeld` with a code, and write what it says and what to do next in [refusal_words.json](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/interface/local_application/refusal_words.json).
- **What the days cannot tell is left out and named** under `lacks`, with what it needs and what there is. Nothing is put in its place.
- **A statistic is taken from its owner,** such as [metrics.py](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/portfolio_backtesting/metrics.py) for volatility and drawdown, so a page and a tool never differ.
- **A session without a price is no quiet day.** `daily()` and `path()` leave it empty; a number that needs it is left out.
- **It gives no advice,** and it fetches nothing.
- **It changes nothing.** One that forecasts says so with `"effect_mode": "KEEPS_A_PREDICTION"` and names the reader `keep`, which no other tool is handed. `keep(forecast)` writes it down once, so the market can mark it, and gives back the one that stands: the first of its thing, day and span, or none where the market has opened since. The answer says which. A forecast says how often it is meant to hold, and how often such ones held before. [foretell](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/tools/foretell/tool.json) is the example.

**A second method** for the same question is one more file in a `methods/` folder beside `work.py`. With one method, it stands in `work.py`.

### A record of a method

A record says how a number is worked out: one JSON file in [methods](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/methods/__init__.py) for each result reached by one recipe, however many tools give it. The **Plugins** page opens it under each tool that uses it, and `alphalattice search docs "VaR"` answers with it, as it does when asked by the number's name or in a person's own words. [value-at-risk](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/methods/value-at-risk.json) is the one to copy, and [`methods.py`](https://github.com/xinglin-li/alphalattice/blob/main/src/alphalattice/capabilities/knowledge/methods.py) says each field.

- **Give it an `id`,** which is its file's name. A tool's declaration, another record and a question name it by that, so it stays when the words change.
- **Write it in both languages,** as a professional report would say it.
- **Type no number the code holds.** `numbers` names the constant, as in `alphalattice.tools.book_risk.work:ONE_IN_TWENTY`, and the sentence holds its place: `{quantile:.4f}`. When the code changes, the sentence follows.
- **Set a formula in `formulas`** where it says more than the sentence: what it gives, its TeX, and in `where` what each letter is, the code's numbers among them.
- **Say where it comes from:** the keys of its papers in `sources.json`, or in `ours` why we chose it ourselves; the library's own object in `library`; and in `guide` the section of that library's user guide that explains it, at one commit of its source.
- **Say where it fails:** when, how one sees it, and what to do then.
- **Say what it was checked against,** with the test that does so, or `null` where none does yet.
- **Work one small case through** in `example`, with the libraries alone: a test reads its lines and checks each number they type against the case's `given` and the record's `numbers`; the lines are not run. A number of the recipe stands in its lines as a variable of its name in `numbers`, and the example lists it in `numbers` of its own (`quantile = ndtri(0.95)`), so the example fails when the code's number moves. Every other number is the case's, and `given` tells it.

## Formula extension

[Formula factors](../guide/handbook/formula-factors.md) describes the bounded numerical language and preprocessing recipes. Ask for a plan on the chosen input and a trial against compatible Factor-handoff Alpha evidence, or a Portfolio built on it. Inspect the review's contract, coverage, comparisons and search counts. Completion does not activate the factor; `NOT_COMPARED` claims no metric change.

An eligible factor's activation on **Features** adds a daily catalog entry. The next data update rebuilds the Panel; older Panels retain their recorded catalog. Point-in-time formulas can be eligible with an admitted recipe. Sector-return formulas remain research-only until the daily build carries their Sector input.

## Alpha model extension

This is the road for a model that ships with the product's own source and that its Alpha studies fit. For research in your workspace, write [a model of your own](#a-model-of-your-own). Create an editable model declaration with the scaffold command:

```powershell
alphalattice model scaffold --save-declaration "<workspace>/output/<session>/model.yaml"
```

Edit the declaration for your model, then create its adapter and contract test:

```powershell
alphalattice model scaffold --file "<workspace>/output/<session>/model.yaml"
```

Read the model's contract and sandbox through `model list`. `model check <model-id>` checks protocol, axes, routing and deterministic behavior, including a row predicted alone. A dependency outside the lock needs the project dependency decision described in the guide.

`model sandbox <model-id>` copies the workspace before running its trial, so the source workspace must be at rest with its Host stopped. It runs the Alpha study supplied with `--file` using the model and recipe, checks earlier stored verdicts and records the trial. Without a supplied study, it uses the latest completed Alpha development study that names a model. Add `--keep` to retain the copy for inspection.

Model activation is the person's decision, made on **Plugins** or by answering the agent's one-line question; the agent relays their words through `model activate` with `person_confirmation`. Activation requires a passed contract and sandbox for the same declaration and numerical binding. A changed model inherits no old pass. Deactivation removes catalog admission; saved studies keep their exact readback. Model activation and family qualification are distinct: neither a check, sandbox nor favorable research result establishes future performance.

See [Choose the research question](../guide/handbook/research-flows.md#choose-the-research-question)
for family qualification and current-refit rules.
