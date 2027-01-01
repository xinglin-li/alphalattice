# Research tasks, step by step

How each task is done, with which commands, and what works today.

Choose a research task to see the whole way from the question to the conclusion. Choose a step to see its commands, what it can do today and what is planned.

## Carry out a whole research project

“Do low-volatility stocks earn more over the long run? Work it out for me.” “Is there anything in buying what everybody else is selling? Study it properly.” “Find out whether small companies still beat large ones, and show me the evidence.”

A conclusion with the evidence it rests on, how many ideas were tried, and what remains open.

- Read earlier research on it (`record list`, `experience recall`) → Compare returns by volatility group
- Compare returns by volatility group (`analyze table`) → Test the low-volatility factor
- Test the low-volatility factor (`study run`) → Significant on held-out days?
- Significant on held-out days? (`study show`) → Significant: Test a strategy built on it; Not significant: Record the result and why it failed
- Test a strategy built on it (`strategy new`, `strategy check`, `strategy judge`) → Did the strategy pass?
- Did the strategy pass? (`strategy judge`) → Can be improved: Test improved versions together; Failed: Record the result and why it failed; Passed: Give the conclusion and its evidence
- Test improved versions together (`strategy judge`) → Did the strategy pass?
- Record the result and why it failed (`experience record`) → Go on with the research?
- Go on with the research? → Try another angle: Compare returns by volatility group; End the research: Give the conclusion and its evidence
- Give the conclusion and its evidence (`goal submit`) → Put the strategy to work?
- Put the strategy to work? (`strategy deploy`, `decision answer`) → Approved: Start it and follow it each day; Not now: End
- Start it and follow it each day (`strategy deploy`, `automation set`) → A new question: Compare returns by volatility group; End

## Look up one figure

“What did Costco take in membership fees in its last fiscal year?” “When did Apple last pay a dividend, and how much?” “How many employees does Apple have?”

The figure, the period it covers and where it comes from; or the sentence of the company's own filing that states it.

- Confirm the company and its symbol (`analyze look`) → Look up last quarter's net income
- Look up last quarter's net income (`data ask`) → Is the figure there?
- Is the figure there? (`data ask`) → Yes: Give the figure, its period and source; No: Quote the company's own filings
- Quote the company's own filings (`evidence search`) → Do they say it?
- Do they say it? (`evidence search`) → Yes: Give the figure, its period and source; No: Say what is missing
- Give the figure, its period and source → End
- Say what is missing → End

## Work out a figure

“How much is Apple up this year, and what was its deepest fall?” “What would $10,000 put into Microsoft five years ago be worth now?” “How volatile has Tesla been over the past year?”

The result, the days it covers and how it was worked out.

- Confirm the stock's symbol (`analyze look`) → Get the daily prices
- Get the daily prices (`data fetch`) → Are there enough prices?
- Are there enough prices? (`data show`) → Yes: Work out the total return; Yes: Work out the deepest fall; No: Say which prices are missing
- Work out the total return (`analyze look`) → Give the results and how they were worked out
- Work out the deepest fall (`analyze look`) → Give the results and how they were worked out
- Give the results and how they were worked out → End
- Say which prices are missing → End

## Compare two stocks

“Which held up better since last spring, Costco or Walmart?” “Visa or Mastercard: which gave more to someone who held it for eight years?” “Did Nvidia beat the S&P 500 this year, or was it luck?”

Which did better, by how much, and whether the difference could be chance.

- Confirm both symbols (`analyze look`) → Get the first one's prices; Get the second one's prices
- Get the first one's prices (`data fetch`) → Work out returns on shared trading days
- Get the second one's prices (`data fetch`) → Work out returns on shared trading days
- Work out returns on shared trading days (`analyze compare`) → Test the difference in returns
- Test the difference in returns (`analyze compare`) → Is the difference significant?
- Is the difference significant? (`analyze compare`) → Significant: Give its size and direction; Not significant: Say it is not significant
- Give its size and direction → End
- Say it is not significant → End

## Read company filings

“Which of these firms warn that a port strike could hold up their deliveries? Quote them.” “Who mentioned a labor shortage in their annual reports?” “What does Nvidia's latest filing say about export limits?”

The companies, the sentence each one filed, and the filing it stands in.

- Search the filings (`evidence search`) → Any filings found?
- Any filings found? (`evidence search`) → Found: Read the text of the filings; None: Say that none were found
- Read the text of the filings (`evidence quote`) → Is the evidence enough?
- Is the evidence enough? (`evidence quote`) → Try other words: Search the filings; Enough: List companies, quotes and sources
- List companies, quotes and sources → End
- Say that none were found → End

