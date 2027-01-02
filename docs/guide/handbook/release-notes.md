# AlphaLattice release notes

Latest released version: [0.3.4.1](#0341). Earlier measurements describe their own versions.

## 0.3.4.1

**A workspace you made before 0.3.4 opens in your app again, and its upgrade runs to the end.**

After the update to 0.3.4, an app that started AlphaLattice for such a workspace was told "did not become ready within 300 seconds", and a second try ended the same way. The workspace was waiting for your yes to its data upgrade, and the start took that wait for a failure. No data was lost or changed. A workspace made by 0.3.4, and a new installation, were never affected.

- The workspace opens now. The answer says what the upgrade moves, which backup is made first and how long it takes, and that it starts only after you agree. You can also say later: the next session finds it waiting.
- After your yes, the same session goes on with your question.
- The upgrade no longer stops right after your yes where the backups stand in their usual folder, inside AlphaLattice's own data folder. 0.3.4 refused that folder.
- Your yes is taken with the short number the question shows.
- The room the upgrade asks for no longer counts the backups you already have.
- Nothing else changed since 0.3.4.

If 0.3.4 already failed on your workspace, update and open it again. There is nothing to repair first.

How it was missed: our upgrade tests started AlphaLattice from a terminal and in folders of their own. The apps start it another way, and almost everybody keeps the usual folders. This release was tried the apps' way and in the usual folders, on real workspaces of 0.3.1 and 0.3.3.1, on macOS and on Windows. No position changed, and neither did any of the 6,582 stored values compared on macOS and the 1,476 compared on Windows.

## 0.3.4

**Hand AlphaLattice a strategy you saw somewhere, and learn what is left of it once it is tested.**

Give your agent a rule from a post, a table of positions by day, or a curve of returns. It writes the rule out as a file and tests it after trading costs. A curve alone can still be set against an index fund and cash, and the answer says what a curve cannot show.

**Ask in a new folder, and read the answer first**
- A question typed in a new folder is answered at once and leaves nothing in the folder. A workspace is made when there is something to keep.
- A tested strategy, a model and a study open with one sentence: ahead of holding the list by more than luck gives, ahead by no more than luck gives, or not ahead. What weighs on it stands beside it.
- An account statement can stand where a symbol does: `analyze compare statement.csv SPY`. Money paid in and out is kept apart from what the investments made. A file that shows deposits it cannot tell apart gets its figures and no verdict.
- A look at a stock sets its last day's move against its usual daily move. A range for the coming week says how often such ranges have held for that stock, where earlier versions said 80% for every one.
- When rows of a table or companies are left out, the answer names them, and says so first when they could turn the result round.
- Portfolio risk names the holdings behind each figure, and says when they are too few to speak for the whole portfolio.
- Asking what was tried before brings the record closest to your question, and says so when nothing like it was tried.

**Test a strategy you found**
- Someone else's script is read and never run. Your agent writes its rule anew, and that file is tested. A rule for one fund, or one that chooses between two, can be tested too.
- A table of positions needs a date, a symbol and a weight. A curve of daily returns is compared with SPY and with cash over the days both cover, and the answer says whether its lead is more than chance would give. What was held, and what it cost, no curve can tell.
- Where a published return can be compared, the report breaks the difference down over the days both cover.
- A strategy that falls short is told what held it back and which changes the evidence supports trying.
- Every version tested here counts in the result, and so do the tries you say were made elsewhere.
- Returns you worked out yourself take one line: `strategy check "<file>.csv"`. With a column for each version, the number of columns is taken into account.

**Run a second strategy, and hold a Hong Kong list**
- A second strategy can run beside the first once you agree. Each has its own research account, its own daily results and its own stop.
- A strategy file can name a supported Hong Kong list. The account is kept in Hong Kong dollars, and trades are simulated with each company's board lot and the charges and settlement days of the date.
- When you stop a strategy, you can keep your reason with it.

**Ask in your own words**
- `alphalattice serve` names the workspace it opened and prints a question to paste into a second terminal. On Windows the line reads in PowerShell, cmd and Git Bash; where only one of them can read it, it says which.
- `search_docs` finds the command or the guide for a task you describe, and says which kinds of data the built-in sources do not hold, such as economic figures, prices within a day and news.
- With your permission to read SEC filings, your agent can look for figures a company counts in its own way, such as bookings, members or stores, and link to the passage that gives them.
- A factor can be tested on a list of stocks in one call. Where a later stock split could change the signal, you get the figures and no verdict.
- Prices can also be asked for in Shanghai, Shenzhen, Hong Kong, Tokyo and London, and for currencies, futures and coins, each in its own currency and on its own trading days. A day the source reports wrongly is left out, and the answer names it.
- Prices can be asked for companies that have since left a list, and for days before your first use.
- You can ask which companies made up the Nasdaq-100 at the end of any quarter from June 2019 to September 2026, or of many at once, and get them in one file. The list is read from the holdings filed by a fund that follows the index, with each company's shares, value and price and the day the filing became public. On a day between two reports you get the companies that stand in both.
- A Python script your agent writes can call AlphaLattice and get whole tables back.
- Setup now connects AlphaLattice's tools in Cursor and VS Code too, and the app asks you once to allow them. DeepSeek Harness has them when you start it with the command that setup prints; without it your agent works there through commands.
- Eight short graphs show how a kind of question can be taken apart. Whether to open one is the agent's own choice.

**The agent decides**
- A finished answer prescribes no next step. It may offer what can follow, and it names a step only where work already begun waits for one.
- The guide in your project is 5.1 KB, down from 30 KB. It begins with the situations an agent may be in, and says for each what there is and what comes back: what was tried or decided before, a figure that is missing, a backtest to judge.
- A result says whether a recorded question or export could have reached the days kept aside for its test, and says so too where the record cannot tell.

**Your computer and your record**
- In Claude Code, while AlphaLattice serves a workspace, a command that would end programs by name or pattern is put to you first. The command itself is not kept.
- The [privacy page](privacy.md) opens with one table: what leaves your computer, to whom, when, and how to stop it.
- When a company's prices cannot be fetched for the moment, the answer says so, and a later question can try again. Before, the company could be set aside until the next day.
- A company whose filings could not be read is named as not reviewed.
- A strategy whose process ends without an answer is started again once. If it ends again, its test stays open and goes on from the answers it has.
- **Experience** shows what your research taught and the directions you gave. Two more pages count the work done and how each tool was used.

**Corrected**
- A model strategy could stop at its next update when several days were worked out at once and its list had changed in between (0.2.11 to 0.3.3.1). It goes on with the first update in 0.3.4.
- After some weeks without an update, you could be asked about the prices of many companies at once when only their dividends stood between the old prices and the new. Those questions no longer come.
- A daily update that was cut off by a closed program goes on after the restart, and the answer shows how.
- When AlphaLattice was closed within about half a minute of every update, no backup was ever finished (0.3.3.1). The next update now takes first a backup that one update went past.

- A company's reported figures could stand twice after a second reading, and a stock split could be taken twice in its earnings per share.
- Figures per share from before a stock split are given in today's shares.
- A company that moved its filings and figures to a second number at the SEC is read under both.
- While a failed backup is made again at the start of an update, a question about that update is answered in the meantime.
- A dividend paid within 17 days of another could be missing from a fund's return; monthly bond funds were affected most.
- A strategy's warning gave its estimated start as if it were the day it was raised. Both days are shown now.
- `analyze compare` refused a single name.
- AlphaLattice could not start inside an app's sandbox that forbids it to lower its own priority.
- It did not start either where a sandbox closes the system's temporary folder. A start that fails now says what was refused and how to allow it.
- A public source that is slow to connect is tried again before the answer says it cannot be reached.
- The five-minute trial stopped before its ranking once a company on its list had left the market, in 0.3.3.1 too. A company without complete prices is now left out, and the answer names it.

**Upgrading from 0.3.3.1**

When a workspace has to move, AlphaLattice shows what it would move and asks. Once you agree it takes a backup, checks it, and only then moves; a move that is cut short goes on where it stopped. In our walks from 0.3.3.1's published package one upgrade took from 43 seconds to 6 minutes, by the size of the workspace. Once it has moved, 0.3.3.1 no longer opens that data. The backup from before the upgrade stays on your computer. See [Upgrading](upgrading.md).

**Known limits**
- Strategy files are tested on daily data. For rules within a day, short positions or borrowed money, give the daily returns that your own code worked out.
- The correction for many factor or signal tests assumes that they were chosen before any was tested. If each new factor is made from the best one so far, luck can pass far more often than the stated 5%; test the final factor on dates that played no part in designing or choosing it.
- A company whose price history holds a day with inconsistent prices is left out of a new Hong Kong list. The answer names it and says why.
- In Codex, AlphaLattice cannot put a command that ends programs to you first. Codex's own approvals still apply.
- The symbol of a company that was taken over may belong to another company today, and its prices are then that company's. The answer does not say so yet; check the name and the first day it gives.
- A data source of your own can be asked about, exported and read by a strategy. Studies of factors and models do not read it yet.
- When a company filed two reports for one period whose figures disagree, its reported figures can be missing. Of the companies in the S&P 500 this holds for Super Micro Computer and Lennar.
- A company can move a figure to another label from one report to the next. Of 942 US companies checked, 76 have a period whose revenue then changes in our data although nothing was restated, 45 of them by more than a tenth. A question about such a figure gets both numbers and the reports they come from. A test over past years still reads the number as it was first stored.
- For a few companies a revenue of zero, or one far too small, is read from a part of the report; Flowserve's newest quarter is one. An answer that holds a zero says that it is not confirmed. Compare such a number with the report before you rely on it.
- The price at which International Paper really traded before December 7, 2026 (`close_as_traded`) is not given: the source reports a split there that its prices do not carry. We have not yet checked every company for the same.
- An account statement is worked out as if each payment came before the day's move and as if it came after it. What the account did in between is not in the file.
- The factor `residual_mom_252_21` does not measure what its name says. Its sum cancels in its own arithmetic, and what is left is a single month about thirteen months earlier, with its sign turned. Its description now says so, and a right one follows under a new name. Version 7 of the example study ranked by it and keeps the old name in its record. Every earlier release has the same fault. `mom_252_21` and `mom_126_21` hold logarithms: 0.262 is a rise of 30%, and each factor now says what its number is.
- A backup that is being written while you forget a data source, both within the same half minute, may lack files and cannot be restored then. The next backup is whole. Earlier releases have the same fault.

**Corrected and retired names**

### Corrected

- `answer:DATA_CHANGE_CONFIRM.next_action`, `answer:DATA_ISSUE_CONFIRM.next_action`, `answer:DATA_UPDATE_PLAN.next_action`, `answer:EXPERIMENT_PLAN.next_action`, `answer:EXPERIMENT_PREVIEW_READBACK.next_action`, `answer:HOST_STOP.next_action`, `answer:NETWORK_ACCESS.next_action`, `answer:NETWORK_ACCESS_SET.next_action`, `answer:PORTFOLIO_UPDATE_PLAN.next_action`, `answer:FINALIZATION.next_lawful_action`. An answer that succeeded names a step only where something begun waits for one, so this field is null in the others.

**Commands removed in 0.3.4**

### Removed

- Removed `command:committee verdict`. Submit committee verdicts with committee submit.
- Removed `command:model judge`. Pass a model file to `strategy judge`.
- Removed `command:evidence refresh`. Prepare fresh Analyst material with bundle prepare.
- Removed `command:review request`. Prepare a CRO's review material with bundle prepare.
- Removed `command:storage pin`. Use storage show to see what is retained. The binding keeps the research input.
- Removed `command:storage rebuild`. Use storage show to read storage state. The retrieval store keeps no evidence index.
- Removed `command:goal schema`. Read goal schemas and save a starter declaration with schema show goal.
- Removed `command:operation list` and its help entry `command:operation`. Run schema show without a name for the complete operation map.
- Removed `command:request`. Use the command named by the document or the registered MCP run tool.
Historical compatibility entry for 0.1.6. `refusal:native_bridge.child_not_a_specialist` was removed in 0.1.6. Usage is read independently of specialist-role verification; the separate verification fact remains.



## 0.3.3.1

**AlphaLattice 0.3.3.1 answers your first question. Install it, open an empty folder, ask how a share has done, and the answer comes with its figures.**

**One rule has changed, so read this first: asking is the yes.**
- Up to 0.3.3, AlphaLattice asked once before it read anything from the network. Now a question that names its companies, funds or indexes is itself the yes to read their public data, for that question alone: daily prices from Yahoo Finance and, where it asks what a company has reported or filed, that company's reported figures and its list of filings from the SEC.
- What goes out is the names, symbols and dates of the question. The permission is not saved, and no daily update or background work runs on it. The answer says what was read.
- A network you turned off stays off, and so does one where you had answered no. A first use, a whole list, the daily update, a source that needs a key and anything of yours that would be sent out are asked as before.
- To stop all of it, tell your agent to turn AlphaLattice's network off. It stays off until you turn it on again.
- [Privacy](privacy.md) says what leaves your computer, to whom, when nothing does, and how to turn it all off.

0.3.3 promised this and did not keep it on Claude Code: the agent searched the web instead, or was refused and sent you to a terminal. A slow first start could also leave a whole session without our tools.

**Your first question.**
- Your agent now learns at the start of a session what AlphaLattice is for, and shows five tools from the start: a share's course, a comparison, how names move together, a range ahead, and `search_docs`.
- A question about a share, a fund or an index opens its own folder and answers. Nothing is set up first, and nothing is asked first.
- Where something is still asked, your yes is passed on in one step. Before, an agent could be refused many times while it relayed it.
- The first start may take its time. Before, one slower than about three seconds broke every tool of that session.

**One line installs it, one command starts it.**
- On Windows: `irm https://alphalattice.dev/install.ps1 | iex`. On a Mac or Linux: `curl -LsSf https://alphalattice.dev/install.sh | sh`. It brings everything it needs, asks nothing, and replaces an older version only when nothing of it runs.
- Then `alphalattice serve` in a new, empty folder makes the workspace there and opens the Workbench. Before, this took a command of some twenty lines.
- The [install page](install.md) and the [upgrade page](upgrading.md) now hold the steps of a user alone.

**Ask the product about itself.**
- The tool `lookup` is now called `search_docs` (`alphalattice search docs "..."`), and it reads the documents too, in English and Chinese. Your agent finds the page that answers "what can this do" or "where is my data kept", quotes it and gives its address.
- Every guide your agent reads begins with where to ask.
- The documents answer what a newcomer asks first: whom it is for, which computers it runs on, whether a business may use it, what it does about other markets, and [whether it beats an index fund](https://alphalattice.dev/docs/guide/index-fund/). It needs an Apple silicon Mac; an Intel Mac cannot install it.

**Mended.**
- The backup before each day's update no longer grows with the days. On a small workspace it read 12.5 GB on day 14 in 0.3.3 and reads 1.0 GB now; 0.3.2 has the same fault. No data was at risk.
- A day's update no longer waits for the backup of the one before it, so a question about its progress is answered within seconds.
- A first use that was interrupted during its first update goes on. Before, its next step was refused and named itself again.
- A review of filings goes on after AlphaLattice restarts. Before, its own folder could be taken for a changed one, and the review stopped there.
- A plan asked for while that day's update is running is answered with that update. Before, it could say the update had changed.
- Two agents that save the same report's name at the same moment on Windows both get their file.
- A research log names each step by what it did, and every row says something when it is opened.

**Known limits.**
- In VS Code, Cursor and DeepSeek Harness your agent works through AlphaLattice's commands: setup does not connect its tools there yet. 0.3.4 does.
- A company that moved its figures to a second number at the SEC is still read under one of them. 0.3.4 mends it.
- After a backup that failed, the next day's update takes it again first. Until it ends, a question about that update's progress can take half a minute or ask you to try again. Nothing is lost. 0.3.4 mends it.

## 0.3.3

**AlphaLattice 0.3.3 tries thirty versions of an idea in one request, on the list you name, and holds every strategy's trades to limits you set once.**

You name what should vary; the versions run one after another, also while your coding app is closed, and one table answers. Each version is judged as one of all that were tried, so the more there are, the more it takes to pass.

**Many versions, one answer.**
- "Does it hold with 10 names as with 40, weekly as monthly?" One request writes and judges up to thirty versions. It goes on after a stop, in any app, and the table shows each finished one's lead with its error, its deepest fall, its trading cost and its cash, and the reason beside any that was refused or could not be judged.
- A research can say before its first look how many versions it will try, what lead would matter and what would end it. The end is then read beside the plan, and going past the number needs a reason.
- Before a file is judged, your agent sees the tries that came before it on the same list, the failures first.

**A list of its own.**
- A strategy names its list in one line, out of the data your workspace holds: an index, an industry, 30 to 400 companies you write, or the most traded. It is judged against that list and goes to work on it, beside the strategies you already run. The scorecard says on which days the members were not yet known and what stood in for them.
- A question about prices now sees the companies that have left a list, as the judge does.

**From a table to a strategy.**
- A column your agent worked out becomes a strategy by one command, with no code: how many names, when it trades, how long a name stays, the largest share. It is judged on the rows the table had. To work each day, the table must be one its own steps can make again: a table from a file or a script can be judged and not put to work.
- A table can say when a language model's knowledge ended. The steps sort and test and the judge of a strategy then read later days alone; regress does not split them.
- Three questions more: does the gap between two prices close, what is left of a signal once other things are held fixed, and how far the data of a question holds.

**Your limits.**
- Say once how large one company or one sector may be, how much may change hands in a day and how deep a book may fall. Every strategy's trades are held to it, and a day that met a limit says which one and what it changed. What stands past a limit already, as after a price rose, is not added to and is not sold for it. Past the deepest fall a strategy only sells until you let it buy again.
- An agent may make a limit narrower by itself. Setting one, widening it or taking it away needs your yes.

**Your word on finished work.**
- The new page **Evaluation** holds the research, factor tests and backtests that wait for you. Adopt one, ask for it again or drop it, with a sentence if you like. Your agent is told in your words, and a later research near a work you dropped begins with it.

**What you see.**
- **Strategies** answers first: the figures and the whole return curve beside the index on one screen, over the last three months, the last year or all of it.
- **Strategies**, **Models**, **Plugins** and **Risk analysis** took in what four older pages showed; those pages are gone, and a saved address opens the one that took its place.
- Every page reads whole in the narrow pane beside a conversation, from 360 pixels up.

**Your backup.**
- A backup holds the tables your strategies were made from. Restored on another computer, its verdict can be worked out again with no network, and it goes on to later days once their prices are there. A table that was gone, damaged or past the bound of 512 MB is named.
- A company you set aside over its price can be taken in again, from **Data** or with `issue reopen`.

**Checked by another engine.** Zipline worked two strategies again from the same prices and target weights, over 1,334 trading days. On no day were the two apart by more than 0.0083 of a basis point. The [method and its scripts](methods.md#zipline) are public.

**One page of every function.** [What AlphaLattice can do](https://alphalattice.dev/docs/guide/what-it-does/) lists each function, how to ask for it, how far it goes and what it cannot do yet, in English and Chinese. The Chinese guides are whole now, and every statement of the guides was read against the code.

**After an upgrade.** A first use that 0.3.1 or an earlier version stopped for good now names the two steps that begin its review again, on the data already there.

**How long it takes and what it costs.** One Windows desktop, one run a row, each from an empty folder, by the first sentence a newcomer would type, beside other work on the same computer. The clock runs from that sentence to the committee's report on the first day, and to the reviewed positions on the next.

| | 0.3.3 | 0.3.2 |
| --- | --- | --- |
| First use to the reviewed report, Claude Code with Haiku | 9.6 min, $0.48 | 9.0 min, $0.49 |
| The next day, Claude Code with Haiku | 2.7 min, $0.26 | 3.5 min, $0.30 |
| First use to the reviewed report, Codex with GPT-6 Luna | 17.0 min, $0.15 | 14.5 min, $0.11 |
| The next day, Codex with GPT-6 Luna | 5.9 min, $0.07 | 5.2 min, $0.06 |
| Disk after both days, Claude Code | 0.44 GB | 0.44 GB |

**Known limits.**
- What a source of your own brings is kept with your workspace and can be asked about. Research, models and strategies do not read it yet.
- No factor or model study starts on the Nasdaq-100 yet. There, your agent tries the idea as a strategy file. Studies run on the S&P 500 list.
- The versions of a set run one after another. A large set on a long list takes hours, and the table says when it should end.
- A filing larger than 20 MB is not read. The report names the company.
- `analyze gap` needs three years of prices the two share. A company of your list is read from the two years and more the workspace prepared, so two of those are refused; a stock or fund outside the list comes with ten.

Before you upgrade, make a backup and follow the [upgrade guide](upgrading.md). 0.3.3 opens a 0.3.2, 0.3.1, 0.3.0, 0.2.16, 0.2.15.2, 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13 data root in place. A workspace whose older market tables are not whole is asked to restore them first.

For those who build on it: `strategy judge --vary`, `strategy new --from-table`, `strategy limits` and `strategy set-limit`, `analyze gap`, `regress` and `check` in `analyze table`, `issue reopen`, `tables` and `rows_within` in a strategy file, `search` in a goal's file.

### Corrected

- `answer:EXPERIENCE_RECORD.cost_usd`, `answer:EXPERIENCE_RECORD.input_tokens`, `answer:EXPERIENCE_RECORD.output_tokens`. Usage the run did not report is now null. Reported zero values stay zero.

## 0.3.2

**AlphaLattice 0.3.2 answers a question about any US share, fund or index in an empty folder, and your agent can put questions of its own to the data.**

No list has to be chosen first and nothing has to be prepared. You ask; after your yes to the network, the prices of what you asked about come in, once.

**Ask first, set up later.**
- In a new folder, "How has Rocket Lab done this year?" opens a workspace, asks you once whether it may use the network, brings that company's prices and the S&P 500 fund's beside them, and answers. What only a list can give, an industry, a ranking, a strategy at work, says so and names the first use, which you can begin in the same folder at any time.
- A company or fund in none of your lists is fetched by its symbol as your agent asks about it. The answer says that no list holds it, since when it has prices, and what is not known of it.
- Ask what a company earned, and the figures come as they were public on the day you ask about: twenty of them, from revenue to shares, a restated value beside the one it replaced.

**Questions of your agent's own.**
- One command takes a table and gives one back: for one share, a few or the whole list. "Do last month's largest losers come back?" The answer says what came after, how sure that is after every look taken so far, and what in the data would mislead. A signal that only a later day could have known is refused.
- A table can be kept under a name and read again the next day. It goes after seven days unless you want it to stay.
- Your agent can write a Python script that uses AlphaLattice's commands together with any library installed here. The research's page shows each run and what it printed, and the versions a script compared are counted among the tries.
- An answer says which companies are missing, whether it holds in calm and in wild markets, which industry stands behind a top group, and how many directions carry a portfolio's risk. Where a wrong conclusion is likely, it says so.
- Your agent works all of AlphaLattice from fifteen tools, the same in every app, where it had twenty-nine and typed the rest. Each says what it gives back, and every next step in an answer is a call ready to make.

**Your own data.**
- A provider's prices or figures become a source of your own with one declaration and one function. AlphaLattice keeps its addresses, its pace, its limits and your key, and each run needs your yes. Where OpenBB, akshare or ccxt reads the provider already, you write no code that asks.
- `alphalattice source forget my-prices` deletes every row that source brought, from the workspace and from each backup.

**Go on where you stopped, in any app.**
- Say "go on with yesterday's research" in another app or a new conversation. Your agent finds it, says what is done, what failed, what is left and what may have changed in the data since, and goes on. Nothing you allowed grows by it.
- Every version of the instructions your agents work under is kept on your computer, and each work names the versions it ran under. The new page **Team** shows them, and what one version changed in another.
- "Why was this one chosen?" Your agent knows which one you mean: it reads what is open in the Workbench, and can open a record there for you.
- OpenCode was walked from the first question to the reviewed report with a script in the model's place.
- In Codex, your agent takes AlphaLattice's own steps without an approval at each, as it runs the same commands in its terminal, so a review goes on while nobody is at the screen. What needs your own yes, such as the network or a strategy put to work, AlphaLattice still asks you.

**What you see.**
- **Overview** opens on one answer: what your strategy came to beside its benchmark, over its whole line.
- **Research log** shows each question beside what it taught, in two lines, each answer led by its verdict.
- **Plugins** shows everything AlphaLattice is made of, your most used tools first, and what each may read, write or reach.
- Every page shows its own figures at once in a workspace with a long history. The first figure of the strategies' page came after half a second where it had taken five and a half, measured on one computer.
- Each number's method can be looked up: what it is, when it applies, its formula, the library behind it, and what it has been checked against. The guides, a page for every method and command, and worked examples stand at https://alphalattice.dev/docs/ in English and Chinese.

**A verdict you can check again.**
- `alphalattice strategy reproduce` works a kept verdict out again, from a backup alone and with no network, and says that it is the same, or names each fact that differs.
- A judged strategy says how much cash it held on average, and the mean loss of its worst days stands beside value at risk.

**Your disk, and your backup.**
- What was worked out only to fit a model or for one day goes a week after its use; its recipe and hashes stay. On a list of 510 companies a trained model's second copy of what it was fitted on is gone, 0.7 GB, and a frozen research input takes 637 MB where it took 879.
- A backup now holds the whole research record: questions, tries, lessons, comments and the days a strategy has run, each with its own id and day.
- A backup restored into a new folder opens anywhere with every task it held: beside the original, after the original is gone, and on another computer. A folder that 0.3.1 or an earlier version restored without some of them is refused by name where it cannot stand alone, with the command that restores its backup again.
- A stored array that was let go is told apart from one that is missing or damaged, and a backup no longer stops at it.

**In the app you already use.**
- A finished research can open in MLflow, or in any tool that takes OpenTelemetry traces: name its address, and each research you end arrives there as one trace. Nothing is sent unless you name one, and what it took and gave only where you say so.
- Chinese answers are printed as they are where a pipe can take them, so an agent that works in Chinese reads far less for the same answer.
- A first use that is cut names the command that goes on. A busy workspace says who is writing and offers the same request again.
- An index list that other work held back is published the same evening. Before, the daily update asked once, and the list then stood a trading day late.
- A daily update goes on after one of its worker processes ends early, as when the computer runs out of memory: the day is planned again, and the positions already published stay. Before, such a stop could hold a running strategy from that day on. One that is held today goes on with its next daily update after you upgrade.
- A review goes on where a reader wrote its answer to a file and then submitted other words. Before, a first use could stop there for good.
- A script on Windows reads its table while a virus scanner still holds the new file. Before, it could end with an error.
- AlphaLattice stops when it is asked to, also while a daily update makes its backup or a request still reads from the SEC.

**How long it takes and what it costs.** One Windows desktop, one run a row, each from an empty folder, by the first sentence a newcomer would type, beside other work on the same computer. The clock runs from that sentence to the committee's report on the first day, and to the reviewed positions on the next.

| | 0.3.2 | 0.3.1 |
| --- | --- | --- |
| First use to the reviewed report, Claude Code with Haiku | 9.0 min, $0.49 | 10.6 min, $0.44 |
| The next day, Claude Code with Haiku | 3.5 min, $0.30 | 4.3 min, $0.27 |
| First use to the reviewed report, Codex with GPT-6 Luna | 14.5 min, $0.11 | 22.4 min, $0.12 |
| The next day, Codex with GPT-6 Luna | 5.2 min, $0.06 | 11.0 min, $0.05 |
| Disk after both days, Claude Code | 0.44 GB | 0.43 GB |

**Known limits.**
- What a source of your own brings is kept with your workspace and can be asked about. Research, models and strategies do not read it yet.
- No factor or model study starts on the Nasdaq-100 yet. There, your agent tries the idea as a strategy file. Studies run on the S&P 500 list.
- A filing larger than 20 MB is not read. The report names the company.

Before you upgrade, make a backup and follow the [upgrade guide](upgrading.md). 0.3.2 opens a 0.3.1, 0.3.0, 0.2.16, 0.2.15.2, 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13 data root in place. A workspace whose older market tables are not whole is asked to restore them first.

For those who build on it: `strategy reproduce`, `analyze table` with `--save-as`, `script run`, `source forget`, `plugin new --kind data`, the SQL views `source_price` and `source_value`, the tools `read` and `run`, `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`, `agent_apps/opencode.json`; the documents' site is built by `docs/generate_reference.py` and `docs/verify_reference.py`.

## 0.3.1

**AlphaLattice 0.3.1 puts a strategy of your own to work, and gives your agent a tool for each small question.**

The known problems of 0.3.0 are repaired: a strategy is no longer called better on a list that hides the companies that left, a backup now holds your prices, and a workspace restored on another computer opens there.

**Your own strategy at work.**
- Your agent writes a strategy as one Python file and judges it over the past. One yes from you puts it to work. With the daily update switched on, it decides on the days it names, beside the strategies you already run.
- **Strategies** opens on the ones at work: how many days each has run, the last month's lead beside the range its own past leads you to expect, and its fall beside its deepest. When one falls short of its past, it says since which day.
- A strategy file can learn: it fits its own model each quarter, or every 21 to 252 trading days, with only what was known then. A model can also be a file of its own, judged by how its scores ranked what came after.
- "Better" now needs the companies as they stood on each day. On today's large list read back over the past, one simple rule seemed to lead by 14 points a year; counted only on the companies already in the index, it led by 3. Such a result now reads "Undetermined" and says why. The Nasdaq-100's members are known for each day, so a strategy file that does not learn is judged there; a file that learns, a model and a study still read today's members on every list.
- A strategy joined from the best of your earlier ones is no longer called better for the luck they were picked by. Its scorecard says how much of its lead is its own, and which earlier files had shown the rest.

**A tool for each small question.**
- "How has Nvidia done since June?" "Did JPMorgan really do better than Bank of America?" "What moves with Exxon?" "How far may Apple move next week?" Your agent has a tool for each. The answer says which days it rests on and what they cannot tell, and it gives no verdict where the days are too few.
- Prices, companies, lists and filings on your computer can be asked with one line of SQL, which only reads. The day each filing and each correction became known stands in its own column. An answer of up to five million rows is written to one CSV file.
- Your agent finds the right command by a sentence, in English or Chinese.
- 58 notes come with it, in English and Chinese: on factors, data, filings, models and the common traps of a backtest. Each names its source and what speaks against it.

**What was learned is kept and handed on.**
- A research ends with up to three lessons and the tries they rest on, or says why it learned nothing new. The next one is shown up to three nearby earlier works, those that failed first.
- Your agent can weigh an earlier lesson against what a later work found: one that was borne out is relied on, one shown wrong is left out.
- Tell your agent once how you like research to go, such as "stay away from the very volatile ones". Your words are kept, and every later research begins with them, whichever agent does it. They stay on your computer.
- A research shows the question you asked, in your own words, where the app passed them on.

**Easier to begin.**
- A new first use starts on the Nasdaq-100 with one short strategy file you can open, ask about and change. It trains no model, so it is ready sooner and leaves 0.43 GB on your disk, where the large list of 0.3.0 left 12. A first use already begun keeps its list.
- While you read your first portfolio, the earlier years come in by themselves and the file is judged on the companies the index held on each day.
- Ask for the S&P 500 and you get the large list with its two trained models, as before.
- `alphalattice demo` opens an example workspace in your browser, with real companies, two reviewed days and one finished research. It needs no network, reads none of your folders and ends by itself.

**Your day, and your risk.**
- **Risk analysis** is a page of its own: which companies and Sectors carry your holdings' risk, which move together, what each past fall would have cost today's holdings, and on which days the risk model was wrong.
- A review stands for its day's positions until the next day's take their place. A Friday review is no longer called out of date over the weekend. A day on which nothing new was filed is reviewed too.
- On a day of 114 holdings, the review's list opens in 2 seconds instead of 29, and the day's report in 6 instead of 11, measured on one computer just after a start.
- With index changes included in your approval of the daily update, a change is taken on its day and named in the day's report. Before, the scheduled day stopped and waited. A case outside the rule still asks you.
- When one of your strategies is started or stopped, a day another one was waiting for is planned again and no longer lost.
- What you decide about a price in question holds for that price on the days after.
- When a first use or a daily update stops, its answer names what happened and gives a next step that works. A daily update that stopped is closed by the one that did its day.
- A new workspace that was asked for an update before its first data could refuse to open again, in 0.3.0 and before. It opens now, also one that was already locked out.
- A page you left open keeps its service running while you read. When the service has ended, the page keeps what it showed and says in one line how to open it again.

**Your data, and your own files.**
- A new backup holds your prices, each with the day it became known and what it was before a correction. Restored to an empty folder on another computer, your workspace has them back; prepare it once before you go on. In one full-scale measurement the prices added 97 MB.
- A backup also holds the strategies and models you wrote, with the results they were judged with, and a restore puts them back where they stood.
- A backup made by 0.3.0 does not hold the review package or an installed strategy's files, so a workspace that has either does not open when it is restored on another computer. A backup of 0.3.1 holds them. Restore an older one with 0.3.1: it names what to copy from the old workspace. On a new computer the retrieval models are downloaded once, some 130 MB.
- A filing counts from the first close at which it was public (`known_day`). A report accepted after the close belongs to the next session, and a study that starts from the evening before would count a jump nobody could have had.
- A study, and a trained model, is now called better than luck about as rarely as it says. Before, about one meaningless score in ten passed where one in twenty was meant. Studies recorded before keep their numbers and their words.

**In the app you already use.**
- An agent app that can run a command joins by one small file, and a page says how to write it.
- In Orca, Claude Code with Haiku went from the first sentence to the reviewed report in 9.8 minutes, for some $0.63 at list prices (one run on Windows, December 26); a page says how to begin there. DeepSeek Harness was walked from end to end with a script in the model's place. VS Code and Cursor are set up with one command; we have not yet run a whole first use there with a real model.

**How long it takes and what it costs.** One Windows desktop, one run a row, each from an empty folder, by the first sentence a newcomer would type. Codex's first use on 0.3.1 was run to its end twice, in 27.6 minutes and then in 22.4; the row is the later one. The clock runs from that sentence to the committee's report on the first day, and to the reviewed positions on the next. Both runs of 0.3.1 stood beside other heavy work on the same machine; 0.3.0's first uses ran with most of it paused. Costs are at each provider's published prices.

| | 0.3.1 | 0.3.0 |
| --- | --- | --- |
| First use to the reviewed report, Claude Code with Haiku | 10.6 min, $0.44 | 32.0 min, $1.41 |
| The next day, Claude Code with Haiku | 4.3 min, $0.27 | 12.1 min, $0.46 |
| First use to the reviewed report, Codex with GPT-6 Luna | 22.4 min, $0.12 | 39.0 min, $0.31 |
| The next day, Codex with GPT-6 Luna | 11.0 min, $0.05 | 16.9 min, $0.08 |
| Disk after both days, Claude Code | 0.43 GB | 12 GB |

A first use now starts on the Nasdaq-100 with one short strategy file: a list a fifth as long as 0.3.0's, and no model to train. That is where most of the difference comes from. Eight versions of one idea took 11.4 minutes and $0.32 with Haiku on 0.3.0, and were not measured again.

**Known limits.**
- No factor or model study starts on the Nasdaq-100 yet. There, your agent tries the idea as a strategy file. Studies run on the S&P 500 list.
- A workspace backup does not hold the research record yet: questions, tries, lessons and the days a strategy has run. They stand in the data root, and in the backup an upgrade makes of it.
- A filing larger than 20 MB is not read. The report names the company.

Before you upgrade, make a backup and follow the [upgrade guide](upgrading.md). 0.3.1 opens a 0.3.0, 0.2.16, 0.2.15.2, 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13 data root in place. A workspace whose older market tables are not whole is asked to restore them first.

For those who build on it: `strategy new --like`, `model new|check|judge`, `strategy watch`, `analyze look|compare|relate|foretell`, `data ask`, `data take`, `lookup`, `experience weigh`, `portfolio risk`, `agent_apps/<app>.json` with `check-app` and `app_walk`; `where-a-change-goes.md`. A refused call keeps the reason's public code in the local log, never a typed word.

### Corrected

- `answer:COMMITTEE_OPEN.pm_route` is a list and not an object: no release ever sent an object there: the Host has sent the PM's route as a list of its steps since the field was added. We read this in the project's history; no automatic check proves it.

## 0.3.0

> **Known problems in 0.3.0.** `strategy judge` measures past years on today's companies, so please do not rely on the "better" it gives yet. A workspace backup does not include price history: restoring on another computer means downloading prices again. Both are fixed in 0.3.1.
>
**AlphaLattice 0.3.0 gives your agent's research a finished interface. You ask the question. Your agent runs the research.**

You talk to Claude Code or Codex as before. What your agent finishes now stands beside the conversation, as a report: done, with its figures, its picture and its conclusion.

**A new Workbench. Each page is one finished report.**
- **Overview** opens on your strategy beside the S&P 500, what your agent finished each day, the day's rebalance and the companies its review watches.
- **Research log** lists every piece of work your agent has done: a research, a backtest, a factor test or a day's update, each with its conclusion. Find one by its name or its ID. Each opens as a report with the question, the conclusion, the evidence, the limits, the lesson and the next step.
- **Steps**, inside each work, shows how it was done: every step in order, what went in, what came out, how long it took and what was refused before it passed.
- **Backtests** shows every strategy your agent tried and the threshold each had to pass, which rises with every test. **Factor tests** and **Models** show which signals hold and whether the forecasts came true.
- **Strategies**, **Holdings** and **Rebalance** show how a strategy earned its result, where the money is, and what changed and why.
- Open a company to see how it did beside the S&P 500, why it is held or left, and what each time it was held came to.
- **Risks** shows which companies need care, by kind and by weight, each with the filing behind it. **Data** says how fresh and complete your data is. **Settings** holds what runs by itself.
- Light and dark, wide and narrow, English and Chinese. Press Ctrl K to find any other page, task or study by its name.
- A result of less than a year is never turned into a yearly figure, and a strategy that was never judged says so.

**Easier to begin.**
- A first use asks one question instead of three: whether to keep your workspace up to date each day. Its words name what is downloaded and that your agent reads the filings on your own plan. Say yes, and once that first use is over AlphaLattice updates the workspace by itself each trading day while it runs, until you say stop.
- Say "Show me a five-minute trial." and your agent ranks the Nasdaq-100 and shows you a report, before you decide on a first use.
- Codex installs AlphaLattice as a plugin with two commands, or when you ask it to run them. The tools answer as soon as a session opens; the download runs behind them.
- After your first use, every later question is researched in that same workspace. Before, Codex could stop there and ask you first.
- A Mac no longer needs Homebrew's libomp to train the models.
- On Linux, building a strategy no longer stops because the index's returns were written two ways that differ in the last digit.

**A strategy of your own, judged before you believe it.**
- Your agent writes a strategy as one Python file, and one command judges it: day by day over the past, beside simply holding every name of its list. It says in one word whether the difference can be told from luck. Every file tried raises that bar, and the most recent year stays shut.
- Ask whether a way of picking stocks works, and how many versions to try. Your agent writes one strategy for each version, judges each, and says which of them beat the list and whether luck alone could give that lead.
- A research reads back whole: its question and every strategy judged for it, in order, with its lead, the lead it needed and its deepest fall.
- One yes puts another of your strategies to work, or brings the old one back.
- A strategy file is judged in 0.3.0. It does not run every day yet.
- [How we research and how we test](methods.md) says what is computed at each step, which mistake it guards against and which code does it. Each factor now names the paper it comes from; twelve of the fifty-three named a wrong one before.

**Ask the filings.**
- "Which companies on my list say they depend on one customer?" Your agent turns the question into the words a filing would print, asks the SEC's own full-text search over your list, opens up to 25 of the filings it finds and gives you each company once, with the filing's own sentence, its date and its link. It says which companies it could not speak for.

**Your day keeps going.**
- The automatic daily update keeps running when you add, activate or retire another strategy. It stops only when you turn it off, or when a strategy it runs or the data it reads changes, and it names what changed.
- When the daily update starts by itself just as your agent asks for the same day, both end in one update. Neither is done twice, and neither stops halfway.
- A daily update that is stopped for a moment, by a file another program holds or by prices that have just changed, is tried again the same day. Before, that strategy could miss the day without a word.
- It settles by your data rule what an agent's session would settle, up to 10 cases and 2% of the stocks a day, and the day's report lists each decision.
- A stock whose newest price is in question is set aside for the day by name. It no longer stops the update.
- After an evening start, the next update asks nothing about prices. Before, it could ask you to have hundreds of stocks checked again.
- When a first use is stopped by a fault, such as a cut connection, its answer gives the one command to send again, and that command goes on from the work already done.
- A filing of up to 20 MB is read, so the annual reports of the largest companies no longer stay unread.
- Signal, risk and the final reviewer say in at most eight words why they object to a company.
- A slow question to your records no longer holds up the rest of the work: a small write beside one took 60 seconds and now takes 0.04.

**Measured on one Windows desktop.**

| | 0.3.0, Claude Code with Haiku | 0.3.0, Codex with GPT-6 Luna | 0.2.16, Claude Code with Haiku | 0.2.16, Codex with GPT-6 Luna |
| --- | --- | --- | --- | --- |
| First use, to the committee's report | 32.0 min | 39.0 min | 33.4 min | 41.9 min |
| Agent usage, first use | $1.41 | $0.31 | $1.54 | $0.32 |
| The next-day Daily, to its reviewed positions | 12.1 min | 16.9 min | 10.9 min | 12.4 min |
| Agent usage, next day | $0.46 | $0.08 | $0.44 | $0.06 |
| One question, eight strategies judged, from the question to the conclusion | 11.4 min | 14.9 min | not offered | not offered |
| Agent usage, that research | $0.32 | $0.05 | not offered | not offered |

- 0.3.0 ran a first use for 2026-12-23 and the Daily for 2026-12-24; 0.2.16 ran them for 2026-12-17 and 2026-12-18.
- The first use's one question reached the person about a minute after the start, on either.
- Online, in a new folder and with no outside help, one run each. The two first uses and Claude Code's Daily ran with most other work on the machine paused; the rest ran beside other work. In the research Codex stopped after one version and was asked once to go on; its minutes hold both parts. Usage is priced at the provider's list prices.

**Known limits.**
- When an index you follow changes its companies, the scheduled day stops and asks you to take the new list.
- A review counts as out of date a day after it was made, sometimes sooner. Before its positions start, the Workbench can then ask for a new review although nothing new was filed.
- A portfolio formed while the US market trades can differ from one formed that night, since the last day's volume is still an estimate. A portfolio already published stays as it is.
- A filing larger than 20 MB is not read, and the report names the company.
- The longer notes on a filing, which open under a headline, may still be in English in a Chinese report.

0.3.0 opens a 0.2.16, 0.2.15.2, 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13 data root and research workspace in place; see [Upgrading](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md#upgrade-from-0216).

**For those who build on it**

- `alphalattice strategy new my-idea` writes a strategy file that already works. `check` runs it on made-up days, `judge` over the past, and `days` exports the days it was given as Parquet, each as it was known at its close.
- `alphalattice record list` and `record show <id>` read every finished work back, by its ID or the ID's last eight characters; `--export` writes its report as one page.
- A command that would start a Host in a copied workspace folder is refused before anything is written, names the original folder and prints one command for each way on.
- In a Codex session that may only read, a review's specialists hand their answers to AlphaLattice's server, which checks each one and writes it.
- On Linux, a plugin's memory lease counts what the system moves to swap: a plugin that needs more than its lease is ended there as on Windows, and the refusal says how much it held and which line to raise.
- The names announced earlier as leaving with 0.3.0 at the earliest all still answer.

## 0.2.16

**AlphaLattice 0.2.16 gives you the same portfolio for the same date, and keeps what is yours until you say otherwise. It is the last 0.2 release; 0.3 turns to the interface and the plugin.**

**A report worth opening.**
- The report has a new page, light and dark, for a wide screen, a phone and paper. It opens on the verdict, then what to watch and who disagrees, each with its reason and a link to its filing, and then the holdings.
- Your coding agent hands it to you as a page: one file in your workspace's `output` folder, named by its date, that opens in any browser. A daily update without a committee gets its report too. Before, you mostly got the report's data file.
- The report's verdict, headlines and reasons are in the language you write in. Before, a person who wrote Chinese often got an English report. The longer notes on a filing, which open under a headline, may still be in English.
- Chinese written right beside a code is read as it was written. Before, the committee could refuse a correct citation, and a report could show a bare code or lose the words after it.

**The right closing price, at any hour.**
- A close is now the exchange's own, whenever you ask. Before, if you asked on the morning after a trading day, the newest close could be an after-hours trade: for 22 December 2026, NVIDIA's was 0.7% too high. A workspace that holds such a price puts it right at its next daily update, with no question to you.
- While the US market trades, the last finished day's volume is an estimate, and the report says so. The next update corrects it.

**The same date gives the same book.**
- Two first uses for one date now end with the same holdings and weights, once the price provider has settled that date's prices. Before, the price provider's own adjusted close changed in its last digits from one download to the next, and one to six names of about a hundred could differ. AlphaLattice now works out the adjusted close itself, from the provider's raw prices and dividends.
- Two pairs of real first uses, repeated on their own prices, now match to the last byte in features, models, scores and weights. Before, one pair differed in five names and 5.4% of the weight.
- This is for research you begin on 0.2.16. A workspace you already have opens as before: it keeps its method and asks nothing new.

**What is yours stays.**
- A workspace folder that is away, on a drive you unplugged for instance, keeps its results and every backup until you say to remove them. Before, thirty days away removed them unasked.
- A restore either stands whole or changes nothing.
- A day's backup stores only the months that changed. Stopping the app or starting a task no longer waits for a whole backup.

**Fewer days end early.**
- A stock whose prices stop or come late no longer stops your day. It is held at its last close, marked with that date, and picked up again when its prices return. Before, one held stock without a price stopped every later Daily with no explanation, and two late prices in a first use could stop the next day's.
- After five trading days without a price, such a stock leaves the portfolio at its last close, and its share stays in cash until the next portfolio is formed. What you would really receive may differ, and the report says so.
- A Daily asked for again, at any hour, answers with the latest finished positions. A stopped Daily goes on when you ask for it again.
- The background Host no longer comes to wait on itself, now and then, until it is restarted. Since 0.2.13 this could stop a first use on Windows while it read your stocks' filings, and since 0.2.8 a question about its state asked at the very moment a step ended. Nothing was lost.
- One failure inside the background Host no longer ends it. A task never waits past one limit for an earlier worker to close.
- The commands AlphaLattice prints run as printed in every Windows shell, and each finished step names the next one.
- A blocked update names its cause.
- The plugin you install in Claude Code starts its own local server, also with the network away. When Codex finds no server, it tells you to open a new session.
- On Windows, a command that has finished is no longer reported, now and then, as one that could not be stopped.

**A report that says what it does not know.**
- The first line says so when the review left a serious objection open or could not read part of the filings, and "checked, nothing found" appears only where every filing was read.
- A report for a past date says when its review was made and how many of its findings rest on filings that came later.
- A committee member's view on a topic is no longer shown as advice on a stock the member did not speak of.
- Ten Chinese messages that showed question marks have their words back.

**Less work each day.**
- A batch of prices reads only its own stocks. On a day when one stock's data is refused, the batch is no longer written one by one: 31 seconds against 234 in our offline measurement of 480 stocks.
- Starting AlphaLattice no longer looks into every workspace folder you ever had, which could wait up to 21 seconds for a drive that is not there.
- A sector is asked for only when it is missing or thirty days old.
- AlphaLattice's work runs below your own programs, so the computer stays yours while it works.

**Measured on one Windows desktop.**

| | 0.2.16, Claude Code with Haiku | 0.2.16, Codex with GPT-6 Luna | 0.2.15.2, Claude Code with Haiku | 0.2.15.2, Codex with GPT-6 Luna |
| --- | --- | --- | --- | --- |
| First use, to the committee's report | 33.4 min | 41.9 min | 32.0 min | 34.2 min |
| Agent usage, first use | $1.54 | $0.32 | $1.80 | $0.29 |
| The next-day Daily, to its reviewed positions | 10.9 min | 12.4 min | 14.6 min | 14.2 min |
| Agent usage, next day | $0.44 | $0.06 | $0.55 | $0.06 |

- Both versions ran the same trade dates: the first use for 2026-12-17 and the Daily for 2026-12-18, the day after it. The day after that, 2026-12-21, took 0.2.16 9.8 minutes with Claude Code and 12.7 with Codex.
- 0.2.16's first use is not faster than 0.2.15.2's. Of it, AlphaLattice's own work took 23.0 minutes against 22.0 with Claude Code and 25.3 against 22.3 with Codex, on a machine that was somewhat busier; the rest is the agent's own turns, which vary from run to run.
- 0.2.16's figures come from an earlier build of the version, one host at a time. The final build was then checked with a first use for 2026-12-23 on both hosts at once, beside other work on the same machine. Both reached the committee's report, in 44.9 minutes with Claude Code and 48.8 with Codex.
- Every run was online, in a new folder, with no outside help. These are single runs. Usage is priced at the provider's list prices.

**Known limits.**
- If you turned on scheduled Daily updates, a day can stop and say that a data decision is needed, most often for a stock with one unusual price jump in its past. Updating the data clears the stop. 0.2.15.2 does the same.
- A portfolio formed while the US market trades can differ from one formed that night, since the last day's volume is still an estimate. In our test for 22 December, 5 of about 130 names came in and 4 went out, 3.2% of the weight. A portfolio already published stays as it is.
- A filing larger than 10 MB is not read, and the report names the company.
- With Claude Code, first use's three questions reach you about nine minutes after you begin, because the agent waits for its first step before it speaks. Your data is being prepared in the meantime. Codex asks within about two minutes. 0.2.15.2 does the same.
- If the background Host is stopped by force while a first use prepares, its answer may not name the next command. Ask your agent to go on, and the first use continues from what it has.

**Removing AlphaLattice** is described in [Install and start](install.md#remove-alphalattice), with what stays on your computer.

**For those who build on it**

- A workspace begun on 0.2.16 records its adjusted close under a method of its own; an older workspace keeps the provider's series and its recorded method.
- A panel's seal depends on its rows alone, never on how its batches were cut.
- The version flag answers without a workspace and before the client starts.
- With `ALPHALATTICE_ROOTS_EXPLICIT=1`, a run that names no data folder of its own is refused instead of using the default one.
- A change to the words an agent reads carries a receipt of the recorded steps replayed with it, and recorded refusals from real runs replay on Claude Code and Codex.

## 0.2.15.2

**AlphaLattice 0.2.15.2 is for the person trying it for the first time. A first use you leave halfway is finished by your next session, and the report opens with what you need to know: did the portfolio pass, what to watch, who disagreed and how that was settled.**

### Measured on one Windows desktop

| | 0.2.15.2, Claude Code with Haiku | 0.2.15.2, Codex with GPT-6 Luna | 0.2.15, Claude Code with Haiku | 0.2.15, Codex with GPT-6 Luna |
| --- | --- | --- | --- | --- |
| First use, to the committee's report | 32.0 min | 34.2 min | 28.6 min | 35.8 min |
| Agent usage, first use | $1.80 | $0.29 | $1.62 | $0.34 |
| The next-day Daily, to its reviewed positions | 14.6 min | 14.2 min | 12.3 min | 12.6 min |
| Agent usage, next day | $0.55 | $0.06 | $0.50 | $0.07 |

Before this release, a new user's first use and its next day ran three times in a row on each host, online, in a new folder, with no outside help. All six reached reviewed positions, and none had to be rescued. The table gives each host's third run, on 2026-12-22 for the trade date 2026-12-17, with most of the machine's other work paused; the two hosts' runs overlapped. The two runs before it shared the machine with software builds, and a first use took 51 to 59 minutes there, a next day 15 to 17. The first run of each host was a build a few fixes earlier.

This release is about reaching the end, and it is not faster than 0.2.15. The next-day Daily took about two minutes longer here, on a different trade date. With Claude Code, that day gave the agent about a third more filing text to read (250 KB against 184 KB), and AlphaLattice's own update took 4.0 minutes against 3.7. With Codex, the update ran beside other work and took 4.5 minutes against 3.1. These are single runs. Every time stops when the reviewed result is there. The 0.2.15 notes gave Codex's first use as 40.9 minutes because they also counted its answer to a follow-up question. Agent usage covers the whole day, at each provider's list price.

**The first days hold together.**
- A first use you did not finish is found again. A new session in the same project goes back to that workspace, tells you what is left, and finishes it for its own date before any later one. Before, the agent could open a second, empty workspace and never reach your positions.
- If you mistype a workspace folder, the answer names the folder it could not find and gives you your own command again with this project's workspace in it, or the folders to choose from.
- On Codex, in a project you trust, your first message now waits up to three minutes for AlphaLattice's tools to load. Before, the first request could be lost while the server was still starting.

**It goes on when something gets in the way.** Trial runs as a new user on a busy machine, and a new test that breaks each step on purpose, met these before the release.
- An experiment cut short, by a closed laptop or a crash, resumes and keeps the work it finished. Before, a few interruptions could use up its attempts and end first use with no positions.
- One worker process that is slow to exit delays the next experiment. Before, every later experiment was refused.
- Another program that Windows gave a used process number, such as a game launcher, is no longer mistaken for one of AlphaLattice's own workers. Before, that could refuse every later study.
- A file that a virus scanner or a sync folder holds for a moment is tried again. Before, half a second at the wrong moment could stop first use until the workspace was restarted.
- A first use interrupted between its finished portfolio and its activation goes on when you send the same request again. A strategy you have stopped stays stopped.
- When the price provider limits your requests, the Daily resumes to its positions once the limit has passed. A first use waits for that time by itself when it can, and otherwise tells you the time and the command that goes on.
- A step that a busy machine answers late is asked again. Before, the run could end without knowing whether the step had been done.
- Your answer counts when the agent copies its question's id with a wrong digit or leaves its code out: the refusal names the command that is accepted.
- The review a finished Daily offers starts with the command as printed.

**A report you can read.**
- The report is written in one language, the one you write in, and gives a reason beside each objection.
- The first screen says whether the portfolio passed, which holdings to watch and why, who disagreed and how each objection was settled, the largest holdings and changes, and how much was checked.
- Committee members and risks can each give one short line in the language you write in, and the first screen shows them. Company names stand where codes stood, and each SEC filing the review recorded opens at sec.gov.
- Everything the earlier report held is still there, closed at the end as the full record.

**The daily review reads today's book.**
- A risk carried over from an earlier day now shows the holding's weight then and its weight now. Before, a review could reason from an old weight as if it were today's. A risk whose holdings have all left the portfolio is shown apart and asks for nothing.

**Safer model files.**
- AlphaLattice checks the structure of a saved LightGBM model before loading it, and refuses one that is malformed. This guards against the published advisory GHSA-fhjh-xqqj-cjf5 until LightGBM releases a fix; our security check accepts that one advisory by name until then. Models AlphaLattice fitted load and predict exactly as before.

**On PyPI,** the project page now shows its pictures, and its links open the release you are looking at.

0.2.15.2 opens a 0.2.15.1, 0.2.15, 0.2.14 or 0.2.13 data root and research workspace in place; see [Upgrading](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md#upgrade-from-02151).
A finished 0.2.15 or 0.2.15.1 workspace opens in place, and its next daily update runs without replanning or retraining.

## 0.2.15.1

**AlphaLattice 0.2.15.1 publishes 0.2.15 to PyPI, and takes the answers you give as you give them.** 0.2.15's PyPI publish stopped at its Windows rehearsal: the publish workflow named the package index with a trailing slash that the lock does not record, so the locked rehearsal refused it. The workflow now names the index exactly as its lock does, and a check holds every workflow's package index to the lock's.

- Your yes to the daily question now covers both things it asks for, the network and the default SEC budget. 0.2.15's notes said the Daily no longer asks again for SEC filings; that held only when the agent had recorded your yes for each one, and otherwise the next Daily asked again. A workspace that already holds your yes needs nothing from you.
- Your answer about who reads the filings counts in whatever language the agent asked you. Before, an agent that asked in Chinese could have your answer refused, and first use stopped there.

0.2.15.1 opens a 0.2.15, 0.2.14 or 0.2.13 data root and research workspace in place; see [Upgrading](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md#upgrade-from-0215). The measurements in the 0.2.15 notes below were taken with 0.2.15.

## 0.2.15

**AlphaLattice 0.2.15 lets first use and the Daily finish on their own, with reviews you can trust. With Claude Code and Haiku, a new user's first use reaches the committee's report in 28.6 minutes for $1.62 of agent usage, against 0.2.14's 32.7 minutes and $1.92, and the next-day Daily completes its own reviewed goal in 12.3 minutes for $0.50, against 11.9 minutes and $0.42, now reading its review's evidence through the review road. First use now stays within the Host's memory budget, and reviews can read SEC EDGAR filings as a guarded Evidence source.**

### Measured on one Windows desktop

| | 0.2.15, Claude Code with Haiku | 0.2.15, Codex with GPT-6 Luna | 0.2.14, Claude Code with Haiku | 0.2.14, Codex with GPT-6 Luna |
| --- | --- | --- | --- | --- |
| First use, to the committee's report | 28.6 min | 40.9 min | 32.7 min | 33.8 min |
| Agent usage, first use | $1.62 | $0.34 | $1.92 | $0.29 |
| The next-day Daily, to its report | 12.3 min, $0.50 | 12.6 min, $0.07 | 11.9 min, $0.42 | 12.1 min, $0.07 |

These runs used the 0.2.15 release candidate on 2026-12-21, for the trade date 2026-12-18, online, in a new folder, with no outside help, one host at a time, with the machine's other heavy work paused. Of each first use, AlphaLattice's own work took 19.4 minutes with Claude Code and 20.3 minutes with Codex; the rest is the agent's turns, which vary from run to run: an earlier run of each host at the near-final candidate read 30.0 and 9.2 minutes with Claude Code and 31.0 and 14.3 minutes with Codex. The Codex runs start from a release folder made from the wheel, as a user's does. Both hosts keep their reasoning effort as shipped.

Memory: read with one sampler on both versions, first use's peak committed memory is no higher than 0.2.14's (9.59 GB against 9.57 GB), and 0.2.15 keeps it within the Host's 10 GB budget by starting only the study workers that fit beside what the Host already holds; this release's measured first use peaked at 7.44 GB of sampled resident memory with Claude Code. 0.2.14's table printed 5.2 GB and 4.9 GB from a reading whose records are gone.

AlphaLattice 0.2.15 opens a 0.2.14 or 0.2.13 data root and research workspace in place.
See [Upgrading](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md#upgrade-from-0214) for the steps.

### What changed for you

**First use and the Daily finish without you.**
- First use closes once its goal is answered: on both hosts the guide and the Skill say the goal's answers are the agent's to give, so the agent no longer loops asking you for a go-ahead.
- A dated sentence on a workspace that has finished first use runs the Daily, and the Daily closes its own goal instead of stopping to ask.
- A later Codex session finds the research workspace its first use completed: the Daily serves it when no workspace is named, and a request to start a different, empty workspace is refused with the recorded one named.
- A Task runs one command at a time: a second request for a running Task waits for it, and a stopped Task resumes only through its confirmed recovery, so a repeated start no longer interrupts a running study.
- First use stays within the Host's memory budget: a study starts only as many workers as fit beside what the Host already holds, and refuses by name when none fit, instead of the Host being stopped at its limit.
- The SEC desk's wide dispatch no longer splits a Daily's plans into extra bundles.

**Less repeated work in the Daily.**
- The measured Daily is not faster or cheaper than 0.2.14's: 12.3 minutes and $0.50 against 11.9 minutes and $0.42 with Claude Code. Its review now always reads its evidence before it publishes.
- A Daily's score inputs frame only their declared history, universe maintenance runs in one transaction, an unchanged frozen observation is decoded once per read, and a recorded Evidence invocation key is hashed once.

**Evidence and reviews.**
- SEC EDGAR is a guarded Evidence source: a review plans its evidence from filings, and current filings are committed before company facts.
- A review joins the road already open for its book and update, a checkpoint reads the answers it accepted, and repeating a dated review resumes its open road in the same folder.
- A review folder that moved is found again through its binding, and no answer file opens before that binding is proved.

**Reflection.** One read returns a closed question's digest to the agent, and the research Skill carries the reflection step.

**Install and Windows.**
- Releases publish the verified wheel to PyPI as well as GitHub; the wheel carries the lock files of the exact dependency versions it was tested with.
- When a save would replace an existing output file, the refusal offers the same command with a free path where it can.
- On Windows, a guarded plugin starts past the 260-character path limit and cleans only its own labels.

**Reviews you can trust.**
- An update's review publishes only through its review road, and the update's readback offers that road's start, so a Daily can no longer publish a review that read nothing.
- A first use whose date has nothing new to read continues to its CRO review instead of stopping at a road it cannot complete.
- Specialists start through the host's own subagent tool on both hosts, so a Codex Daily no longer stops at the Analyst step.
- First use records the maintainer's lesson in the workspace's history and binds the agent session to its workspace, so the next day's Daily finds both.

**Your answers, as you gave them.**
- A setting changes only on your words that answer its question; when you change your mind, the agent asks again and both answers stay recorded.
- Under your standing daily yes, the Daily no longer asks again for SEC filings at the default budget.
- The questions first use must ask you reach the agent whole, even in a long answer.

**Answers the agent can act on.**
- Answers print whole ids and always carry their next step, and a first use that reaches its time cap prints how to continue.
- Every command AlphaLattice offers runs as printed in Windows PowerShell.
- A refused request names the field to fix.
- A new workspace's data update reads as waiting for its first preparation, not as an error; the committee's role cards state the form of their submissions; and no committee is offered after you decline it.
- On Claude Code, a goal's answer carries its usage note in the body rather than as a red error, and a sealed goal reads back the outcome it was sealed with.

### For integrators

- A completed goal's export names its goal to every delivery read.

- Codex's agent host plugin reuses verified launch profiles and retained import facts.

### Corrections to 0.2.14's notes

- 0.2.14's notes said the stdio server speaks MCP 2. That is the MCP Python SDK 2.x; the server negotiates the MCP protocol versions 2025-11-25 and 2025-06-18 and keeps older clients working.
- 0.2.14's notes said an agent started from a downloaded release folder writes nothing outside your project folder. The documented launcher keeps your workspace and AlphaLattice data under the release folder, and Codex's startup also writes verified temporary copies in the system's temporary folder.

## 0.2.14

**AlphaLattice 0.2.14 brings Codex with GPT-6 Luna up to Claude Code's pace. A new user's first use reaches the committee's report in 33.8 minutes for $0.29 of agent usage, against 0.2.13's 64.8 minutes, and the next-day Daily reaches reviewed positions in 12.1 minutes for $0.07, against 31.5. Claude Code with Haiku keeps its pace: 32.7 minutes to the first report for $1.92, and 11.9 minutes to the Daily's report for $0.42.**

### Measured on one Windows desktop

| | 0.2.14, Claude Code with Haiku | 0.2.14, Codex with GPT-6 Luna | 0.2.13, Claude Code with Haiku | 0.2.13, Codex with GPT-6 Luna |
| --- | --- | --- | --- | --- |
| First use, to the committee's report | 32.7 min | 33.8 min | 33.5 min | 64.8 min |
| Agent usage, first use | $1.92 | $0.29 | $1.61 | $0.78 with the Daily |
| The next-day Daily, to its report | 11.9 min, $0.42 | 12.1 min, $0.07 | 10.1 min, $0.31 | 31.5 min |
| Peak resident memory, first use | 5.2 GB | 4.9 GB | 4.71 GB | not measured |

These runs used release-candidate builds of 0.2.14, online, in a new folder, with no outside help, one host at a time on a machine also running other work (processors 29 to 38% busy on average). Both hosts keep their reasoning effort as shipped.

AlphaLattice 0.2.14 opens a 0.2.13 or 0.2.12 data root and research workspace in place.
See [Upgrading](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md#upgrade-from-0213) for the steps.

### What changed for you

**First use finishes what it starts.**
- First use waits until research is ready before it saves its inputs, keeps its questions open until you answer them, and completes once the committee it convened has closed.
- A review road no longer stops when several Analyst answers arrive together: it files each accepted answer once and never asks again for an answer it already accepted. A road an earlier version left waiting goes on after the upgrade, or names the one accepted answer to put back.
- First use opens from a release folder with its verified launcher, and keeps its progress and final answer within what an agent reads inline.
- On Codex, first use waits in one session instead of polling.

**Fewer calls and less waiting.**
- Each answer offers the next request whole, and three large reads print about half as much with the next step kept whole.
- Evidence Analysts read a review in fewer, shorter packs, and their consent is reused within the bundles and time you approved.
- The Daily reads your standing answers on network use and Analyst reading, reads stored prices per batch of listings, stores only new adjusted-return changes, and applies each batch of listings in one transaction.
- Unchanged research inputs are verified once per request, decision records are hashed once per stage, and a market snapshot's bars are checked once, where they are made.
- Data preparation no longer slows to a crawl beside busy Python work.

**A Host you can stop and recover.**
- Stopping the Host ends its work within its bound, and interrupted tasks resume on the next start.
- When the Host is not running, the answer offers to start it with the installed launcher and your data root, and recovery keeps both.
- The stdio server speaks MCP 2 and keeps older clients working.

**Research that remembers.**
- Ask what a workspace knew, tried and decided at a past date.
- Each day's book, review and outcome is logged as it was known: a forward record.
- Research lessons cite the facts they were learned from. Recall marks stale lessons, ranks by recency and importance, and answers from full text until its retrieval models are installed.
- Alpha model files are shared across workspaces and restores.

**The committee.**
- The PM reads the entered book's overnight delay cost, and liquidity is read from the book's declared capital.
- The committee reads the evidence of the study a book came from, and each member gets its own bundle.
- Evidence gaps for issuers that left the market are reported separately.

**Safer inputs and folders.**
- A research input changed on disk is refused before any work, with the payload check's reason.
- A review keeps its folders inside its workspace, even after the workspace moves, and Configure lets Claude Code edit a workspace on another drive.
- In a downloaded release folder, the agent starts AlphaLattice by relative paths, so a folder path with a space works, and it writes nothing outside your project folder.

**The Workbench.** Filings reviewed are shown apart from weight read or checked, and preparation progress explains superseded training tasks.

### For integrators

- Claude Code is described by a native agent host plugin, read from the plugin registry on every path, and Evidence reviews use one recorded source plugin.
- Task scheduling and recovery rules live in their own modules.
- AnyIO 4.16.0 and MCP 2.

### Deprecated

- `refusal:experience.recall_models_missing`. Recall no longer refuses without its retrieval models: it answers from its full-text half and names the missing vector half. Read `answer:EXPERIENCE_RECALL.vector_half`. Earliest removal is 0.3.0.

## 0.2.13

**AlphaLattice 0.2.13 takes a new user from an empty folder to the committee's report on the full universe in 33.5 minutes with Claude Code and Claude Haiku, against 0.2.12's 37.4 to 41.1, for $1.61 of agent usage against $2.43 to $2.47. The next-day Daily reaches reviewed positions in 10.1 minutes for $0.31, against 0.2.12's 13.1 minutes. Codex with GPT-6 Luna now runs the same journey too, at about 40% of the price and more slowly: $0.78 for first use and the Daily together, against Haiku's $1.92, 64.8 minutes to the first report.**

### Measured on one Windows desktop

| | 0.2.13, Claude Code with Haiku | 0.2.13, Codex with GPT-6 Luna | 0.2.12, Claude Code with Haiku |
| --- | --- | --- | --- |
| First use, to the committee's report | 33.5 min | 64.8 min | 37.4 to 41.1 min |
| AlphaLattice's own share of first use | 22.5 min | not separated | 23.4 to 24.6 min |
| Agent usage, first use | $1.61 | $0.78 with the Daily | $2.43 to $2.47 |
| The next-day Daily, to reviewed positions | 10.1 min, $0.31 | 31.5 min | 13.1 min |
| Peak resident memory, the run's processes | 4.71 GB | not measured | 5.03 GB |

These runs used release-candidate builds of 0.2.13, online, in a new folder, with no outside help. Choose Claude Code with Haiku for speed, or Codex with GPT-6 Luna for price; both keep their reasoning effort as shipped.

AlphaLattice 0.2.13 opens a 0.2.12 or 0.2.11 data root and research workspace in place.
See [Upgrading](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md#upgrade-from-0212) for the steps.

### What changed for you

**First use and the Daily do less waiting and less repeated work.**
- First use asks its setup questions together, remembers each answer, and goes on to the review in one command, so the agent waits on you once.
- Every answer carries its next step, so the agent never reads a result twice, and each command's answer fits what an agent reads inline.
- Evidence is packed into fewer Analyst bundles with the excerpts inline. Analysts read routine filing excerpts only when they need them, an oversized brief is split and its answers combined, and the Analysts' consent is asked once, after the bundles are final.
- Evidence no longer rereads unchanged filings on a first use's date, and verified Risk and Evidence digests are reused within each task.
- The Daily no longer rereads all held market prices after each write, records each listing audit in one read and one write, and runs on the processors a background task gives back. Strategy builds stop re-checking the same feature data at every step, and market data updates write each batch in fewer database statements.
- The first answer no longer waits behind background start-up loads.

**Codex with GPT-6 Luna, end to end.** One command now runs first use and the next Daily on Codex. Codex starts the Host from its MCP server outside the turn, binds with approved network access, waits for Tasks and review checkpoints in fewer calls, reads Analyst bundles whole, and loads the whole agent guide beside your own AGENTS.md. Bundle and committee commands run in both Bash and PowerShell.

**Less memory.** The Host frees parsed source trees when idle and decodes market observations per request. Research tasks running together share one copy of market data, numerical workers reserve only the memory they use, and a research study waits for memory instead of stopping the Host. The run's peak resident memory fell from 5.03 GB to 4.71 GB.

**The Workbench.**
- `alphalattice workbench link` gives you a fresh link, and your agent gets one when the Host is already running.
- Pages agree on a book's positions date and review state.
- Pages show words instead of raw markup, bare codes or hash fragments, name upgrades, goals and workspaces in your words, and list every choice in full.

**Steadier research.**
- A first use with no fitting strategy stops at its prepared data and says so.
- The daily update continues whichever strategy you activated, and the Workbench can plan it without naming a strategy.
- A daily update no longer offers the committee after you turn it off.
- The committee gives the PM every fact it cites by alias.
- Reopening a completed review refuses a stale CRO folder.
- The monthly refit writes its outputs durably.

### Corrected

- `answer:COMMITTEE_READ.discussion_closes_at` is a string or null, and `answer:COMMITTEE_READ.verdict` an object or null: their non-null declarations were never true on the wire: the Host sends null before the stances are revealed and before a verdict.

## 0.2.12

**AlphaLattice 0.2.12 takes a new user from an empty folder to the committee's report on the full universe in 37 to 41 minutes with Claude Code and Claude Haiku, about 0.2.11's 41, with three to five Analysts reading Evidence instead of eight and a third less agent usage ($2.43 to $2.47 against $3.66). AlphaLattice's own share fell from 28.1 minutes to 24.6 and 23.4, and the next-day Daily took 13 minutes from the close's data to reviewed positions. The investment committee now runs straight through: its members start together, the PM states its view first, and the verdict follows about five minutes later with no waiting. Data reads and writes go through one columnar storage layer, so the data root and workspace are smaller. It opens your 0.2.10 or 0.2.11 data root and workspace in place.**

### From an empty folder to the committee, at full scale

On one Windows desktop, Claude Code with Claude Haiku ran first use online on the full universe (about 520 listings) twice: run 1 on an earlier build of this release, run 2 from a wheel of the release candidate, installed in a new folder. Each covered data download, strategy build, Evidence, three Analysts in parallel, the chief risk officer and the investment committee's report, with no outside help. The machine averaged 29% and 36% busy across its processors, other work included.

| | 0.2.12, run 1 | 0.2.12, run 2 | 0.2.11 |
| --- | --- | --- | --- |
| To the committee's report | 37.4 min | 41.1 min | 40.7 min |
| AlphaLattice's own share | 24.6 min | 23.4 min | 28.1 min |
| Interventions | none | none | none |
| Analysts reading Evidence | 3, in parallel | 3 in parallel, then 2 on the dated positions | 8 |
| Agent usage | $2.47 | $2.43 | $3.66 |
| Evidence read or checked, by end weight | 100% | 99.6% | 98.4% |
| Peak memory, the run's processes | 4.9 GB | 5.4 GB | 5.17 GB |
| Data root and workspace after first use | 5.8 GB and 0.95 GB | 5.7 GB and 0.94 GB | 8.0 GB and 1.25 GB |
| The next-day Daily, from the close's data to reviewed positions | 13.1 min | not run | not measured with an agent |

Both runs ended with the committee's PROCEED_WITH_NOTES. In run 1, three Analysts read the Evidence in 4.4 minutes and the chief risk officer reviewed in 3.0, and the committee went from its members' start to the report in under 4 minutes. Run 2 took 3.7 minutes more, measured the same way, to the end of the turn that delivered the report. Its data preparation and strategy build were 1.6 minutes faster. Its slowest Analyst took 6.1 minutes against 4.4. Its review then asked for a second round of two Analysts on the dated positions, 2.6 minutes that run 1 did not spend. Its committee took 1.5 minutes longer for a challenge the chief risk officer raised and the PM ruled on. The next-day Daily ran in run 1's workspace after the 12-08 close: the product waited for the close's data, then updated, reviewed and published the 12-09 positions in 13.1 minutes. These are single runs on a busy machine, not averages.

### Faster against 0.2.11

- The investment committee no longer waits. The agent starts the three members together and sends the PM's stance first, so the reveal comes as soon as the members have written. Each waiting step names who must act next. In an earlier 0.2.12 build, a committee spent 10.5 minutes waiting for a stance only the PM could give.
- The PM is offered its rulings as soon as a challenge reaches it, instead of after the discussion window closes. One measured committee waited 249 s less.
- Input verification takes 9.2 s instead of 23.5 s on Windows. Within one preparation it reuses the row proof written moments earlier, and a file changed in between is still checked in full.
- The market data provider converts each fetched price once instead of three times: 13.9 s less in data preparation for the full universe on Windows, with every stored row unchanged.
- Data preparation and feature computation do less work per listing: 15% less preparation time and 28% less feature CPU on the full universe, with identical results.
- The default book no longer computes a covariance matrix it does not use.

### Storage

- Every data file is read and written through one columnar layer (Apache Arrow over the data lake). Of the 59 places that opened data files directly, 58 now go through it, which removed whole-file reads and repeated row conversions. The one left reads bodies sealed by earlier versions, so old data still opens.
- The data root after first use is 5.8 GB, against 8.0 GB.

### Fixes

- On Windows machines with four processors, Host Tasks are queued and run instead of waiting for a slot that never frees.
- The SEC download ledger has one writer, so a long Evidence download no longer corrupts it.
- The Evidence review continues by itself after each step instead of stalling between them.
- The Daily asks once whether to convene the committee and remembers your answer.
- Errors from the agent interface name the refused field and the next step.

### Known limits

- AlphaLattice's own share is now about 24 of the 37 to 41 minutes; data preparation (8.9 minutes) and the strategy build are its largest steps, and 0.2.13 targets them with the agent's review.
- In a Daily's review, an issuer the SEC lists under more than one ticker can be named by another of its tickers (Block appeared as BSQKZ, not XYZ). The risk is still listed; 0.2.13 names it by the held listing.
- A Daily review run in the evening can expire before the next open; refresh it before the open when it must cover the entry.
- Evidence still parses each SEC filing twice, once for the download summary and once for the reviewed document, about 50 s of a first day. Combining them changes stored seals, so it waits for 0.2.13.
- This release's full-scale runs used Claude Code. The Codex run was not repeated; 0.2.10's notes give its last measurement.

**Upgrade in place.** 0.2.12 opens a 0.2.11 or 0.2.10 data root and workspace as they are; no data moves. Stop the old Host, install 0.2.12, and start it on the same workspace; see [Upgrading](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md#upgrade-from-0211).

## 0.2.11

**AlphaLattice 0.2.11 takes a new user from an empty folder to the committee's report on the full universe in 41 minutes with Claude Code and Claude Haiku, against 55 minutes on 0.2.10. AlphaLattice's own share fell from 35.7 to 28.1 minutes; the strategy build is a quarter faster, the first market rows are on screen in 29 seconds, and an idle Host holds less than half the memory it did. It opens your 0.2.10 data root and workspace in place.**

### From an empty folder to the committee, at full scale

On one Windows desktop, Claude Code with Claude Haiku ran first use online on the full universe (about 520 listings): data download, strategy build, Evidence, eight Analysts, the chief risk officer and the investment committee's report. It needed no outside help. Other work kept 5 to 7 of the machine's processors busy throughout.

| | 0.2.11 | 0.2.10 |
| --- | --- | --- |
| To the committee's report | 40.7 min | 55.3 min |
| AlphaLattice's own share | 28.1 min | 35.7 min |
| Interventions | none | none |
| Agent usage | $3.66 | $2.69 |
| Evidence read or checked, by end weight | 98.4% | 75.9% |
| Peak memory, the Host's processes | 5.17 GB | 5.3 GB |
| Data root and workspace after first use | 8.0 GB and 1.25 GB | 5.7 GB and 2.9 GB |

The run ended with 80 positions and the committee's PROCEED_WITH_NOTES. AlphaLattice's 28.1 minutes break down as data preparation through the first update 20.8, Evidence preparation 3.4, the Analysts' review 2.4 and the committee 1.1. More data now lives once in the shared data root instead of each workspace, so the root grew and the workspace shrank. This is a single run on a busy machine, not a guarantee.

### Faster against 0.2.10

- The strategy build on the full universe took 511.8 s against 684 s, on a Windows desktop with four cores.
- Price history for the full universe loads from local files in 115 s, against 330 s before.
- The first market rows reach the screen 29 s after first use starts, and every listing by 180 s.
- The full-universe Daily verifies its input snapshot once instead of at each step: 61.0 s against 66.3 s in a paired run.
- An idle Host releases what it no longer reads: after a deep trim it holds 584 MB of private memory, against 1,357 MB, and its next Task starts as fast as before.

### Fixes

- A Task stopped part way leaves the workspace ready to resume.
- A Daily update stopped by its audit resumes as the same update.
- A book selected at first use runs forward in the Daily.
- A Risk study runs after another workspace's Host has stopped.
- A plan no longer refuses an input file whose only change was a link; the file's bytes decide.
- SEC requests and estimates use five requests per second.
- On Codex, the agent asks your approval to start the Host outside its sandbox, and you choose where the data root lives.
- Plugins install on any volume, and staging accepts a folder owned by an administrator.

### Known limits

- Data preparation is 34% of first use's own time and runs well below the processors it is given; 0.2.12 targets it.
- This release's full-scale run used Claude Code. The Codex run was not repeated; 0.2.10's notes give its last measurement.
- When Claude Haiku waits on a subagent, it can schedule its next check later than needed; in this run that idled about 9 minutes of the 40.7.

**Upgrade in place.** 0.2.11 opens a 0.2.10 data root and workspace as they are; no data moves. Stop the 0.2.10 Host, install 0.2.11, and start it on the same workspace; see [Upgrading](https://github.com/xinglin-li/alphalattice/blob/v0.3.3/docs/public-source/upgrading.md#upgrade-from-0210).

## 0.2.10

**AlphaLattice 0.2.10 takes a new user from an empty folder to a reviewed committee report on the full 518-listing universe, with no help along the way. Claude Code with Claude Haiku got there in 55 minutes for $2.69, and Codex with GPT-6 Luna in 78 minutes. It runs beside your other work, stores each piece of data once, keeps its disk level through a month of daily use, checks market and SEC data against the awkward cases real providers send, and lets you add your own factors as plugins.**

### From an empty folder to the committee, at full scale

On one Windows desktop, each agent installed this release's wheel into a new folder and ran first use online on the full universe: data download, strategy build, Evidence, the Analysts, the chief risk officer and the investment committee's report. The two runs shared the machine at the same time. Neither needed outside help.

| | Claude Code, Claude Haiku | Codex, GPT-6 Luna |
| --- | --- | --- |
| Listings | 518 | 518 |
| To the committee's report | 55.3 min | 78.1 min |
| AlphaLattice's own share | 35.7 min; the rest is the agent's | not separated |
| Agent usage | $2.69 | 36.6M input tokens (35.1M cached), 0.18M output |
| Peak memory, the Host's processes | 5.3 GB | 5.7 GB |
| Data root and workspace after first use | 5.7 GB and 2.9 GB | 5.7 GB and 3.0 GB |
| Data stored twice | none | none |

On Codex, the sandbox does not let a program start a background process, so you start the Host once from your terminal with the command the agent gives you. Both agents recalled research experience from earlier work on their own and read it back correctly in a fresh session. These are single runs, not guarantees.

### Runs beside your other work

- Parallel research work runs below normal priority, leaves at least two processors idle, uses at most three quarters of them, and rereads the machine's load between units, so a game or other work keeps its share. A core count you set is used as set.
- The Host works within a 10 GB memory budget. The full-scale first uses above peaked at 5.3 and 5.7 GB.
- Strategy building reuses a finished Task's idle workers for the next start like it, which cuts its CPU time.

### Data stored once, and a disk that stays level

- Each piece of content is stored once per machine and cited where it is used. A superseded Feature panel generation is released once no Task still reads it, and the current one is never touched.
- In a simulated month of daily use, with ten research workspaces created, five removed and one restore, the data root stopped growing after day 10: over days 11 to 30 it shrank by 40 MB as older data was compacted. Each live research workspace held about 425 MB, a removed workspace's data was collected after its grace period, and no file was left without an owner.

### Data you can trust

- Market data is tested through the real client against a recorded wire: a delisting by cash acquisition, a ticker change, a reverse split, a spin-off, a special dividend above a tenth of the price, and the bad answers providers send (an empty answer, a missing or zero close, a repeated date, an unfinished session's partial bar, a daylight-saving boundary). Each is handled or refused by name, never passed on silently.
- Two different rows for one listing and date are refused by name and retried; identical rows collapse into one.
- SEC filings: a rate limit is waited out as the SEC asks, and a malformed or empty filing index or a company whose ticker changed is handled or refused by name. An amendment replaces only the sections it carries, the original stays in history, and each evidence result names the filing each section came from.
- A split recorded late continues the issued results forward with a disclosed correction: what was issued keeps every byte, and each affected settlement shows the split's effect in basis points.
- Identities and verification use BLAKE3. Files are verified when they enter and leave and while the Host is idle, instead of on every read.

### Add your own factors as plugins

- `alphalattice plugin new my-factor` writes a factor plugin with its manifest, code, a sample and a test. `alphalattice plugin verify my-factor` checks it and names each fault with the change that fixes it.
- A plugin runs in its own process under the Host's resource budget, with its own working and temporary folders. Verifying and trial runs need no confirmation; activating a plugin in your workspace asks first.
- The built-in model families, eight alpha, three risk and three sector adapters, load through the same plugin path. Start with [Write and verify a plugin](plugins.md).

### Faster against 0.2.9

On a Windows desktop with four cores, both versions installed from their wheels, in one paired comparison:

- Evidence's run took 5.2 s against 7.6 s, and opening its runtime 0.6 s against 1.1 s.
- A first query read took 0.47 s against 0.83 to 0.92 s, and stopping the Host 0.10 s against 0.54 s.
- Planning a Daily took 0.80 s against 1.29 s. Preparing the Daily took 26.3 s against 26.1 s, the same within its noise.
- Between two full-scale first uses a day apart during this release's work, the strategy build fell from 11.9 to 8.8 minutes and the committee's wait from 6.3 to 1.8 minutes.
- AlphaLattice now runs on Python 3.14.

### Smoother first use

- One command carries first use from preparation to the review, and the agent asks once how to read the Analyst bundles, with each way's size and expected minutes. When the bundles do not fit one session, only the subagent way is offered.
- A completed goal offers to record experience as an option instead of a required step, and the Daily closes its Session's goal after a published review.
- A refused request names the fields its location accepts, so an agent can correct it in one try.

### Known limits

- A full-scale first use still takes about an hour. Its data preparation, about 12 minutes, uses only part of the processors it is given; 0.2.11 targets it.
- On Codex, start the Host once from your terminal, and note that Codex keeps AlphaLattice's data root inside its own sandbox's package folder.
- A Host trial's review can stay awaiting with no result body stored.
- Opening Evidence's history reads 0.93 to 0.99 s against 0.2.9's 0.66 s on the same desktop. Both versions take the same steps; the versions run on different Python interpreters, and the remaining share of each is being measured.

**Start with a fresh data root and research workspace.** AlphaLattice now uses
BLAKE3 for internal identities and verification. It opens only data created in
the new format. Use the original release to open data roots, workspaces, and
backups created by an earlier release.

Request fields carrying internal digests now require the `blake3:` prefix. Earlier digests are refused.

**Background Host residency is opt-in.** A detached Host stops after 15 idle
minutes when no work is due. Use `alphalattice serve --detach --resident` for one
launch, or set `ALPHALATTICE_HOST_RESIDENT=1` for future launches.

## 0.2.9

**AlphaLattice 0.2.9 starts faster, runs Tasks more reliably, frees unused storage, and makes research results easier to check.**

### Faster

**Faster on the same machine.** On a Windows desktop with four cores, each version freshly installed and started cold, a first use took 34.9 s against 0.2.8's 42.9 s, the median of three alternating runs on a pre-release build. A second command, answered by the resident Host, took 0.20 s against 0.61 s, and starting the Host on an existing data root took 4.2 s against 8.4 s.

- Supported commands from you or a bound agent go straight to the resident Host. It keeps databases open and loads handlers as needed. Earlier worker and log-reader startup saved 3.13 s in a paired first-use test on generated data. Reusing unchanged source checks saved 1.97 s in a separate pair. Fixed CPU budgets skip sampling, and eligible Windows child processes start directly.
- Daily reuses verified history, inputs and table layouts and scores only eligible listings. Feature scoring took 2.79 s versus 3.00 s on 0.2.7 in a generated Daily benchmark, with the same results.
- On generated data, preparing three review bundles took 2.156 s versus 5.968 s. With one million chunks, Chinese search’s 95th-percentile latency fell from 267 to 173 ms by default and from 242 to 154 ms with a search scope. The bundles and search results matched.

### Steadier

- Start with a version-pinned command or the Claude Code plugin. Each data root has one background Host that starts on demand, restarts after a stop, and stops when idle with no work due. `alphalattice host stop` finishes active work, including strategy reads. Failed background starts report the reason and clean up their timers. Help leaves the Host alone and `serve` runs it in the terminal.
- Interactive Tasks get priority over queued background work. Background waits wake on events. Cancellation interrupts queries and cleans up child processes. Host reports include memory limits. On Linux, observation mode can work without a memory monitor or a cgroup manager.
- On Windows, Daily updates and research-input preparation work with the market database open. Restored workspaces can start again on the same system. Upgrades reuse verified work, report their duration, and preserve Panel preprocessing records. Existing 0.2.8 data roots open without moving data. Older workspaces upgrade on opening. Those last opened before 0.2.7 must first be opened in 0.2.7.

### Lighter on disk

- `alphalattice task show <task> --section storage` shows bytes by category and the amount reclaimable. `alphalattice storage reclaim` shows the plan and asks for confirmation. On startup, the Host clears scratch it can attribute to ended Tasks.
- Backup sizes are visible. The Host prunes backups and collects eligible unshared data after a workspace has been missing for 30 days. Data held by another workspace is kept. The idle file check drops verification records for files no longer held.

### Results you can trust

- Each Daily shows five advisory market-data checks with verdicts and failure counts. Corporate action audits explain why they stop, and sealed Factor inputs stay free of verification journals.
- Verified files are trusted until their size, timestamps or file identity changes and are rechecked while the Host is idle. `ALPHALATTICE_FILE_TRUST=0` checks file contents on read instead. Code identities track executable changes and survive moves of unchanged code.

### For integrators

- Requests enter through one registered operation interface. Unknown operations are refused by name, and decisions that belong to a person are requested and recorded. Resource leases share the configured CPU budget. Caches have declared bounds. Outbound requests use approved hosts and timeouts per source.
- Startup captures configuration once. Runtime timestamps and digests use shared rules. Telemetry can commit during catalog reads, and the timing ledger counts schema work.
- Source verification checks an offline first trial within ten minutes and identifies stalled test phases or locations. Performance checks use per-operation budgets and a 2% hot-loop tolerance. Resource reports show the operation observed at peak Host memory.
- Seven packages moved out of `alphalattice.kernel`. Update imports for `data`, `knowledge`, `quant` and `validation` to `alphalattice.capabilities`, `shared_kernel` to `alphalattice.capabilities.domain_contracts`, `data_layer` to `alphalattice.foundation.data_layer`, and `live_evidence` to `alphalattice.evidence.live_evidence`. The old import paths are gone.

## 0.2.8

**One data layer.** 0.2.8 rebuilds how AlphaLattice keeps its data. Everything the product records, from market data to research results, now lives in one data layer on your machine:

- **One event log.** Every change is appended to one log, in order, and never rewritten.
- **One catalog of versioned tables.** Market data and research records are columnar tables in a DuckLake catalog on DuckDB. Each update publishes its market changes there once, and every workspace under the data root reads them from there instead of keeping its own copy.
- **Stored once, checked once.** Market data that several workspaces use is stored once. A sealed file is hashed when it is written and trusted while it is unchanged.
- **Your 0.2.7 workspace comes along.** The first 0.2.8 start upgrades it in one start, after a verified backup. The upgraded workspace reads equal to the old one on every compared record, and the backup is the way back.
- **Evidence search in the Host's own store.** Its text index and vectors are updated as documents change, with no separate search service.

**Faster on the same machine.** On a Windows 11 desktop with four cores and the same generated data for both versions, the whole Daily took 190 s against 0.2.7's 333 s, the median of three paired runs on a pre-release build. A cold `study list` took 0.7 s against 2.7 s.

### Fixed

- A workspace backup restores on another machine, or into another folder, when `backup restore` names its generation by the whole hash. The newest generation and a shortened hash still find only generations taken in the same folder.

### Known limits

- A data root moves or copies to another folder by backup and restore. A root moved or copied by hand is refused when it is opened; restore its backup in the new folder instead.
- The first start after the upgrade from 0.2.7 composes the upgraded workspace once, which adds several seconds to that start only.
- This release has not yet been run in a live Claude Code or Codex session at its final commit.

**Retired settings and refusal codes, for integrators (earliest removal 0.3.0)**

### Deprecated

- `answer:STORAGE_READBACK.inputs` and `answer:STORAGE_PLAN.bindings` are always empty, and `refusal:storage.input_binding_missing` is no longer raised; a version this machine does not hold is refused as `data_layer.input_missing`. Research inputs are kept once on this machine while a study names them; storage cleanup no longer holds or releases them. Earliest removal is 0.3.0.
- `operation:STORAGE_EVIDENCE_REBUILD` and `refusal:storage.evidence_generation_record_misfiled`: The Host's retrieval store keeps no per-generation evidence index, so none is rebuilt, pinned or released; the operation has always refused since. Read the evidence bytes with `operation:STORAGE_READBACK`. Earliest removal is 0.3.0.
- `view:full` full stdout is deprecated (`read.legacy_full_deprecated`); use `--view summary --output PATH` for bounded display and the complete saved answer. Full stdout remains available; earliest removal is 0.3.0.
- The data layer's rollback settings are retired: each family has one reader, the first 0.2.8 start upgrades a workspace's data, and its verified backup is the way back. The opt-in derived Feature and Panel reads went with them, so Feature values and Panel chunks are read from the workspace. Earliest removal of the refusals below is 0.3.0.
- `refusal:causal_outcomes.outcome_store_invalid` is no longer raised; use `refusal:data_layer.outcome_missing`. The execution outcome rollback setting is retired; outcomes are read from the catalog.
- `refusal:data_layer.derived_files_need_host` is no longer raised; use `refusal:data_layer.history_unavailable`. The opt-in derived Panel reads are retired; Panel chunks are read from the workspace.
- `refusal:feature_panel.chunk_unserved` is no longer raised; use `refusal:feature_panel.logical_content_mismatch`. The opt-in derived Panel reads are retired; a missing chunk is refused as the stored reader refuses it.
- `refusal:feature_panel.derived_reads_unserved` is no longer raised; use `refusal:feature_panel.logical_content_mismatch`. The opt-in derived Panel reads are retired; Panel chunks are read from the workspace.
- `refusal:feature_panel.panel_reads_unknown` is no longer raised; use `refusal:feature_panel.logical_content_mismatch`. The Panel read setting is retired; Panel chunks are read from the workspace.
- `refusal:market_data.market_reads_unknown` is no longer raised; use `refusal:data_layer.world_table_not_admitted`. The market read setting is retired; world serves market reads, with the workspace's tables before admission.
- `refusal:portfolio_strategy_lab.array_store_invalid` is no longer raised; use `refusal:data_layer.array_missing`. The array store setting is retired; the Strategy Lab's lanes are read from the data root.
- `refusal:risk_research.risk_store_invalid` is no longer raised; use `refusal:risk_research.covariance_chunk_incomplete`. The Risk store setting is retired; covariance is read from the catalog, with the packed file before admission.
- `refusal:task_control.runtime_retirement_conflict` is no longer raised; use `refusal:task_control.heartbeat_import_unequal`. The upgrade no longer restores old Task runtime files; the pre-upgrade backup is the way back.
- `refusal:workspace_database.derived_setup_absent` is no longer raised; use `refusal:data_layer.history_unavailable`. The opt-in derived Feature view is retired; Feature values are read from the workspace's table.


## 0.2.7

0.2.7 bounds every wait, guides a first Codex session through trusting the project, and fixes several Evidence, Host and retrieval cases. Its test, CI and verification work changes how the project is verified; it does not change how people use AlphaLattice.

### Changed

- Every wait is bounded: `--max-wait` is capped at one hour, a chain of commands keeps its own deadline under that cap on every OS, and workers end with the Host.
- A first Codex session names the project's trust setting and the one step that sets it; it also names a Codex config file it cannot read and the layer that marks the project trusted.
- A refused question relay says what to fix, in English or Chinese.
- A rerun stopped by its Task's stop explains why in words, with the Task's id and how to resume it.
- Evidence search indexes are rebuilt on demand instead of kept on disk, and the observation journal's storage is bounded between checkpoints.
- A retrieval environment built against an older lock is refused with the command that rebuilds it.
- Host resource measurements stay correct when processes exit during sampling.
- Dependencies are updated, and the known vulnerabilities in the lock are cleared.
- Public CI fails verification when a Linux job fails, and the per-change performance job is removed.

### Fixed

- Evidence source documents stored compressed are read.
- Omitted Evidence tables stay available in their original order.
- The path explorer accepts a blocked Task's recorded successor as a resend.
- Verified reads keep their leases, and the lease watcher no longer spins.
- A failed Host read records its cause.
- Setup diagnostics never keep a configured credential, however short.

### Known limits

- This release was not run live with Claude Code or Codex at its final commit. First use, the upgrade from 0.2.6 and the resource budgets are covered by tests, not by a live session.

## 0.2.6

0.2.6 makes Windows and packaged-app setups easier to diagnose, and fixes repeated Evidence reviews, parked preparations and several Windows path and heading cases. Its test, CI and verification work changes how the project is verified; it does not change how people use AlphaLattice.

### Changed

- The doctor checks Windows long-path support and reports when a shell runs inside a packaged app, with the model store it uses.
- The model store location is recorded in `~/.alphalattice/model-store.json`; a pointer written by an earlier version is still read.
- Daily runs get their own Host.
- First-use guidance, Goal delivery and Windows diagnostics are clearer.
- An invalid Evidence need reports the record and the rule it breaks.
- The daily-updates relay commands name their question.
- Public CI audits dependencies, scans for secrets and attaches a software bill of materials (SBOM) to releases.

### Fixed

- A repeated strategy-book review joins the preparation already in flight instead of starting an overlapping one, and a later preparation keeps the reuse of its units.
- A parked preparation is recovered by the Host instead of blocking newer Tasks of its kind.
- A seal record replaced on Windows retries briefly instead of failing on the first access-denied error.
- Research inputs with long Windows paths are staged and published through extended paths.
- An Evidence heading that is blank, including one holding only a non-breaking space, or longer than 256 characters no longer fails its whole unit.
- A model store installed from a packaged app is found by the Host.
- A joined preparation shows its own status text in the Workbench.
- A stored result is reused only when every input that determines it is unchanged, so a changed input no longer reuses a stale result.

### Known limits

- The long-path case is verified with a simulated path boundary, not on a Windows machine with long paths disabled.
- An Evidence unit whose need record is invalid still fails for that unit; the failure now names the record, but its cause is not yet identified.
- A Task whose worker stops may still show RUNNING for a while; CANCEL clears it.
- The repeated-review path is covered by tests; it has not yet been confirmed on a real workspace.

## 0.2.5

0.2.5 makes Evidence failures easier to act on and keeps setup refusals clear before a run starts. Its test and delivery work changes how the project is verified; it does not change how people use AlphaLattice.

### Changed

- Evidence preparation names the failed unit and its cause, and offers the coverage that can still proceed.
- Evidence stop messages are available in Chinese as well as English.
- An unreadable workspace is refused with its cause named, before any run is launched.
- Activity shows which workspace holds the writer and which Tasks are waiting.

### Fixed

- A workspace that already has a Host can be reopened when its folder also holds other files.

### Known limits

- Native daily runs did not complete on either host for this release. The daily path was verified by the replay run on the release candidate (120 listings, one host): its first-use, daily, exact-retry and second-daily legs were all recorded and admitted.
- On Windows, a model installation can stop with a PermissionError after its download finishes. Running the same command continues the installation; the downloaded files are kept.

## 0.2.4

0.2.4 makes the daily research workflow smoother and its results easier to read.

### Changed

- Agent-facing reads offer a bounded summary and a pointer to the complete saved answer;
  use `--output` when the complete record is needed.
- A Goal completion template fills recorded facts and references; the agent supplies its
  judgment before submitting the request.
- A detached local Host can be reused by a matching session. It remains available while
  work is owed and shuts down after the configured idle period; startup still requires
  an authenticated ready Host. On supported desktop hosts the agent can use a terminal
  panel before asking the person to run a startup command.
- Invalid research plans offer their named recovery controls. A cancelled membership
  update retains the information needed to restore its own change.

### Fixed

- Continuing an Evidence review can follow its existing preparation when the publication,
  scope and resources still match, avoiding duplicate coverage work.
- If a reply is lost after an analyst response has been recorded, the agent can resend the
  same keyed answer and receive the recorded outcome without creating another Task.
- Analyst submissions can proceed while a long Task runs; when admission is busy, the Host
  can return a retryable busy response.
- For Windows Codex evaluations, each run requests its own workspace-writing sandbox.
- On Windows, Codex setup offers a workspace-specific Host start when its sandbox cannot
  write the project configuration. Generated PowerShell commands pipe quoted JSON as
  BOM-free UTF-8 so the request keeps its intended content.
- In that sandbox recovery route, configure offers a complete command for the default
  workspace when none exists; otherwise it offers the existing workspace paths for a choice.
- First-use setup keeps its temporary files in the project and offers the delegated network
  action separately from the daily network question.
- Concurrent readers share an in-progress verification of the same saved review update.
  If an authenticated, keyed review answer cannot enter a busy workspace within its bound,
  the response says it was not filed and explains when to resend it.
- On Windows, the Host avoids repeating a processor query while Tasks run. Codex guidance
  uses an available specialist role or opens a fresh configured-project session if it is
  unavailable; if the role is still missing, the agent stops and reports it.
- The Workbench names a stalled review in English and Chinese and gives Chinese recovery
  guidance when a saved Alpha record does not match its requested identity.

### Deprecated

- `view:full` full stdout is deprecated (`read.legacy_full_deprecated`); use `--view summary --output PATH` for bounded display and the complete saved answer. Full stdout remains available; earliest removal is 0.3.0.

## 0.1.0

Date: 2026-10-08

The `0.1.0` first release is a local equity research workstation for a person and a Claude Code or Codex agent. Factor evidence and curation lead to Alpha; Risk runs on the same input. Portfolio consumes Alpha and only uses Risk when its allocation reads it. Evidence and the CRO review the exact book and retain coverage gaps. A report-only Risk association does not mean weights used a Risk model.

### Included capabilities

The maintained CLI and Local Web reach the same calculation, permission, Task and publication owners. Local Web includes Chinese; `--lang zh` selects available Chinese CLI detail with English fallback. Editable declarations go through installed schemas. Answers record outcomes, refusals and continuations; saved reads retain their full selection, `--wait` follows named Task state, and Portfolio position metrics may include units. See [CLI](cli.md).

Native role cards and the research Skill let external agents interpret product evidence. Goals bind work to agent sessions; the product checks submissions against recorded Tasks and references but does not certify an agent's interpretation. Default research and Team need no product hooks. Team separates public messages, product receipts, sealed outputs, usage and optional native observations. See [Agents](agents.md).

Formula features have a bounded language, explicit preprocessing and separate plan, build, trial and review. A person can activate only an eligible daily definition. Sector-return leaves remain research-only until daily inputs are admitted. Alpha models have a contract check and copy-based sandbox before person-only activation; a passed sandbox is not qualification. See [Formula factors](formula-factors.md) and [Extending](extending.md).

Data updates preserve earlier inputs; issues expose evidence and permitted choices. Backup stores held state; restore targets a new directory and identifies values, inputs or packages that need rebuilding, recapture or installation. Native usage reading keeps whitelisted facts and drops conversation content; `--usage off` controls that reader, while the CLI launch counter remains separate. See [Data and care](data-and-care.md) and [Privacy](privacy.md).

Readbacks carry temporal statements for evaluated window, earlier input history, T0 membership backfill, survivorship, Sector treatment and price basis. A later observation does not rewrite a published session. Research publication does not establish future returns or an operating trading service. See [Temporal statements](temporal-statements.md).

### Platform and terms

Windows is verified for this source-checkout release; macOS and Linux are unverified. On 2026-09-30 at checkout `c109a7bc`, an empty-workspace preparation through its data decision took 407.1 seconds and 3.99 GB peak memory, using eight logical processors on four P-cores. The machine was Windows 11 Pro, Intel Core i9-13900K (24 cores, 32 logical processors) and 128 GB memory; a comparison ran concurrently on disjoint cores. This observation is neither a hardware minimum nor a runtime guarantee. This is a historical preparation observation for this version; current workload context is in the [0.2.3 notes](#023).

Xinglin Li created AlphaLattice alone and made this release. It is Apache-2.0; [NOTICE](https://github.com/xinglin-li/alphalattice/blob/main/NOTICE) lists included third-party material and separately installed software/model licenses. The release takes no outside contributions; see the [contributing note](https://github.com/xinglin-li/alphalattice/blob/main/CONTRIBUTING.md).

## 0.1.1

The seven shipped Codex specialist role cards run at `high` reasoning effort instead of `xhigh`:
in the agent evaluation, `high` completed the same tasks faster. A project configured from 0.1.0
keeps its copied cards; set `model_reasoning_effort` in its `.codex/agents/` files to choose.

## 0.1.2

**Data**

- A membership update stopped part-way resumes from its approved change and names the failed source.

**Agents**

- Research needs no product hooks or hook trust prompts. Observation needs no poller; usage is read at Goal and answer moments, with a person-only switch in Settings.
- Claude specialists use the `sonnet` alias at medium effort. On Bedrock, Vertex or Foundry, pin the alias with `ANTHROPIC_DEFAULT_SONNET_MODEL`.
- A project configured from 0.1.1 keeps its copied cards, just as the 0.1.1 note describes for earlier projects.
- Guides clarify first-use authority and recovery.

**Workbench**

- Review links open the named review; reading a document from a confirmation keeps that confirmation.
- Request statuses show in words, installed strategies are visible, and unreadable Tasks are named.
- Activation offers show the reviewed book's last holdings.

**Speed**

- Daily preparation and forward updates reuse verified inputs. Goal reads and cold training are faster; Task details show stage timing.

**Other**

- Saved answers can be read offline by section; CI verifies source checkouts and the installed wheel.
- A holding with an earlier finding or open issue stays in the CRO dossier when its new filing cannot be read; it remains unreviewed.

## 0.1.3

**Agents and Workbench**

- Sessions bind automatically on their first workspace command; research opens a Goal automatically. The installing agent continues in the same session.
- Only decisions outside the agent's authority wait for you; stopped steps keep their way on. Local Web follows the session's Goal and opens its progress, results and decisions.
- During the first use, the agent decides its own preparation's data issues under the first-use delegation, and the Data page shows what it is deciding.
- Answers carry the next step's fields. The agent can wait in one call instead of sending repeated status commands.
- Installing a research strategy no longer needs a Host restart: the running Host serves the new package at once.
- One call prepares an installed strategy's book and its review bundles; Evidence and the CRO still supply their judgments.
- Open result appears only where a Task's result has its own page; a preparation's opens the Data page.

**Data**

- A daily update that crosses an index membership change and stops part-way now resumes through its own update cycle, including one an earlier release left stopped. A departing member whose source ends before the update's session is recorded as a disclosed missing tail; a member that stays keeps the stop, with the listing, its last bar and the session named.
- A preparation whose data does not yet reach its target session stops at the data stage with the counts and the latest common bar, and resumes the same Task once the source catches up.

**Speed and Risk**

- The first use trains the light lifecycle by default, one seed of each model vintage; the full lifecycle stays available by name.
- Recorded Windows runs with a four-core execution budget reduced an Alpha lifecycle replay from 718 to about 170 seconds. Preparing training history took 8.3 seconds instead of 98 for one component, and 3.5 instead of 82 for another.
- A warm daily update, measured alone, took about 142 seconds (plan 16 s, Task 133 s), with every published value equal to the earlier build's. These are measured runs, not runtime guarantees.
- Risk diagnostics are now computed single-threaded and reproducible across machines; re-run Risk studies made before 0.1.3.

**Contributions and security**

- Contribution and governance policies are available; contributions open once the CLA bot is active. Report vulnerabilities privately through GitHub's Security tab.

## 0.1.4

**Your date, in one sentence**

- The first use runs to the date you name: that date's reviewed positions, their Risk and a delivery report.
- A date whose information is not yet complete is the usual case during the US session. The agent prepares everything now, and the Host finishes the update itself once the data is ready, about two hours after the close. The ready time is given in New York time and in yours.
- A decision only you can make, activation included, is asked in one line and relayed in your words. It never needs a Workbench click. Each relayed yes answers one request, once.
- Answers are checked to tell the truth:
  - a next step the product offers is accepted when sent as offered;
  - a stopped task's answer names its way on and never asks the agent to wait.

**The agent and your machine**

- The agent reads one readiness list with `doctor` and fills what is missing: the product's own dependencies itself, other software after one question to you. A background wake that cannot be delivered is refused up front, and the agent then waits within its turn.
- On Codex, while a goal is active the agent waits inside its turn instead of ending it for a queued wake. In goal mode the Codex app holds queued messages until you press Steer (reported upstream as openai/codex#52705).
- Independent studies and the Evidence install run side by side within the CPU budget. Results are byte-equal to running them one at a time, and Alpha studies still run alone.

**Evidence**

- SEC filings are fetched under your consent with the product's own contact; you are never asked for a personal name or email. Within the default budget of three filings per issuer, the agent proceeds and tells you in one line.
- The Evidence retrieval runtime installs inside the running Host as a task you can follow, cancel and resume. No restart is needed.

**Previews**

These are new and still being proven. 0.2.0 will promote them once they run end to end without a fix.

- **Investment committee.** After a date's positions, the lead agent chairs a committee as portfolio manager, with the Alpha, Risk and CRO specialists. Stances are blind until all are in. Figures are quoted, never typed. The CRO's dissent appears verbatim in the delivery report. The committee changes no number.
- **Your own agent layer.** `.alphalattice/user/` holds your memories, a local guide and additions to the cards and Skills. Releases never overwrite it, and it is backed up before an upgrade. The agent keeps it current and prunes stale or duplicate memories.
- **The Workbench reads as your date.** Home and Portfolio lead with the positions date, the date's Risk and the committee. Activate is a secondary control beside the sentence to tell your agent.

**Known limits**

- The delivery export is English and still shows some raw figures and codes. Words and number formatting follow in 0.1.5.
- The decision schedule is fixed: decided at the official close, entered at the next official open. Other schedules are a recorded feature request.
- Claude specialists use the `haiku` alias at high effort. On Bedrock, Vertex or Foundry, pin the alias with `ANTHROPIC_DEFAULT_HAIKU_MODEL`. A project configured from 0.1.3 keeps its copied cards, as earlier notes describe.

## 0.1.5

**Launch and activation**

- Local Web stays running when your agent launches it from a background shell with no open standard input.
- `alphalattice host stop` waits for the Host's workers to finish before releasing the workspace.
- Measuring a run's process tree visits each process once, so a reused parent id cannot loop it.
- Outside first-use delegation, the agent introduces the selected strategy, asks you once in one line about activation and relays your answer.

**Refusals and recovery**

- An unambiguous command or option typo offers a corrected request that has been checked; it does not run without your agent sending it.
- A missing or invalid selection names its field and offers the read that shows valid values.
- An unknown strategy points to installed strategies; an unknown Task points to the workspace's Task list.
- A preparation plan offers no confirmation when it directs you elsewhere or its inputs have already been published.
- Reading a stopped Task's recovery returns OK with its permitted way on; the read does not turn the stopped Task into a success.
- A message file that cannot be read names the line and column where reading stopped and offers that operation's schema, a few kilobytes rather than the whole catalogue.
- The waits accept `--section`, as their compact answers offer.
- A request refused only because a field was sent empty comes back with the corrected request to send as it stands.

**Committee**

- Each member receives the facts its role judges from, drawn from the sealed records: the signal and why each name is held for Alpha, concentration and risk for Risk, the evidence and the run's process for the CRO, and the change, cost and timing for the portfolio manager. Each fact names its source; a fact no record holds is named as unavailable.
- Members cite facts, components and holdings by alias and type no figure. A typed figure is refused with each figure named and, for a holding's name, the message offered back with its alias.
- Tension points come from the date's exceptions, and an issue card names the held positions it affects.
- Refusals explain their rule and offer a corrected message where its shape can be repaired.
- Resending an unchanged accepted message returns its first admission without spending another turn.
- A wrong update reference points to open committees and offers a corrected request when the member's key identifies one.
- The portfolio manager must rule on every outstanding challenge before giving a verdict.
- A reservation cites the floor's facts it rests on, or their named absence; one without them is refused with its rule.
- The review coverage fact names each part of the book's weight: filings read, checked with nothing filed, and not reached. A review that did not record the split says so.
- When a published review is available, the CRO's material shows its current status and route rather than only the status recorded with the positions.
- The report carries the published review and every position a member still holds, in the member's words with its message id.

**Workbench**

- A date's performance appears above its holdings.
- Forward realized names the session it waits for when no realized session exists yet.
- Team, Sessions lists the specialist sessions each lead started.
- An accepted Evidence Analyst or CRO answer opens in full from its session's record.

**Previews**

- **Investment committee (preview).** Specialists judge a date's research positions and the portfolio manager records their decision; they change no position number.
- **Problem report (preview).** Tell your agent to report a problem in one sentence; it shows you a redacted report and sends it only on your yes.

**For developers**

- [Public scenario forms](https://github.com/xinglin-li/alphalattice/blob/main/src/devtools/evaluation/forms.py) describe starting states, clocks, routes, decisions and forbidden acts.
- The [feedback grader](https://github.com/xinglin-li/alphalattice/blob/main/src/devtools/evaluation/feedback.py) checks an agent's next step against the answer and records which part failed.
- The [committee grader](https://github.com/xinglin-li/alphalattice/blob/main/src/devtools/evaluation/committee.py) checks a closed committee's report against its floor: standing positions, rulings, the review and typed figures.
- [Design principles](design-principles.md) explain the product's choices with examples you can check.

**Measured**

- One recorded run from the first product command to delivery-report export took about 46 minutes on a four-core execution budget without a product repair; this is indicative, not a runtime guarantee.

## 0.1.6

**Reviews by their own members**

- Each Evidence Analyst and the CRO submits its own answer with a key scoped to its review thread. The Host records the issue, any correction and the acceptance as messages on that thread. A closed thread admits only its accepted answer again.
- An accepted Analyst or CRO answer opens in full from the session that led the review, whichever session sent it.

**Sessions**

- A session's participants are the members who spoke in it and the threads that began within its span. Every other thread of the same agent session is summarized in one line with its usage.
- A member's role, its messages and its usage read as one participant.
- Usage is read incrementally, so a session kept open for weeks reads in full. Each thread reads its own usage; a reading still catching up says how far it has read.
- Message ids are unique within a session. Short thread ids lengthen until they are unique on the page, and every message kind is labelled.
- A session takes its title from the question of its goal.
- A reloaded page reads the selected session's own records, so its participants and messages stay whole however much usage other threads record.
- Usage readings are paced by elapsed time, never by the research date, and a reading's progress is kept.
- A reference to a review thread is labelled as one and opens that thread.

**Home**

- Home leads with the date's outcome: its positions, review, committee verdict and report, each linked to its page. Then the decisions waiting for you, then progress.
- Recent deliveries list each delivery once. "Running" counts only Tasks that are running.
- A stopped Task is closed from Tasks.

**Law books**

- Every law in the product's and the Workbench's law books names its source: a classic principle, a form borrowed from a product or standard, or AlphaLattice's own, with its reason. Law ids and their holders are unchanged.

**For developers**

- The [session grader](https://github.com/xinglin-li/alphalattice/blob/main/src/devtools/evaluation/session.py) checks a session page's participants, ids, kinds, references and title against the records, including after a reload.

## 0.1.7

### Added

- Committee members answer from their own sessions through the same admission used for reviews. Their messages and usage stay joined after a page reload.

### Changed

- The README shows one recorded research run in light and dark themes: historical performance, sector exposure and replay holdings, and the session conversation. The captions distinguish historical weights from the positions discussed; neither is a record of executed trades.

### Deprecated

- None.

### Removed

- `refusal:native_bridge.child_not_a_specialist` was removed in 0.1.6 without an earlier deprecation notice. Usage is read independently of specialist-role verification; the separate verification fact remains.

### Fixed

- Committee member instructions give full executable commands with quoted absolute paths to their message files.
- A refusal after the committee closes explains what is still allowed and offers the report export.

### Previews

- **Data decisions by rule (preview).** During first use, a declared rule retains an isolated verified data move with its caveat or quarantines it recoverably. Past its bound, the rule leaves the decision to your agent. The Data page labels recorded decisions "Decided by rule" and shows an amber row while a decision is waiting. Once the required decisions are complete, the stopped preparation resumes as the same Task, with its earlier work kept.
- **Investment committee (preview).** Members judge research positions and the portfolio manager records their decision; they change no position number. Own-session messages and usage have been checked in a native run, not investment outcomes.

## 0.1.8

### Added

- [Design principles](design-principles.md) now describe one Host door, the loop between program, agent and person, decisions by declared rules and compatibility for interfaces agents have learned.

### Changed

- The README begins with what you can ask your agent to do, explains the workflow and its limits, and shows an earlier worked example. The committee image and example-report link remain reserved for the final 0.2.0 run.
- The light-theme historical performance and holdings images and both Conversation images are sharper, captured at twice their displayed width. The dark performance and holdings images are unchanged.

### Deprecated

- None. The current deprecation list is empty.

### Removed

- No new removal in this release. The compatibility record documents a refusal for a native child not recognized as a specialist, removed in 0.1.6 without an earlier deprecation notice; usage reading is independent of specialist-role verification, which remains separately recorded.

### Fixed

- Home keeps your authored question for the selected result. Automatic session work never supplies that question.
- Session usage progress shows its numbers while a reading catches up and no banner once usage is fully read.
- A reloaded session shows its own product records, even when later activity fills the recent feed.
- A later date's update applies your declared workspace data rule within its bounds, as on the first day. It no longer cycles between recovery and replanning.
- While a data decision is unresolved, the offered next step reads that decision before any replan.
- Deciding a later date's data case leaves an earlier date's committee report and its export exactly as sealed.
- In a source checkout, serving refuses Workbench files older than their sources and names the build command. Installed packages are unaffected.

### Previews

- **Committee decisions (preview).** The committee can decline endorsement without changing research positions. The Risk bundle separately states whether the date's risk was evaluated and whether the historical Risk study applied. Where the portfolio manager made rulings, the report labels the last ruling as its final view; earlier standing views remain readable.
- **Agent compatibility (preview).** Answers name the agent interface version. A deprecated entry stays available while its notice names the replacement and earliest removal release; compatibility checks refuse an undeclared removal or an incompatible typed change.
- **Bundle routing (preview).** A review bundle carries its workspace location. If a binding points elsewhere, the refusal names the conflicting workspaces and offers the exact binding recovery. Member keys and authority checks still apply.

## 0.1.9

### Added

- None.

### Changed

- The guide and research Skill describe how a past date is read. A past date's positions are decided only with information through that date's close, and earlier forward sessions are shown as a causal replay.

### Deprecated

- None.

### Removed

- None.

### Fixed

- A first use for a past date whose information is already available now publishes that date's positions. Previously, preparation could use market data from after the date, and the date's positions could not be published. Prices, Features, outcomes and model fits are now bounded at the date's close. Current sector classifications remain the declared current-universe assumption.
- A date the first use cannot support is refused before any model is fitted, with the nearest supported date or the next request. This covers a date that is not a session, is too far ahead, falls before the data, or lacks enough history.
- Local data that extends past the requested date is refused before it is copied into the workspace.

### Previews

- **Committee agenda (preview).** The committee argues a bounded agenda of its most material points, twelve by default, ranked by affected holding weight. The remaining points are listed below the agenda line, and the portfolio manager may raise one through a reply.

## 0.2.0

0.2.0 is the public launch. One sentence to Claude Code or Codex leads to a dated set of research positions, discussed by an investment committee and written up as a report, and to the same positions kept current day by day. Its acceptance ran on the release tree with no code change during the runs, on Windows: an offline first use, and a first use followed by daily updates, with a Claude Code (Haiku) lead and with a Codex lead that started its own Host inside Codex's default sandbox. A daily update took 15 minutes with the Codex lead and 25 minutes with the Haiku lead, both including the review and the committee, on a machine running other work. Its own update stage took 3 to 7 minutes, down from more than 10. Most of the remaining time is the agents' own review, committee and write-up.

### Added

- Public CI installs AlphaLattice and runs an offline first use on Windows, macOS and Linux.
- A numbered [first-run checklist](getting-started.md) covers the locked environment, the doctor and its repair commands, source and wheel installation, agent configuration, the workspace and the goal a non-agent shell must name. ([#3](https://github.com/xinglin-li/alphalattice/issues/3))
- The [README](https://github.com/xinglin-li/alphalattice/blob/main/README.md#what-you-can-say-to-it) distinguishes first use in a new folder from daily updates in a new session in the same folder, and shows first-use and committee views in the coding app.
- `doctor` names the system libraries a platform needs, with the command that installs them: the OpenMP runtime (`libomp`) on macOS, and `libatomic1` and `libgomp1` on Linux.
- `research-update plan --date <date>` plans a named date's positions on the daily road. Every plan answer states which date's positions it holds, when they are decided and when they are entered.
- A first use pauses for a yes or no on keeping the workspace network on for daily market updates and SEC filings within the default budget: 3 per issuer, 600 documents and 3 GB overall. A yes remains in force until revoked. Each network use is disclosed in its answer and recorded in activity, including scheduled updates.
- A review without Evidence offers its install ready to run: the eight largest issuers by weight, and the next eight after a quiet stop. The preflight offers the same install, and the daily yes admits only that offer.
- Once a date's review is published, `research-update show` offers that date's committee. So does a lead's continue on an earlier bundle refused as stale or ambiguous after a second preparation.
- The first-use report asks whether daily updates should convene the committee. You can decide in the conversation then or later and change the setting the same way. The question never holds the first use open: its goal can be completed while the choice is unanswered. Until enabled, later updates get the portfolio manager's view on the reviewed positions, with the committee offered.
- The doctor and first-use startup share the command and retrieval-environment checks, using the command a fresh shell can reach. The doctor also names a missing Workbench build and its repair; installed dependencies no longer appear to await a decision. ([#2](https://github.com/xinglin-li/alphalattice/issues/2))
- An incomplete goal submission offers its missing evidence reads to attach and, where the Host can correct it, the corrected submission to send next. Its compact schema shows the reference form, problem fields and the reads each stage admits.
- A completed goal offers the experience-maintenance handoff, with its Goal and Task readbacks, so verified lessons and corrections can be kept in your personal layer.
- Delivery exports appear in the activity log as recorded reads; exporting a report does not open a separate research goal.
- `serve --no-browser --detach` starts the Host as its own process, which outlives the agent's turn. Each session's first answer offers a fresh Workbench link, including when the Host is already running. The agent opens it visibly in Claude Code's or Codex's built-in browser, rather than a separate system browser; a terminal without a built-in browser receives the link instead.
- After the blind stances are revealed, the committee offers each specialist its discussion turn, including a challenge to fill or a pass. The floor settles when all have spoken or passed and no challenge remains unruled, or when its discussion window ends. A silent turn and an unruled challenge are recorded as such; a floor that closes without a portfolio manager's verdict says so.

### Changed

- Committee guidance treats concerns about particular holdings as notes and suggestions to avoid or reduce those holdings. Declining endorsement is reserved for a hard defect affecting the research portfolio as a whole, such as a portfolio-wide data error, a breached Risk bound or missing key evidence. Major negatives below the agenda line remain in the report appendix, and the portfolio manager can raise a below-line point. No position number changes; you decide whether to act. ([#7](https://github.com/xinglin-li/alphalattice/issues/7))
- The worker pool keeps at most eight workers by default, bounded by memory and the CPU budget, and idle workers exit. A worker holds about 0.07 GB of memory instead of about 1.8 GB.
- Introductions name Claude Code first.
- Deadlines and windows a person reads show the Host's local time beside UTC. Research dates stay the session dates the positions belong to.
- A command's `--file` accepts the whole request its own answer saved. A saved goal submission can be sent with the command offered for it, without manually extracting its nested document. ([#1](https://github.com/xinglin-li/alphalattice/issues/1))
- A bundle folder may be new, empty, or hold the same bundle's earlier output, so a step reruns in place after a stop. Any other content is refused with a way on.
- The Evidence install's estimate is labelled as the upper bound of a first, cold download; held sources and packs are reused.
- Evidence intake reads the first three acceptable findings per issuer and names how many it leaves out in the receipt and CRO material. An excerpt cut inside a sentence is visibly marked. ([#9](https://github.com/xinglin-li/alphalattice/issues/9))
- Compact answers begin with status, next action, Task and saved-file receipt fields before nested data. An accepted bundle submission exits successfully even while its review Task is queued. Long client commands report their stage, dated update readbacks include a positions summary, and committee waits name their current standing and who is awaited. ([#5](https://github.com/xinglin-li/alphalattice/issues/5))
- A relayed network permission keeps the person's words, the question, the relaying session, the time and the scope. Network readback and use disclosures carry that origin across sessions; older permissions say which provenance was not recorded. ([#13](https://github.com/xinglin-li/alphalattice/issues/13))
- Update claims are explained as research positions, not trade advice, in answers, the Workbench, review material and reports. Activation dates retain their separate replay disclosure.
- The Sessions page shows each specialist once, with its own usage, joined by the key it ran with. Each message names its recipient by the thread it belongs to.
- Windows is the supported platform. On Linux and macOS, CI checks installation and an offline first use; other use there is not guaranteed.
- The README, the guide and the Workbench use plain words, for example "strategy" where the text said "book". Commands, fields and message kinds keep their names.
- The Workbench names every status it shows in words, in English and Chinese, including the committee's and the review's. Codes stay in the records. A committee member's session reads as its part in that date's committee.
- A date the person names means the same session on every road: the session the positions are entered on, decided with information through the previous close.
- The workspace data rule also decides a daily update's data issues and approves the full-history audit a dividend back-adjustment needs, within its declared bounds, and discloses each decision with the rule that made it. Data cases and full-history audits each have their own bound. A case already decided by the rule keeps its decision while the same evidence would be decided the same way, and a person's later decision always ends it.
- On a later day, Evidence reads only filings that are new since it last read, and reuses sealed selections across a restart.
- On macOS and Linux, capacity reads total and available memory from the operating system, and macOS may use all its processors. Windows is unchanged.
- The automatic storage cap admits a write the disk can hold with its recovery headroom, and grows with free disk. A cap the operator set is unchanged. A short disk is refused by name with a way on, and a research stage stopped by it can be retried.
- A daily update recomputes only what changed. A listing whose history the provider restated rebuilds its own columns alone, and a quiet day reads only the current year. Publishing the day's Panel rereads only the current year, the day's corporate-action audit runs once per batch of listings instead of once per listing, and the receipts it verified are not verified again later in the same update. The first daily update after upgrading from 0.1.x recomputes once in full, its score inputs included. Maintenance progress continues to advance per listing while audits run in batches.
- Under an agent sandbox that protects the project's `.codex` folder (Codex's default), the Host keeps the Session's binding in the workspace's own folder, and every answer says so.
- Each Session keeps its own usage reading. Participants that cannot be verified are shown as a bounded sample with their total count.
- Operational commands such as `host stop` and `cpu-budget set` are recorded but never open or join a research goal. A committee member's request counts toward its committee's goal instead of opening its own.

### Deprecated

- None.

### Removed

- None.

### Fixed

- A committee could stall until its time box when a member stayed silent or a challenge went unseen. Its wait now reports the discussion standing, pending members and closing time; a submitted stance updates the member's status, and a member with an open turn is told to act rather than wait on itself. ([#12](https://github.com/xinglin-li/alphalattice/issues/12))
- Committee refusals explain the alias, target, message-shape and agenda rules, name what the sender may submit, and offer a corrected message where possible. The guide documents every refusal and that `--seen` takes the returned message number. ([#6](https://github.com/xinglin-li/alphalattice/issues/6))
- A committee report with a long message no longer fails to export. A cut is named and points to the full record.
- Committee facts now agree with their own data. A holding kept by its tranche is named as such, score moves come from the previous session, and a coverage total equals its parts.
- On Windows, workers no longer open console windows, and counting tokens no longer downloads an encoding at Host start: the encoding ships in the package.
- A relay of words that say no person gave them is refused.
- A Host that cannot reach Codex from inside an agent's sandbox says so, and the lead waits inside its turn instead of for a wake that cannot arrive.
- A lead could open the Workbench in a hidden browser pane without telling the person. It now opens it visibly in the coding app's built-in browser and tells the person in one line, with the link.
- A daily update asked for a named date reviewed and convened on the next session's positions. It now reviews that date's positions.
- A dividend that a provider added or corrected late, inside the daily window, no longer stops the daily update. A refusal of that check names its listing.
- A past Session's usage no longer disappears from its page after a later Session binds the workspace. One completed usage read no longer prevents another session's pending usage from being read.
- The workspace database waits for a file still held by an instance that is closing, instead of failing.
- Files a workspace publishes now carry the workspace folder's own access, also when the Host runs under another account, as in Codex's Windows sandbox. Before, a published folder kept a private temporary-folder access list that only the Host's account could read.
- A daily update raised the same data issues every day and sent them to the person, and could wait on a provider that was not down. The rule now decides them in line.
- The network control reads the Host's clock. A delegation opened while the workspace runs on a historical date stays open until its end.
- A held data update no longer wakes the Host repeatedly. Taking the hold disarms its wake, a refused package waits for its next attempt, failed wakes back off, and a lost read is answered as a read.
- A stop resolved through its successor chain reads as resolved and leads to its successor.
- A stop explains itself with the same words whatever kind of Task stopped on it.
- An Evidence setup refusal names its reason.
- A review with nothing new filed names its way on instead of stopping without one.
- A link among a row's facts can be pressed where the row itself also opens a page.
- A request that arrived while the Host published its own Evidence install was refused as a configuration change needing a restart. It now passes.
- The same Evidence install sent again after a stop continues the stopped one, which then reads as resolved.
- A first use already past its strategy build named the build as its next step. It now names where it stands. Repeating the same first-use sentence and date from another session reuses the workspace's existing first use.
- A far-past first-use date before the supported history is refused by name before a goal opens, rather than starting an unsupported preparation. A review whose Evidence postdates its positions names that later cutoff.
- A refused request no longer permanently occupies its output path: a retry can replace a saved refusal that admitted no Task, while answers tied to admitted work remain protected. ([#4](https://github.com/xinglin-li/alphalattice/issues/4))
- A cancelled Task reports its stop and keeps verified stages and published results. A replan remains available where supported, but is sent only if the person or the lead that cancelled the work wants to continue.
- A goal's claimed outcome must agree with its criterion answers. A contradiction is named and the offered correction uses the outcome those answers support.
- The shipped CRO role can run the committee commands its route needs. Fresh installations use the shipped specialist cards without requiring an optional personal card file. ([#8](https://github.com/xinglin-li/alphalattice/issues/8))
- Setup and selection refusals name the actual cause and the next command: the configured host, an explicit workspace when none is bound, and the strategy id when a package hash was supplied instead. ([#11](https://github.com/xinglin-li/alphalattice/issues/11))
- Review materials name the installed strategy, count held issuers once and show route gaps separately from recorded reading coverage. ([#10](https://github.com/xinglin-li/alphalattice/issues/10))
- Exits have their own section apart from current holdings, and the current positions' review no longer treats an exited name as held exposure. ([#14](https://github.com/xinglin-li/alphalattice/issues/14))
- Older review exports omit issuer facts and coverage they did not record; complete dated exports use the owner's cutoff explanation. A replay date without recorded holdings says so.
- A committee message that named a point or holding by its name was refused without a way on. The refusal now offers the same message with aliases.
- A report suggestion listed every holding its member mentioned, including ones the member set apart. It now lists only those suggested.
- Some status words and steps showed as undeclared on the Workbench. Each now has its words, in English and Chinese.

### Previews

- None.

## 0.2.1

0.2.1 reduces repeated history writes, keeps provider corrections visible and improves continuation and recovery. Contributions are open.

### Added

- Contributions are open. Pull requests to `main` need the public checks to pass and the maintainer's review. Your first pull request asks you to sign the [Contributor License Agreement](https://github.com/xinglin-li/alphalattice/blob/main/CLA.md). See [CONTRIBUTING](https://github.com/xinglin-li/alphalattice/blob/main/CONTRIBUTING.md).

### Changed

- Ordinary daily updates preserve earlier history. The Feature Panel uses quarter parts, and a daily update rewrites the open quarter. Frozen observation arrays use shared 21-session blocks, and an ordinary daily update writes the last block.
- A provider's split adjustments are recorded and applied in order instead of rewriting the stored raw history. A forward split by a power of two keeps stored Features. Other ratios recompute cells that move past the declared agreement; Features in Panel spans already being rewritten are rebuilt exactly.
- A dividend payer's resent adjusted history is kept when it differs only within the data rule's declared precision, with unadjusted closes unchanged. The default relative precision is 1e-6. A larger difference, or a corporate action recorded in the same update, still restates the history.
- The Goal and report name every listing whose history is kept, with its largest difference from the provider's history.
- Backups include the record of split adjustments. Upgrade checks against released 0.2.0 verified stored records and matched published values without changing their seals.
- An explicit input capture states its preview-time byte ceiling before confirmation. Unchanged inputs reuse the existing version without a new capture Task; the answer names the version to select.
- `serve --no-browser --detach` answers `STARTED` or `ALREADY_SERVING`, with the workspace and the Host's address. An answer that finds no Host names the workspace it checked.
- Long commands print their Task id and the read that follows it before they block, and, with `--output`, the file they save. A caller cut short sends that read and reaches the same Task instead of sending the command again.
- A publication's claim follows its timing. Positions published before their entry session opens are timely research. A replay, or a publication made after the observations it settles, is post-observed. Neither is trade advice. Publications stored before 0.2.1 keep their claim and read as before. Upgrading recomputes nothing extra on the first daily update; a Lab portfolio update that repeats an identical earlier request plans once afresh.
- A local write that would be refused is refused before a restore, sandbox or bind changes anything.
- More refusals offer their way on, ready to run:
  - a missing agent-project declaration offers its two steps: configure the project for this host, then bind the session from it;
  - an output file that is already taken offers the same command with the next free output path;
  - a committee submission with the wrong fields names them and offers the schema for those fields;
  - a usage error offers the corrected command where the client can make it, and otherwise the command's exact help, never a template with unfilled placeholders;
  - work attributed to a closed goal offers the goal's read and the same operation again;
  - a goal note missing its evidence lists the references already attached and offers the attach and note forms;
  - a committee message whose text names a point below the agenda line lists the points it may name.

**Daily writes.** These count retained-file growth, including backups, rather than cumulative disk I/O. Event figures were measured on a replayed history; different universe sizes and events are separate cases. The upgrade figure with an existing backup store is calculated from measured object inventories.

| Case | Observed writes |
| --- | --- |
| Ordinary day including book publication and review, 120 listings | About 40 MB, including about 1.3 MB of incremental backup. |
| Data and Feature maintenance only, 472 listings, five consecutive sessions | About 207 MB: total first-day growth of about 153 MB, dominated by about 138 MB of database growth, then about 14 MB a day. |
| A day with two dividends | About 57 MB. |
| First daily after upgrading from 0.2.0, preserving the previous backup objects | About 123 MB once, including backup growth, by content-deduplication accounting. An empty backup store made the measured upgrade about 1.25 GB. |
| A 3:1 split | About 130 MB. |
| A split that rounds share volumes, such as 3:2 or 1:2 | About 0.9 GB; the following day was about 45 MB. |

In the release-tree native observation, the first-use workspace occupied about 8.69 GB, with about 10.38 GB across managed installation, workspace, cache and model folders, excluding backup. After the person granted the daily network question, the recovery grew the workspace by about 181 MB, including the first day's database step; its first backup added about 4.26 GB of retained objects once, and later backups add changed objects. The 472-listing walk measured data and Feature maintenance only; book publication, book history, review and their backup growth are additional and unmeasured at that scale. A full-year footprint against the 50 GB ceiling has not been measured. Split-day work, refits and additional explicit captures also add to the footprint.

### Deprecated

- None.

### Removed

- None.

### Fixed

- A daily update rewrote copies of the whole history. In a fresh folder on live data, that was about 2.1 GB a day. It now writes the day's change.
- A daily catch-up could keep a dividend the provider had restated because a cached history response was reused. Each acquisition now fetches fresh history; a normal daily makes no extra requests.
- When a split is reported late for a session already covered by issued positions, the stop names the listing and effective date. Issued positions stay as published; continuing requires a newer reviewed book built from current data.
- Committee materials and update readback no longer fail on a listing with no eligible score. Such listings are excluded from score comparisons and named.
- Sector labels and dated Risk answers no longer stay stale in a running Host after a membership change or a settled correction.
- A backup could fail with a permission error while an SEC campaign held its lock. Runtime lock files are no longer copied, and unreadable sources or backup objects are named with their recovery steps.
- The goal link an agent offered could open a "historical revision" notice while the first use was still running. The link now opens the current revision. A link pinned to an older revision says a newer one exists and links to it.
- A daily request in a new session could start a second first use in a new workspace, and ran a full preparation. Once a project's first use is complete, `serve` on a new workspace and `first-use prepare` refuse a second first use by name. Each names the existing workspace and offers its `research-update plan`. Separate new research, asked for in one line, still runs with `--new-research`.
- A sealed goal showed finished assignments as open. Accepted submissions now read as complete, unanswered work is archived with the goal's seal, and work that is still open says why and what its specialist does next.

### Previews

- None.

### Known limits

- On 2026-10-19, a Windows native first use on the release tree with Codex at extra-high reasoning effort took 74.7 minutes; its committee proceeded with notes. After an interrupted attempt, the person granted the daily network question; an assisted daily recovery then issued positions, published a partial review and sealed its first backup in 35.3 minutes, exceeding the 20-minute daily wall-time budget. Recorded Host work, including the data update, accounted for about 12.6 minutes; the remaining 22.7 minutes included agent turns, tools and waits. The Goal completion route also existed in 0.2.0; smaller readbacks and fewer finishing steps are planned for 0.2.2. This is a declared exception, not a runtime guarantee or a fresh ordinary-day measurement.
- Host memory above the 8 GB budget remains a declared limit carried from 0.2.0. The native first use peaked at 8.37 GB, and the authorized daily recovery peaked at 9.39 GB. A matched 120-listing replay measured 7.878 GB on 0.2.0 and 7.890 GB on 0.2.1. These are sampled peaks across the Host's processes, not the whole computer; this release makes no memory-reduction claim. Per-worker memory limits are planned for 0.2.4.
- On a machine with an empty package cache, first use asks once for permission to download the retrieval packages. Installing locked packages under the first use's network consent is planned for a later release.
- An explicit capture still copies the whole market database, about 1 GB at 472 listings. If the immutable snapshot alias cannot be linked, it can need a second full copy. The preview discloses that ceiling and that other files add bytes. Block-based captures remain future work.
- Outside the spans rewritten after a split that is not a power of two, Panel values derived from kept Features differed from a fresh rebuild by a measured 8.3e-8. Rewritten spans are rebuilt exactly; checking every remaining Panel cell is planned for 0.2.2. Such split days still rewrite whole older parts and are exceptions to the 50 MB ordinary-day write budget.

## 0.2.2

0.2.2 reduces repeated book writes, checks the whole Panel after a split repair and improves setup and recovery. It also removes unused code and consolidates tests that checked the same requirement.

### Added

- [The record is the lever](design-principles.md#19-the-record-is-the-lever) explains how recorded decisions and outcomes let agents investigate recurring problems and propose checked improvements, within the person's scope.

### Changed

- Book publication and history write records in proportion to the day's change, preserving earlier stored parts. Books written with 0.2.1 remain readable, and retrying an unchanged write adds nothing. This removes the repeated book-history writes behind 0.2.1's two-dividend write-budget exception; the release measurements below distinguish daily growth from the initial fill.
- Locked retrieval packages install under the first use's network consent, including on a machine with an empty package cache. The consent covers that installation, so it needs no separate download question.
- Derived caches have declared size bounds. Unused code and duplicate test setup have been removed while retaining the requirements checked.
- Product source contains **357 fewer net lines than 0.2.1**.

**Measured budgets**

The Windows observations below used a four-core execution budget. The public-data first use and its next daily ran with Claude Code and Haiku; the earlier 0.2.1 observation used Codex at extra-high effort. Different agents, dates and workloads prevent treating their elapsed times as a controlled speed comparison. Both new books were reviewed: 92 positions after the first use and 95 after the daily, with 472 supporting listings verified in each component. These are research positions, published as conditional estimates.

| Case and workload | Elapsed time | Host memory peak | Retained storage and daily growth |
| --- | --- | --- | --- |
| Public-data first use, 472 supporting listings per component | 121.8 minutes; 50.75 minutes of recorded Host work | 9.32 GB | 8.70 GB workspace; the first backup had not yet been filled. |
| First daily in that workspace, same support size | 43.6 minutes; 19.65 minutes of recorded Host work | 9.25 GB | 8.88 GB workspace; 180 MB of workspace growth, plus a separate 4.27 GB first backup fill. |
| Daily on released 0.2.1, controlled 120-listing upgrade scenario | 185.9 seconds, Host route and controller | Not established | 41.11 MB workspace growth and 1.24 MB backup growth. |
| First daily after upgrading that workspace to 0.2.2 | 356.8 seconds, Host route and controller | Not established | 40.85 MB workspace growth and 1.34 MB backup growth. |
| Retry of that daily | 208.7 seconds, Host route and controller | Not established | 0.115 MB of operational growth; the book remained exact and backup growth was zero. |
| Second daily after upgrading, 120 listings | 513.6 seconds, Host route and controller | Not established | 7.86 MB workspace growth and 1.43 MB backup growth. |
| Full-system run over five consecutive days | Not run | Not established | Not established. |

MB and GB use decimal units. Daily growth is retained-file growth, with backup objects shown separately; it is not a measurement of physical disk I/O. The 180 MB native daily includes 119 MB of market-database growth. Its new or changed files totaled 1.09 GB in final size, a different measure. The first backup's 4.27 GB is a one-time fill, rather than a routine daily increment. The upgrade scenario began with a 4.01 GB workspace and a separate 1.13 GB backup fill; its timings include the controller and no agent turns.

Memory peaks are sampled private commit for identified Host processes, with ownership checked against the listening Host. Unidentified transient processes are excluded. Recorded Host time combines request and retained Task-stage intervals without counting overlaps twice. It includes validation and locking waits, omits unrecorded work and is a lower bound, rather than CPU time. One first-use experiment was interrupted when the agent's background hosting command reached its time limit, then resumed as the same Task. No operator intervention or numerical rerun was used to improve the reported figures.

**Controlled first-use comparison.** The first-use release criterion uses the same generated 120-listing workspace, attached references, fixed clock and Goal submission across fresh Hosts. Peak Host private commit was 1.170 GiB on 0.2.1 and 1.175 GiB on the 0.2.2 candidate, an increase of 0.41%, within the 5% bound. Each submission completed. This isolates source changes under one locked environment; the driver, client and child processes are excluded. It measures reference verification, not the whole first-use peak. No valid preparation-peak comparison was obtained. The separate native observations of 9.32 GB and 0.2.1's 8.37 GB used different leads and have no matched earlier peak stage, so their difference is not attributed to this release's code.

The upgrade checks reopened a workspace made by released 0.2.1, continued on 0.2.2 and retained equal published values. The managed first-use footprint was at least 9.88 GB, excluding semantic-model aliases; a complete installation footprint and a full-year footprint against the 50 GB ceiling remain unmeasured. The native browser comparison was not established; deterministic Workbench checks passed.

### Deprecated

- None.

### Removed

- None.

### Fixed

- Every Panel cell is checked after a split repair, including cells outside the rewritten spans. This closes the measured 8.3e-8 difference from a fresh rebuild recorded in 0.2.1.
- Readiness advice offers commands that parse against the command grammar, in English and Chinese.
- A failed read no longer leaves a stale cached result for the next attempt. Retrying reads the input afresh.
- A missing stored portfolio observation is reported as missing even when the storage error supplies no detail.

### Previews

- None.

### Known limits

- The native daily took 43.6 minutes against the 20-minute budget, with 19.65 minutes of recorded Host work. The smaller readbacks and fewer finishing steps promised in 0.2.1 for 0.2.2 have moved to 0.2.4. No wall-time improvement is claimed here.
- Host memory remains above the 8 GB budget: 9.32 GB in the native first use and 9.25 GB in its daily. Memory limits and controls are planned for 0.2.6. The controlled first-use comparison above does not remove this absolute limit.
- The first daily after a first use grew the workspace by 180 MB against the 50 MB ordinary-day budget, with its initial backup fill counted separately. The two upgrade dailies grew their workspaces by about 41 MB and 8 MB. Reducing the first daily's excess is planned for 0.2.7.
- The full-system five-day storage scenario was not run. It is planned for 0.2.5's replay checks; no annual projection substitutes for it.
- An explicit input capture still copies the whole market database, about 1 GB at 472 listings in the 0.2.1 measurement, and may need a second full copy when the immutable snapshot alias cannot be linked. Captures that store changed chunks are planned for 0.2.10.
- Split days can still rewrite whole older parts and exceed the 50 MB ordinary-day write budget, even though every Panel cell is now checked. Reducing these writes is considered for 0.2.10 if replay measurements justify it. A full-year footprint against the 50 GB ceiling remains unmeasured.
- Browser parity in the native run remains unproven. The passing deterministic Workbench cases do not establish that separate result.

## 0.2.3

0.2.3 gives network-permission questions stable codes, checks new English and Chinese messages together, and exposes the recorded stages of a Goal. Detached startup also checks that the local Host can continue after the launching session ends.

### Added

- Network-permission questions carry a stable code alongside their English and Chinese words, scope and permitted continuation. The activity record links the question and its answer. A reply code must belong to the operation it answers; existing uncoded replies remain supported.
- A Goal's time profile reports recorded requests and Task stages, overlap, stage and cache provenance, and gaps in coverage. Missing observations stay marked as unobserved. Unattributed elapsed time is not reported as agent time, and an incomplete record does not establish a critical path.
- Replay inputs record their source, dates, clock and workspace preparation. Checks can distinguish a cold preparation from copying an existing prepared workspace; these records are diagnostic evidence, not a completed performance baseline.

### Changed

- New interface messages use stable names and named arguments in one English and Chinese catalog. Checks reject missing translations, duplicate names, conflicting aliases and mismatched arguments. Existing sentence-keyed translations remain available while their owners migrate them; new entries cannot increase that legacy inventory.
- Scripted evaluation answers use the Host's recorded question code and provenance instead of matching question wording. A transcript that merely repeats a question cannot authorize a reply.
- The public-source scanner recognizes registered product identifiers in their declared output locations while retaining the frozen limits on development labels.

**Measured observations**

The Windows run used a four-core execution budget and Codex with GPT-6 Luna. The first use reached a completed Goal. Of its 14 native agent sessions, ten used high effort and four used extra-high effort with inherited parent context and no assigned role card. Committee-role fidelity was therefore not established. These are mixed-effort observations, not a controlled benchmark for GPT-6 Luna at high effort or a controlled comparison with 0.2.2.

| Case and workload | Observed elapsed time | Largest observed Host memory |
| --- | --- | --- |
| Public-data first use for the 2026-10-21 session | 7,097.5 seconds, including a recorded pause during measurement | 8.66 GB |
| Next daily in that workspace, for the 2026-10-22 session | 464.2 seconds before the measurement deadline; the Goal remained open | 9.39 GB |

Host memory is sampled private committed memory; it excludes the agent's own process. Some stage observations were missing or had unmatched clocks, so the run does not establish a complete split between Host and agent time. A separate upgrade check retained equal values across all eight phases.

The incomplete daily increased retained workspace files by 144.27 MB net. New or changed files totaled 1.05 GB; that is not a measurement of physical disk I/O. This run did not establish backup growth. MB and GB use decimal units, and the incomplete daily establishes neither its final elapsed time nor its final memory or storage footprint.

### Deprecated

- None.

### Removed

- None.

### Fixed

- Reading published positions reuses each sealed input's verification throughout one request, including the associated portfolio review. This correction is carried forward from 0.2.2.
- On Claude Code, the first start asks you once to run the offered command in your own terminal; Codex detaches the local Host on its own. This startup step is separate from the network-permission question. Detached startup reports success only after the Host is ready and has escaped a launching process group that would otherwise end its work.
- Goal profiles align recorded intervals across Host restarts using their recorded clocks. Missing or inconsistent clock mappings remain explicit coverage gaps.

### Previews

- None.

### Known limits

- Host memory remains above the 8 GB budget: 8.66 GB in the first use and at least 9.39 GB in the incomplete daily. Memory limits and controls are planned for 0.2.6.
- The 20-minute daily wall-time budget remains unproven by this run: the daily was still open when its measurement deadline arrived after 464.2 seconds. Smaller readbacks and fewer finishing steps remain planned for 0.2.4.
- The incomplete first daily after a first use grew the workspace by 144.27 MB at the measurement deadline, exceeding the 50 MB ordinary-day budget. The five-day scenario ran before 0.2.8 shipped: five consecutive daily updates through the Host, each after the first growing the workspace within the ordinary-day budget scaled to its data.
- An update with no end date, including an activation's first update or an undated daily update, can be refused when it resumes if its data step re-admitted quarantined candidates before waiting: that step changed the update's own inputs. The answer offers to cancel the update and plan it again; this route completes the update. A fix is planned for 0.2.4. The same limit applies to 0.2.2.
- The other limits recorded in [0.2.2](#022), including explicit input captures, split-day writes and unproven native browser parity, still apply. Idle shutdown and authenticated reuse of an existing local Host are also later work.
