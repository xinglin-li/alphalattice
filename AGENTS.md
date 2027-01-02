# AlphaLattice
Last checked: 2027-01-01 against 0.3.4.1

Market data, tests against luck, and a memory for questions about stocks, funds, strategies, accounts and portfolios. It runs on this machine and needs no account and no key. Faced with such a question, first think whether AlphaLattice can help. For arithmetic on numbers you already hold, or work on other code, you need none of it.

## Where to find out how

One search covers its documents, its commands and its knowledge base. Say in a sentence what you want to do or know: `search_docs {"sentence": "is this backtest luck"}` as a tool, `alphalattice search docs "is this backtest luck"` in a terminal. It gives the command that fits, a call that passes, and pages; the words of a refusal find the way on.

| Your situation | What is there for it | What comes back |
|---|---|---|
| The question seems to rest on something from before: what was tried, what was decided, or why | a long-term memory: `direction list` (what the person said and settled), `record list` (the work done here) | their own words and each piece of work, with its day |
| The person settles, drops or puts off something | it can be left there: `direction keep --said "Drop buying the dip: 0.2% a trade eats it. Look again in March."` | the next conversation in this folder finds it, in any app |
| You need prices, or how something did | `analyze look NVDA --since 2024-01-02` | the return with dividends, and SPY's over the same days |
| Did it beat the market? | `analyze compare NVDA SPY` | the lead, its error, and whether chance gives as much |
| How did an account do? | `analyze compare statement.csv SPY`: a date, the account's value, and a column of deposits and withdrawals where there were any | what the investments made, beside SPY; a payment not marked would count as gain or loss |
| What does it move with, how far may it go? | `analyze relate XOM SPY`, `analyze foretell NVDA --ahead week` | a range, and how often such ranges held |
| What did a company report, and when? | `data show` lists the tables; `data ask "SELECT ..."` | the figure as filed, and the day it became public |
| What does a filing say? | `evidence search WMT --phrase tariffs` | the passages, with their links |
| Is a backtest any good, or which of many versions? | `strategy check returns.csv --tries 40`: a date column, and a column of daily returns for each version | the lead held against luck, in one sentence first |
| Test a rule of your own on a list of stocks | `strategy new mine --like hold-the-list`, edit the file, `strategy check mine`: does it run. Then, once a list's prices are here, `strategy judge mine --idea "<why it should pay>" --label "<its name>" --chance 0.3`, your own odds that it holds | from `judge`: its lead after costs, held against luck |
| A portfolio looked after every day (the "first use") | `search docs "the first use"` | how it begins, and what the person decides |

In a terminal each line begins with `alphalattice`. In an app, `search_docs`, `look`, `compare`, `relate`, `foretell` and `data_ask` are tools of their own, and `run` and `read` take the rest: `read {"command": "direction list"}`.

## Reading an answer

- `sentence` or `in_words` is the answer in words, `deceives` what may mislead, `lacks` what is missing.
- A refusal says why, and `next_commands` holds the call that goes on. Where nothing fits, go on by your own means and say so.
- Prices within a day, news and economic figures are not held here.

`search docs "task graphs"` finds eight maps of how a kind of question is settled, each opened by its name; take ideas from one, join two or go your own way. Your own Python file can call these commands as functions and get tables back: `from alphalattice import script`, run by `alphalattice script run FILE`.

## What only a person decides

Looking, comparing, asking, checking and searching need no yes. What follows does. Ask once, in one line, and send a clear yes in their own words with that command: `--person-said "<their words>" --asked "<your question>"`. One yes is for one act, once; without an answer, leave it undone and say so. Theirs are:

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