## Look for a pattern in the market

“Do last month's biggest losers bounce back? Look at the history.” “Do stocks fall after they report earnings?” “Is September really a bad month for stocks?”

What came after, group by group, over which days, and whether chance would explain it.

- Get the list's price history (`data show`) → Group by last month's return
- Group by last month's return (`analyze table`) → Work out each group's next month
- Work out each group's next month (`analyze table`) → Compare the groups' average returns
- Compare the groups' average returns (`analyze table`) → Is there a clear pattern?
- Is there a clear pattern? (`analyze table`) → Not clear: Change the groups or the period; Clear: Give the groups' results and the period; No need to go on: Give the groups' results and the period
- Change the groups or the period → Group by last month's return
- Give the groups' results and the period → End

## Test a factor

“Do firms that keep buying back their shares go on to do better?” “Do cheap stocks beat expensive ones? Test it as a factor.” “Is the momentum factor still working?”

How well the factor ranked the returns that followed, and whether that is significant after every look taken. The large list adds a test inside sectors on held-out days.

- Define the factor and how far ahead (`feature list`) → Get the list's price history
- Get the list's price history (`data show`) → Split fitting days from held-out days
- Split fitting days from held-out days (`study run`) → Test whether it foretells the return
- Test whether it foretells the return (`analyze table`, `study run`) → Correct for the factors tested
- Correct for the factors tested (`study run`) → Still significant?
- Still significant? (`analyze table`, `study show`) → Significant: Give its performance and significance; Not significant: Record the result and the tries
- Record the result and the tries (`experience record`) → Change the factor?
- Change the factor? → Change and retry: Define the factor and how far ahead; End the test: Give its performance and significance
- Give its performance and significance → End

## Rank stocks with a model

“Can a model rank these better than one factor alone?” “Train a ridge regression on the factors and tell me whether its ranking holds up.” “Would gradient boosting pick stocks better than a simple average of the factors?”

How well the model ranked the returns that followed on days it had not learned from, what its highest scores earned above the rest before costs, and whether that is more than luck.

- Choose how it learns (`feature list`) → Write the model file
- Write the model file (`model new`) → Check that it runs
- Check that it runs (`model check`) → Score days it never learned from
- Score days it never learned from (`strategy judge`) → More than luck, by every try?
- More than luck, by every try? (`strategy judge`) → More than luck: Say how well it ranks; Not told from luck: Record the result and the tries
- Record the result and the tries (`experience record`) → Try another way of learning?
- Try another way of learning? → Change and retry: Choose how it learns; End the test: Say how well it ranks
- Say how well it ranks → End

## Test a strategy

“Would the forty steadiest dividend payers, picked again twice a year, have beaten the whole list?” “I read about a strategy that buys on a golden cross. Does it work?” “Would holding the 30 calmest stocks have beaten the index?”

A verdict against holding the whole list after costs, with the number of tries it took.

- Write the strategy file (`strategy new`) → Check it on made-up days
- Check it on made-up days (`strategy check`) → Did the check pass?
- Did the check pass? (`strategy check`) → Fix and retry: Write the strategy file; Passed: Backtest it with trading costs
- Backtest it with trading costs (`strategy judge`) → Compare with holding the whole list
- Compare with holding the whole list (`strategy judge`) → Correct for the number of tries
- Correct for the number of tries (`strategy judge`) → Did the strategy pass?
- Did the strategy pass? (`strategy judge`) → Passed: Record the result and the lessons; Failed: Find out why it failed
- Find out why it failed (`strategy judge`) → Go on improving?
- Go on improving? → Improve; counts as a try: Write the strategy file; Stop improving: Record the result and the lessons
- Record the result and the lessons (`experience record`) → Give the verdict, the comparison and the tries
- Give the verdict, the comparison and the tries → End

## Test many versions of a strategy

“Which mix of number of stocks and trading frequency works better?” “Try this strategy with 10, 20 and 30 stocks.” “Test it weekly and monthly, and tell me whether it matters.”

Every version's result side by side, judged by all the tries made.

