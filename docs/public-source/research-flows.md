# Research dependencies and results
Last checked: 2026-12-25 against 0.3.0 at develop `86dae6bb858cb3f2b372f4b6e79fa8c4a03e9908`

State the question you want answered. A prepared workspace or installed strategy starts from its strategy controls; new Factor, Alpha, Risk or Portfolio exploration follows the dependencies below. The [research-agent guide](../../AGENTS.md#choose-the-path-by-intent) owns the steps your agent takes from `workspace show` and each answer's offered requests.

Factor studies screen returns over 1, 5 or 21 trading sessions, with 1 as the default.
To study a roughly monthly holding period, set `factor.prediction_horizon_sessions`
to `21` in the declaration from `alphalattice study controls`. The report uses that
horizon, accounts for overlapping returns and adjusts for the full factor family.

```mermaid
flowchart LR
  I[Research input] --> F[Factor]
  F --> C[Curation and handoff]
  C --> A[Alpha]
  I --> R[Risk]
  A --> P[Portfolio]
  R -->|when allocation reads Risk| P
  P --> E[Evidence and CRO]
```

## Choose the research question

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

An activated agent model can be qualified with its declared family. Its current refit seals the state produced by its own adapter and binds the numerical configuration and projection. For kinds other than `LINEAR` and `TREE`, stability compares training error and the current scores' mean, spread and coverage with the development folds. An agent-projected tree is refused as `ALPHA_CURRENT_REFIT_AGENT_TREE_UNSUPPORTED` because tree diagnostics read the installed family. The [model extension path](extending.md#alpha-model-extension) describes its contract, sandbox and activation requirements.

Risk can run in parallel on the same input. An allocation that reads Risk requires a compatible completed study in `portfolio.risk_task_id`; the equal-weight tranche rule refuses that field. A report-only Risk link can describe an equal-weight book without recalculating its weights or claiming covariance-based sizing. Compare books on compatible support and read metric units with values.

## Reuse lessons from research

Before planning a new study, use `experience recall` with its question in the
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
cites none as uncited. Find saved experiences in `experience list` alongside
trials and notes. The list shows the reviewed subject, verdict, lessons,
facts and whether those facts still stand. A Goal's `experience brief`
reads its experiences before those of other Goals of the same kind and
counts any left out by the budget. Use the brief's `--known-at` for an
earlier cutoff. `experience research` reads the strategy files and studies
tried for a Goal, in order, with what each came to and the newest lesson saved;
without `--goal` it reads those tried for none. The [command reference](commands.md) also covers read-only
`experience sql`.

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
what its review came to, or that it was not reviewed. Your own sentence, and
when you first opened a work in the Workbench, go into no report. What an earlier version did not keep reads as not known.

Work done before this version is in the list too. For the first moments after an
upgrade a goal may stand as still being read, until its own record has been
opened.

## Read an installed strategy's book and positions

A date's positions are reviewed on their own publication. Use `strategy-book review --update` to start or join the open review, then follow the directory and next step in the answer. The Host carries the review through Analysts and the CRO to publication and answers at each checkpoint. For historical evidence, the whole-support book's review replays the complete supported interval. [Review guide](../../AGENTS.md#review-the-dates-positions)

An open first-use goal delegates activation within 24 hours of opening, and activation admits the first update for the first use's date in the same act; the [guide](../../AGENTS.md#run-the-first-use-from-the-persons-sentence) explains the delegation and the person's decisions. The person stops it by telling their agent, or with **Stop** on the Workbench's **Performance** page. Activation binds the component models, required calibration and sealed last book state; it performs no fit and publishes no future result. A changed package needs a new whole book and activation.

Before activation, inspect `strategy_dates.information_cutoff` and the conditional `first_actionable_session`. The cutoff combines required component information; an unknown cutoff stays `null`, with sources, detail and a known lower bound. The first forward decision can precede actionability. The first actionable session is the planned entry strictly after activation, or after the current clock in a conditional offer. Earlier forward sessions through the cutoff are causal replay inside the research window, never out-of-sample evidence.

The activation offer's `review_holdings` are the book's last sealed holdings with their decision and entry sessions (`BOOK_LAST_HOLDINGS_NOT_NEXT_POSITIONS`); read its `review_standing` separately. The first forward update publishes the next positions. If the Daily review expires before entry, its readback gives the expiry and entry times and points to the book's Evidence preview for a fresh cutoff. Hold positions only from the first actionable session; read each publication's basis, dates and `claim`, with its Risk and CRO status. These are research positions, never orders or advice. Read the [guide's forward path](../../AGENTS.md#run-an-installed-strategy-forward) for updates and the returned horizon, about eleven months after the latest completed session at activation. A newer book is needed beyond it. Only a person enables daily research automation for named packages in **Settings**. The automation runs while Local Web serves the workspace. A separate daily-network yes remains the person's permission after the first-use delegation ends; each admitted network step names that permission in its answer and in activity when observation is available. See [Privacy](privacy.md#workspace-network-and-consent) for the exact question, default SEC budget and how to stop it.

For the daily road, name the date on which the positions will be entered. A plan's `positions_for` distinguishes that trade date from the preceding formation close; follow its offered run and read the published positions before preparing their review. The workspace data rule can decide an update's data cases and dividend-related history audits within the authority and bounds described in [Data and care](data-and-care.md#updates-and-data-issues).

On later days, Evidence omits filing revisions already read and reuses earlier selections when their recorded inputs and bindings still match and verify. Analysts receive the new filings; earlier readings supplied as context are not new evidence to cite. Changed inputs require a fresh selection, and coverage gaps remain explicit.

When the admitted SEC filings include an amendment for the same report period, typed disclosures read each section from the latest filing that carries it. A Part III amendment leaves the original's financial sections effective. The packet identifies the filing for each typed observation and records the amendment's declared scope alongside it. Both filings remain available in source history.

## Read review standing and claim limits

Evidence preparation reports admitted source scope and gaps. Analysts provide cited issuer findings; the CRO separately challenges the exact book against them. Both give judgment without computing weights. Approved bundles preserve source restrictions. Read review standing, contrary evidence, citations and coverage together: a published review may be incomplete.

Result standing separates comparison, execution, contract, evidence and activation. A completed study is not activation. Its [temporal statement](temporal-statements.md) distinguishes evaluation, earlier input history, membership backfill, survivorship, Sector treatment and price basis. Pre-T0 history is not complete point-in-time membership or Sector history; fixed costs are not a capacity model. Development comparisons, qualification and publication establish no future returns or trading service.
