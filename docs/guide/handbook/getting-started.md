# Getting started


Open a new, empty folder in your agent app and [install AlphaLattice there](install.md). Then say what
you want to know. This page goes from the first question to the first portfolio.

To hand the setup to your agent, give it the repository's link and one request. It follows
[For AI agents](https://github.com/xinglin-li/alphalattice/blob/main/README.md#for-ai-agents), sets the folder up and asks you to open a new session
and send the request again. The Claude Code plugin goes on in the same session.

## Ask a question first

Ask about any company, fund or index by its name or symbol:

```text
How has Rocket Lab done this year?
```

AlphaLattice makes the workspace, reads that company's public prices and answers. Your question is the yes
to read them, so nothing is asked first. There is no list to choose first. An industry, a ranking or a strategy needs a list; the answer
says so and names the first use, which can come later in the same folder.

## First preparation

For research positions on a day, name the day:

```text
Positions for December 22, 2026, reviewed.
```

1. Your agent prepares the Nasdaq-100's data and runs one short strategy file, which you can open, ask
   about and change. For some 500 companies and two trained models, ask for the S&P 500.
2. It follows the day's positions through a review of the companies' SEC filings and a committee, and
   writes the report.
3. While you read, the prices of the earlier years come in by themselves and the file is judged on them,
   each day read on the companies the index held that day. **Strategies** then shows the result and names
   each company whose prices are missing. Nobody asks you for this; stop its Task on the page to end it.

### The one question it asks

First use asks whether to keep the workspace up to date each day, and goes on without waiting for your
answer. A yes allows, until you say stop:

- market data and SEC filings within the default budget: 3 per issuer, 600 documents and 3 GB overall;
- up to three helpers of your agent to read the filings, on your own plan's usage. In an app that starts no
  helpers, the question says that the same agent reads them;
- once the first use is over, the daily update of the strategy that runs;
- the changes an index makes to its own companies, once two trading days have read the same change and none
  between them read another. The report names who joined and who left, and the next trading day's names the
  position that exits.

It still asks you about an unusual change, such as many companies at once or a company that only changed
its ticker. You can change any part by saying so.

### What your agent may do for you

Your first sentence becomes the goal, and nobody rewrites it. For 24 hours your agent handles the
preparation and starts the strategy, and tells you each act. A finished, abandoned or expired first use
ends that. The yes to the daily update stands until you take it back. The
[agent guide](https://github.com/xinglin-li/alphalattice/blob/main/AGENTS.md) lists [what only a person decides](https://github.com/xinglin-li/alphalattice/blob/main/AGENTS.md#what-only-a-person-decides).

## Each trading day

With the daily update on, prices and research positions are updated on every trading day while
AlphaLattice runs. The update does not review by itself. For a reviewed report, open a new session in the
same folder and say `Positions for <next session>, reviewed.` It updates the data, reviews that day's
positions and follows your committee setting. It asks nothing further unless a decision is yours.

The update begins two hours after the US market closes, as a rule at 18:00 in New York. If the computer is
asleep then, the update begins once it wakes. If it was off, AlphaLattice has to run again first, because it
does not start with the computer. Ask your agent, for example: `Bring my positions up to date.` One update
then works out every trading day that was missed, in order.

Positions that are ready before the market opens for them are in time. Later ones are kept and marked as
not in time, and do not count when AlphaLattice says
[how the strategy has done since it began](https://alphalattice.dev/docs/positions/own-strategy/#watch).

A first use holds its own committee. A later day gives the portfolio manager's view instead; ask for a
committee on one day, or on every day, whenever you like.

Ask the agent to stop the book or to run [another strategy in its place](https://alphalattice.dev/docs/positions/own-strategy/).
**Daily update** in Settings turns the automatic updates off. **Stop** in the Workbench ends a goal; a
running Task is canceled separately.

## Try a strategy idea

```text
Does buying last year's biggest winners beat holding the whole list? Try eight versions, one change at a time.
```

Your agent writes the versions and judges each. Read a version's return together with its verdict, how many
were tried and which days were judged ([how to read it](https://alphalattice.dev/docs/guide/strategy-lead/)).

- `strategy judge` with `--vary` writes and judges a set of versions of one file. Name several files together,
  without `--vary`, to judge files you have.
- `universe` in each file chooses the list, from those the workspace can read.
- `strategy new my-idea --from-table ranked --score score` starts from a saved table that already ranks the names.
- `strategy limits` shows the limits you have set. Tell the agent what to cap; it asks for your decision
  where one is needed.

On **Evaluation** you adopt a finished result, ask for another try or drop it. See
[a strategy of your own](extending.md#a-strategy-of-your-own).

## Look before you begin

- **Example workspace:** run `alphalattice demo`. It opens a finished workspace in
  your browser: a strategy, its holdings over a few days, the reviews and one
  research with every version it tried. Nothing is downloaded, no agent runs and
  nothing can be changed in it.
- **Five-minute trial:** say `Show me a five-minute trial.` It downloads about
  150 MB the first time: prices of the Nasdaq-100 stocks, SEC filings for the
  eight it reviews and two small models that search them. All of it stays on this
  computer, and the trial's network access closes when it ends. The agent ranks
  the Nasdaq-100 by each stock's return over the past year, its last month left
  out, reviews the first eight and shows a sample report: an illustration, never
  positions to hold.

## When it stops or refuses

Every answer names a next step. A refusal says what is missing: data, a permission or a decision of yours.
Read the reason, then run the command it gives.

- After a fault in a first use, the agent follows the printed step in the same workspace. What was done stays.
- When the price provider asks to wait, the stocks and names already fetched are kept, and the preparation
  goes on from there.
- When the Host stopped after it took a piece of work, the answer shows how to start it again and read that Task.

[Data and care](data-and-care.md) explains recovery.

## Network access

A question that names its companies, funds or indexes lets AlphaLattice read what is public of them, for that
question alone. For anything more, such as a first use, a whole list or the daily update, your agent asks you.
A first use never replaces your own setting. `ALPHALATTICE_NETWORK_DISABLED=1` keeps AlphaLattice offline
even where the workspace allows access. Research computes offline.
[Privacy](privacy.md#workspace-network-and-consent) gives the exact words of consent, what is shown of each
access and how to stop it.

## Measured preparation and CPU budget

In 0.3.3's measured runs on the Nasdaq-100, first use reached the committee's
report in 9.6 minutes with Claude Code and Haiku and 17.0 minutes with Codex and
GPT-6 Luna; the [0.3.3 release notes](release-notes.md#033) hold the table.

```powershell
alphalattice cpu-budget show
alphalattice cpu-budget set --cores 8
alphalattice cpu-budget set --cores auto
```

`show` reports capacity, load and work. `auto` uses processors not already
busy when work starts; a positive count bounds preparation CPU use without
changing the calculation. Start AlphaLattice again for a changed budget to hold everywhere.

[Research flows](research-flows.md) explains the research choices, [CLI](cli.md) answers and their next
steps, and [Third-party data](third-party-and-data.md) the sources, model packs and their terms.