- List the versions to test (`strategy new`) → Backtest version one; Backtest version two; Up to thirty
- Backtest version one (`strategy judge`) → Correct for the tries counted so far
- Backtest version two (`strategy judge`) → Correct for the tries counted so far
- Up to thirty (`strategy judge`) → Correct for the tries counted so far
- Correct for the tries counted so far (`strategy judge`) → Did any version pass?
- Did any version pass? (`strategy judge`) → Found: Compare those that passed; None: Say that none passed
- Compare those that passed (`strategy judge`) → Record every version's result
- Say that none passed → Record every version's result
- Record every version's result (`experience record`) → End

## Improve a strategy

“That strategy trades too much. Change it and try again.” “Can you make its worst fall smaller?” “Keep the idea, but hold fewer names.”

The version worth keeping, what was changed, and whether the change is real.

- Read the strategy and its last test (`record show`) → Find what could be better
- Find what could be better (`strategy judge`) → Change one rule only
- Change one rule only (`strategy new`) → Test the old and the new together
- Test the old and the new together (`strategy judge`) → Compare return, turnover and fall
- Compare return, turnover and fall (`strategy judge`) → Record the change and its result
- Record the change and its result (`experience record`) → Go on improving?
- Go on improving? → Go on: Find what could be better; Stop: Give the version kept, and why
- Give the version kept, and why → End

## Get your first positions

“Draw up what to hold on the first trading day of March, and have it challenged.” “What should I hold next Monday?” “Build me a portfolio of US stocks and have it reviewed.”

Positions with their weights for the date, what each review found, and what is yours to decide.

- May it download the data? (`first-use prepare`, `decision answer`) → Allowed: Download the list's price history; Not allowed: End
- Download the list's price history (`first-use prepare`) → Work out the factor scores; Estimate the risk
- Work out the factor scores (`first-use prepare`) → Set the positions and weights
- Estimate the risk (`first-use prepare`) → Set the positions and weights
- Set the positions and weights (`first-use prepare`) → Review each company; Review the risk
- Review each company (`bundle prepare`, `bundle submit`) → Investment committee review
- Review the risk (`bundle prepare`, `bundle submit`) → Investment committee review
- Investment committee review (`committee open`, `committee wait`) → Give the positions and the review
- Give the positions and the review (`portfolio show`) → You decide
- You decide (`decision answer`) → End

## Set a limit on positions

“Never let one company take more than a twelfth of my money.” “Stop buying if the strategy falls more than 15%.” “Lower my single-stock limit to 3%.”

The limits in force and the strategies they cover.

- Settle what the limit covers (`strategy limits`) → Read the limits in force
- Read the limits in force (`strategy limits`) → Which way does it move?
- Which way does it move? → New or higher: Approve a new or higher limit?; Lower: Set the new limit; Unchanged: List the limits in force and what they cover
- Approve a new or higher limit? (`strategy set-limit`, `decision answer`) → Approved: Set the new limit; Declined: List the limits in force and what they cover
- Set the new limit (`strategy set-limit`) → List the limits in force and what they cover
- List the limits in force and what they cover (`strategy limits`) → End

## Run a strategy and follow its positions

“Keep working out what I should hold after each market close.” “Put this strategy to work and tell me what changes each day.” “Is the strategy I run still doing what its test showed?”

The day's positions, what changed and why, and whether anything waits for you.

- Approve starting the strategy? (`strategy deploy`, `decision answer`) → Approved: Start the strategy, in place of another or beside it; Not now: End
- Start the strategy, in place of another or beside it (`strategy deploy`) → Bring in the day's prices
- Bring in the day's prices (`research-update run`, `automation set`) → Work out the target positions
- Work out the target positions (`research-update run`) → Apply the company and sector limits
- Apply the company and sector limits (`strategy limits`) → Still paused?
- Still paused? (`strategy limits`) → Yes: Approve buying again?; No: Has it fallen past the limit?
- Has it fallen past the limit? (`research-update show`) → Yes: Stop buying; No: Review the changes
- Stop buying (`research-update run`) → Approve buying again?
- Approve buying again? (`strategy set-limit`, `decision answer`) → Approved: Start buying again; Stay paused: Review the changes
- Start buying again (`research-update run`) → Review the changes
- Review the changes (`review continue`) → List the day's changes
- List the day's changes (`research-update show`, `portfolio show`) → Next trading day: Bring in the day's prices; Done for now: End

## Find the risk in your positions

“Where is the main risk in what I hold now?” “How much could this portfolio lose in a crash like 2020?” “Am I too heavy in technology?”

What carries the risk, how much could be lost, and what the companies filed about it.

