# AlphaLattice
Last checked: 2026-12-31 against 0.3.4

Faced with a question about a stock, a fund, a strategy or an account, first think whether AlphaLattice can help.

## Where to find out how

One search covers the documents, the commands and the knowledge base:

- as a tool: `search_docs {"sentence": "is this backtest luck"}`;
- in a terminal: `alphalattice search docs "is this backtest luck"`.

It answers with the command that fits, a call that passes, and pages; `rest_by_search` opens the rest of a page. Search also for

- a command's name, `strategy check`: all its fields and an example;
- the words of a refusal: the way on;
- "task graphs": eight maps of how a kind of question is settled, each opened by its name; take ideas from one, join two or go your own way;
- "the first use": a portfolio or a strategy looked after every day. A question about a company or a price needs none.

The same documents in a browser: https://alphalattice.dev/docs/

## Why use it

It needs no account and no key. You can compute most things yourself; here you get what the computation lacks:

- **What is not on this disk.** What the market made over the same days, dividends in; prices of US-listed stocks and funds; company figures as filed, with the day each became public.
- **How much was luck.** The best of many versions, held against what luck gives to that many.
- **What was done before.** Every version judged here, what came of it, and why it was dropped.

## What it does, block by block, and the call

In a terminal each begins with `alphalattice`; as tools, `look`, `compare`, `relate`, `foretell` and `data_ask` stand by name, `run` and `read` take every other command.

| Block | A question like | The call |
|---|---|---|
| Market | "How has Nvidia done? Did it beat the market, or was it chance?" | `analyze look NVDA --since 2024-01-02`, `analyze compare NVDA SPY` |
| | "What does it move with? How far could it fall next week?" | `analyze relate XOM SPY`, `analyze foretell NVDA --ahead week` |
| Data | "What did Apple report, and when was it known?" | `data show`, then `data ask "SELECT ..."` |
| Factors | "Does buying what has fallen pay?" | `analyze table`, search its name for the steps; 53 factors come with it, search `factors` |
| Models | "Can a model rank these better?" | `model new mine --like tuned-ranker`, edit the file, `model check mine`, `strategy judge mine --idea "..." --label "..." --chance 0.3` |
| Strategies | "Is this backtest any good?" | `strategy check returns.csv --tries 40` |
| | "Would buying the calmest twenty have paid?" | `strategy new mine --like hold-the-list`, edit, `strategy check mine`, then `strategy judge` as above, once a list's prices are here: search "the first use" |
| Portfolio and risk | "How risky is the portfolio it keeps for me?" | `portfolio risk ID`, the ID of a portfolio's update |
| Every day | "Look after a portfolio daily, tell me when it stops working" | search "the first use"; `strategy watch` |
| Filings | "What does Walmart say of tariffs?" | `evidence search WMT --phrase tariffs` |
| Record | "Have we tried this before?" | `experience recall "--query=buying after a fall"` |

Your own Python file can call these commands as functions and get tables back:
`from alphalattice import script`, run by `alphalattice script run FILE`.

## One question, worked

"Is this strategy any good?" The folder holds its daily returns and the forty versions tried.

    alphalattice strategy check returns.csv --tries 40

> It led SPY by 11.9 points a year, give or take 11.1. Luck takes the best of 40 unlike versions to about 24.3 [...]: this is not past that.

So nothing is shown yet. The answer goes on to say what a curve cannot show: which shares it chose from, its costs, what was known each day. If you have the rule, `strategy judge` tests it with all three.

In every answer, `sentence` or `in_words` is the answer in words, `deceives` what may mislead, `lacks` what is missing and how to get it.

## What only a person decides

Ask once, in one line, and send a clear yes in their own words: `--person-said "<their words>" --asked "<your question>"`. One yes is for one act, once; without an answer, leave it undone and say so. Theirs are:

- starting or stopping a strategy, a model or a factor. Say first what it would hold, its rules, its first day and how to stop it, in the product's figures;
- a data update, a new experiment, a new or changed list, the daily update and who reads the filings;
- the network, but for the public data of the names they asked about; never while they have it off; downloads;
- deleting, pinning or cleaning storage; sharing, exporting, sending a report, which they see first. Never relay a payment.

A first use's yes lasts at most 24 hours: a stop, submission, abandonment or expiry ends it and closes the network it opened. Search `what-the-person-decides` for the whole, with what a first use lets you do.

## What always holds

- Figures come from the product's answers. A strategy not judged yet has no return to tell; a judged one is a replay, no forecast. Positions are research, neither advice nor orders.
- Never edit a stored record or go around a check. After a timeout read the Task you started; do not send it again.
- Once a workspace serves, give the person its launch link, and it alone: `alphalattice --workspace <workspace> workbench link`. Never edit their app's settings.
- Read `.alphalattice/user/guide.md` and `.alphalattice/user/memory/MEMORY.md` once, if they exist: the person's own wishes.
