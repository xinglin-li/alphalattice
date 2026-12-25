# Change and extend the workspace
Last checked: 2026-12-23 against 0.2.16 at develop `b427c08e0028fd70cdb85d9916fbdef4e600fdfc`

Ask your agent to fix a runtime defect or propose a strategy, Alpha model or Feature. The editable checkout is your workspace to change. Explain the intended behavior and inspect the resulting contract, research evidence and eligibility before deciding on activation. The [research-agent guide](../../AGENTS.md#change-the-checkout) owns code recovery and the [person's decisions](../../AGENTS.md#what-only-a-person-decides).

Use the [plugin author guide](plugins.md) to scaffold and verify a workspace factor with the installed CLI, then enable the verified fingerprint and obtain the person's approval for recorded results. Installed Evidence sources use the `alphalattice.evidence_sources` entry-point group. The Host admits their material and publishes the resulting Evidence.

## Source owners and expected changes

Extend the existing declaration and execution path. A new file alone does not register a capability.

- **Strategies:** [installed_strategies.py](../../src/alphalattice/investment/portfolio_strategy_lab/policies/installed_strategies.py) declares packages and score sources through `install_frozen_strategies`. [strategy_package.py](../../src/alphalattice/investment/portfolio_strategy_lab/application/strategy_package.py) owns the package, score-source and installed-binding contracts. Each capability binds the identity of its admitted evidence. Historical four-component replay takes a BLAKE3-sealed manifest that binds the installed strategy, support axes and each component's score array. Installation produces a package. Its reviewed whole-support book and forward positions follow the [strategy research path](research-flows.md#read-an-installed-strategys-book-and-positions).
- **Alpha models:** [model_scaffold.py](../../src/alphalattice/capabilities/alpha_modeling/model_scaffold.py) creates an adapter and `.model.yaml` under `capabilities/alpha_modeling/extensions/`, plus its contract test under `tests/alpha_research/`. The author implements `fit` and `predict`; the model's contract and sandbox determine its eligibility.
- **Features:** [factors/registry.py](../../src/alphalattice/foundation/feature_engine/producers/factors/registry.py) owns `RegisteredFeatureKernel`; [factors/catalog.py](../../src/alphalattice/foundation/feature_engine/producers/factors/catalog.py) registers kernels and recipes. [arithmetic_identity.py](../../src/alphalattice/foundation/feature_engine/producers/arithmetic_identity.py) declares method-family owners, and [factors/specifications.py](../../src/alphalattice/foundation/feature_engine/producers/factors/specifications.py) declares formula, boundaries, clock and admission. Registration adds no columns to a sealed Panel.

Your agent checks the changed owner and its consumers in the checkout's locked environment. Keep the original Goal, Task and error for recovery; a lawful refusal remains a limit to respect. A changed computation produces new method and Program identities and result evidence. Earlier sealed results retain their method, inputs and artifacts when their integrity bindings remain valid; current reuse or replay can be refused if the recorded method is no longer admitted. Equal meaning across an identity change requires an explicit successor record.

An identity or evidence-binding refusal is resolved at its source or input cause. Stored results, receipts, hashes and bindings are never edited to force a pass. A new computation supplies evidence for changed methods or inputs.

## A strategy of your own

A strategy is one Python file in the workspace's `strategies/` folder. Two commands take you from an idea to a file AlphaLattice accepts:

```powershell
alphalattice --workspace "<dir>" strategy new my-idea
alphalattice --workspace "<dir>" strategy check my-idea
```

`strategy new` writes a file that already works: it holds every name of its list, each the same. Add `--like momentum` to start from the 35 names that rose most over a year, with half the money in cash while the market is rougher than it was over the year. Then change `positions(day)`, which answers each day with a share for each name to hold from the next open:

```python
name = "Calm names"
universe = "us-current-index-research"
parts = 21
largest_name = 0.06


def positions(day):
    calm = day.factors["vol_63"].dropna().nsmallest(30)
    weight = 1 / calm
    return weight / weight.sum()
```

- **`day`** gives that day's `date`, `names`, `factors`, `ranks`, `sector`, `returns`, `scores` and `held`, as pandas tables. The file you start from says what each one is, and `strategy new` prints the formula of each factor. A past day holds no `scores` yet, so `strategy judge` refuses a file that asks for them, before it is entered or counted.
- **`universe`** is the list whose names the file may hold. `us-current-index-research` is your workspace's own list, and today the only one a file can be judged on.
- **`parts`** splits the money into equal parts, and one is due each session. `positions` answers for the part that is due.
- **`largest_name`** is the most one name may be of the whole book. What is above it goes to the part's other names, and what fits nowhere stays cash.
- **A share** is a number from 0 to 1, and a day's shares add up to at most 1. The rest is cash.
- **A name that leaves the list** can be kept or sold, not bought. `return day.held` leaves the part as it is, that name included.
- **A name with no price that day** cannot be traded: the part keeps what it holds of it, and what was asked of it beyond that goes to the part's other names on the list, up to their limits. What none of them can take stays cash.

`strategy check` runs the file in a process of its own on made-up days, a dozen or one more than its `parts`, asks the same days again in another order, and stops at the first fault with its line, its day and what to change. A strategy has only `day`: it cannot open files, reach the network or keep something between days. Its process has 2 GB of memory, one thread and 10 seconds for a day. This guards against a mistake in your own file or your agent's, not against a file written to do harm, so read a stranger's file before you run it. On macOS the memory is watched, and the answer says so. On Linux the check needs a systemd user session, which is what holds the process to its memory; without one it says so and runs nothing.

The exact bytes that pass are kept under their hash, and an edit makes another strategy. A passed check says that the file runs. It says nothing about returns; `strategy judge` does.

### Research its days with your own tools

`strategy days` writes what `day` holds for a span of past sessions to a folder, as Parquet files that pandas, Polars or DuckDB reads:

```powershell
alphalattice --workspace "<dir>" strategy days --first-day 2024-01-02 --last-day 2024-12-31
```

- **`factors`**, **`ranks`** and **`returns`** are the three tables, each a folder of files. `pandas.read_parquet("<folder>/factors")` reads one whole. `about.json` says what each table holds and which version of each input its days were read from. The returns are simple returns with dividends; a factor made from returns, such as `mom_252_21` or `vol_63`, is made from log returns.
- **A past day is given as it was known at its close.** A day that AlphaLattice lived through with you is read as it stood when its book was made. If it has no book made in time, but its factor values were there by the next open, it is read as it stood at that open. Any other day, an earlier one or one that AlphaLattice was off for, is made from the history as it was fetched later, and `about.json` says so. A value that the store can no longer give back as it was is refused by name, never replaced with today's.
- **The last year stays shut.** An export ends one year before the last session your workspace holds. That year judges a strategy once, and an idea chosen after seeing it would be judged on what it already knew.

### Judge it beside its own list

`strategy judge` runs a checked file over the past, one day at a time, and shows one scorecard: what the file earned beside simply holding every name of its list, the same amount in each.

```powershell
alphalattice --workspace "<dir>" strategy judge my-idea --idea "Calm names fall less, and that adds up." --label "low volatility" --chance 0.3
```

Before the first day you give the idea in a sentence, a short label, and the chance you think it has to beat its list. They are written down with the file, so nobody can change them once the result is known. When the run ends, the scorecard says whether the chance came true, which is when the file ends ahead of its list, whatever the word, and how far off you were: 0 is best and 1 is worst. A span too short to tell, or a file that did not run, scores nothing.

Two more things are known only while you work, and nobody can say them later. `--change` says in one sentence what you changed from the try named in `--changed-from`. `--considered` lists up to five ideas you weighed and did not run, each with why, as `'[{"idea": "Weight by size.", "why": "It is the list again."}]'`, or `[]` for none. A file is judged without them too, and the answer names what was left out under `not_given`.

The scorecard opens with one word for the difference between the two, after costs of 5 basis points a side:

| Word | What it means |
|---|---|
| better | The lead is larger than luck gives, counting every file you tried. |
| worse | The file fell behind its list by more than luck gives. |
| cannot be told from luck | Most files end here, good ideas included. |
| the span is too short to tell | Fewer than two years were judged. You see the measures, and how many more sessions a verdict needs. |
| did not run | The file stopped on a day; the scorecard says which and what to change. |

- **Every file you try raises the bar.** Among a hundred ideas a few look good by luck alone. The scorecard shows how many files this computer has tried, the word the file had when it was judged, and the word its lead would get today.
- **A verdict needs four years of prices in your workspace:** one to show the file on its first day, two to judge it on, since a shorter span cannot tell luck from skill, and the last, which stays shut.
- **The words assume an edge that holds over the whole span.** One that comes and goes for months is called better by luck two to three times too often.
- **The same bytes are judged once until a month has passed.** `strategy judge my-idea` alone always shows the newest scorecard they have. With an idea, a label and a chance it shows that scorecard too, unless the span now ends a month or more later than the one they were judged on: then they are judged again, as a new try with the idea and chance you give now. The file still counts once among the files tried. An edit makes another strategy, with its own entry.
- **A run that stops goes on from the day it reached,** with the same command, and reads every price and list as they stood when it began. It begins again, still as the same try, after an update that changes the factors. If one of those older values can no longer be given back, the run says so and stops, and the try stays open. To judge the idea on what is known now, edit the file and enter it as a new try.
- **A file is a try of the goal it was judged for.** Judge it while a goal is open in your session, or name one with `--goal`, and `experience research --goal <goal-id>` shows that research whole: its question, each file in order with its lead and the lead it needed, and what each was changed from. A file two goals ask for is judged once and is a try of both. A goal of its own never lowers the bar: it still counts every file this computer has tried.
- **The last year stays shut here too.** No price of the last year your workspace holds is used, and the scorecard names the last session whose prices were.

A scorecard describes the past on one list. It is no promise, and nothing stops you from running a file whatever its word.

## Formula extension

[Formula factors](formula-factors.md) describes the bounded numerical language and preprocessing recipes. Ask for a plan on the chosen input and a trial against compatible Factor-handoff Alpha evidence, or a Portfolio built on it. Inspect the review's contract, coverage, comparisons and search counts. Completion does not activate the factor; `NOT_COMPARED` claims no metric change.

An eligible factor's activation on **Features** adds a daily catalog entry. The next data update rebuilds the Panel; older Panels retain their recorded catalog. Point-in-time formulas can be eligible with an admitted recipe. Sector-return formulas remain research-only until the daily build carries their Sector input.

## Alpha model extension

Create an editable model declaration with the scaffold command:

```powershell
alphalattice model scaffold --save-declaration "<workspace>/output/<session>/model.yaml"
```

Edit the declaration for your model, then create its adapter and contract test:

```powershell
alphalattice model scaffold --file "<workspace>/output/<session>/model.yaml"
```

Read the model's contract and sandbox through `model list`. `model check <model-id>` checks protocol, axes, routing and deterministic behavior, including a row predicted alone. A dependency outside the lock needs the project dependency decision described in the guide.

`model sandbox <model-id>` copies the workspace before running its trial, so the source workspace must be at rest with its Host stopped. It runs the Alpha study supplied with `--file` using the model and recipe, checks earlier stored verdicts and records the trial. Without a supplied study, it uses the latest completed Alpha development study that names a model. Add `--keep` to retain the copy for inspection.

Model activation is the person's decision, made on **Models** or by answering the agent's one-line question; the agent relays their words through `model activate` with `person_confirmation`. Activation requires a passed contract and sandbox for the same declaration and numerical binding. A changed model inherits no old pass. Deactivation removes catalog admission; saved studies keep their exact readback. Model activation and family qualification are distinct: neither a check, sandbox nor favorable research result establishes future performance.

See [Choose the research question](research-flows.md#choose-the-research-question)
for family qualification and current-refit rules.