- Read your holdings → Can they be read?
- Can they be read? → Yes: Get the price history of the stocks held; No: Say that the holdings cannot be read
- Get the price history of the stocks held (`data fetch`) → Work out each stock's share of the risk
- Work out each stock's share of the risk (`portfolio risk`) → See where the risk is concentrated
- See where the risk is concentrated (`portfolio risk`) → Search recent filings
- Search recent filings (`evidence search`) → Any filings found?
- Any filings found? (`evidence search`) → Found: Check the text of the filings; None: Give the main risks and the evidence
- Check the text of the filings (`evidence quote`) → Give the main risks and the evidence
- Give the main risks and the evidence → End
- Say that the holdings cannot be read → End

## Go on with earlier research

“Carry on with the study that was cut off on Monday.” “What did we find out about momentum last week?” “Test last month's strategy again with the new days.”

What stands, what was tried and learned, and what is still open.

- Find the earlier research (`record list`) → Is there a record of it?
- Is there a record of it? (`record list`) → Found: Read the question and past results; None: Say that no record was found
- Read the question and past results (`goal take`, `record show`) → Check the tries and the lessons
- Check the tries and the lessons (`experience recall`) → Is a new test needed?
- Is a new test needed? → Yes: Test again on the same terms; No: Say what stands and what is open
- Test again on the same terms (`strategy judge`, `strategy reproduce`) → Say what stands and what is open
- Say what stands and what is open → Record this session's result
- Record this session's result (`experience record`) → End
- Say that no record was found → End

## Keep a standing requirement

“Leave casinos out of everything you do for me.” “From now on, always test against the S&P 500.” “Forget what I said about avoiding banks.”

Your requirements as you said them, which every later research is handed.

- Recognise a standing requirement → New, changed or withdrawn?
- New, changed or withdrawn? (`direction list`) → New: Keep it in your own words; Change: Withdraw it and record it anew; Withdraw: Withdraw it
- Keep it in your own words (`direction keep`) → List the requirements in force
- Withdraw it and record it anew (`direction take-back`, `direction keep`) → List the requirements in force
- Withdraw it (`direction take-back`) → List the requirements in force
- List the requirements in force (`direction list`) → Handed to every later research as it opens
- Handed to every later research as it opens (`goal open`) → End

## Bring in your own data

“I have a file of prices on my computer. Connect it.” “Can it use the data I pay for?” “Add my own list of companies' figures.”

A checked plugin that reads your data, waiting for you to turn it on.

- Describe the data's format and fields (`plugin new`) → Write a plugin that reads it
- Write a plugin that reads it (`plugin new`) → Check it on a sample, offline
- Check it on a sample, offline (`plugin verify`) → Did the check pass?
- Did the check pass? (`plugin verify`) → Failed; fix it: Write a plugin that reads it; Passed: Turn the plugin on?
- Turn the plugin on? → Turn on: Get data from the new source; Not now: End
- Get data from the new source (`data ask`) → End

## Ask for something not supported yet

“What is the latest news on Nvidia?” “What do analysts expect Apple to earn next quarter?” “Show me this morning's prices by the minute.”

A plain answer that it is not supported yet, and what can be done in its place.

- Settle what is asked for → Is it supported today?
- Is it supported today? → Yes: Go to the task that does it; No: Say at once that it is not
- Go to the task that does it → End
- Say at once that it is not → Offer what can be done instead
- Offer what can be done instead → End

## What holds in every task

- No strategy goes to work without your approval of its exact terms.
- Held-out days that have been looked at are never called unseen again.
- Every version tested here is counted, with those the agent says it compared in scripts, and the threshold rises with the count.
- No figure is used before the day it became public.

## What version 0.3.5 changes

- **Tasks** This page begins with version 0.3.5.
- **Commands** Added: `model show`, `search docs`; Changed: `analyze compare`, `analyze look`, `analyze relate`, `data ask`, `data take`, `evidence search`, `goal note`, `model new`, `portfolio risk`, `portfolio-update show`, `preparation plan`, `research-update show`, `schema show`, `strategy check`, `strategy deactivate`, `strategy deploy`, `strategy judge`, `strategy new`, `strategy show`; Removed: `evidence refresh`, `goal schema`, `lookup`, `operation list`, `request`, `review request`, `storage pin`, `storage rebuild`
- **Methods** Added: Histogram gradient boosting, Huber regression, LightGBM with strong penalties, Test of a model on days it never saw, Ridge and elastic net regression, Equal-weight composite of the strongest factors
