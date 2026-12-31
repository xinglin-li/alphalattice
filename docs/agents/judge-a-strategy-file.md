# Judge a strategy file

## Write each version, check it and judge it

**Picking stocks by a rule is a strategy, not a signal.** Does buying some of a list beat holding
all of it (the past year's winners, the calmest companies, "try eight versions")? A strategy file
answers that. A Factor study ranks names and measures no portfolio.

The first `strategy judge` opens the goal, with `--sentence` as the person typed it, so none is
opened by hand; the tries are kept under that goal. A goal you do write is a file; its
`required_stages` stand under `research`.

Each version is a file of its own with one thing changed, so that what it came to tells what that
change did: `alphalattice strategy new my-idea --like momentum`, edit the file,
`alphalattice strategy check my-idea`, then `alphalattice strategy judge my-idea` with `--idea`,
`--label` and `--chance`; the label is that version's own name, and two versions never share one.
Write the next version from it, `strategy new <name> --like my-idea`: the copy knows the try it was
changed from, and `--change` says the one thing changed, what it is now and what it was before: a
change in another version's words is refused. `--considered` says what you weighed and left out.

Set each file's `universe` when the person names another supported list. Compare a version with its
own list and give its verdict, try count and judged dates with any return you cite.

One call takes up to thirty versions, and one Task judges them with the app closed: the same command
gives the table so far, and the whole of it at the end. The goal ends when it is submitted, with the
conclusion in the scorecards' own words, what you considered and did not run, and what it taught.

## Judge several values of one idea at once

Several values of one idea go in one call, so that none is chosen after seeing how another did:
`strategy judge my-idea --vary HOLD=10,20,40 --vary parts=1,3` (up to thirty, each written as a
file), or `strategy judge one two three`. One Task judges them with the app closed; the same
command gives the table so far, and `in_words` is the sentence to say.

## Test what your own code returned

A strategy file holds one name or many, long only, decided once a day. A rule it cannot hold (short,
borrowed, within the day), or one you already ran in Python, is tested by its returns: save the day
and what the account returned that day as a CSV and give its whole path,
`alphalattice strategy check "<dir>/returns.csv"`, with `--tries` for how many versions you
compared. The first of `in_words` says how its lead over SPY stands to what luck gives; the second, for
a rule that sells short, how its own gain does. Neither is a verdict: the comparison holds only for
versions fixed before any was tested.

Of several versions, keep them all in the one file, a column of daily returns for each. The answer
takes the one named with `--kept`, or else the best of them, counts every column that holds numbers
as a try and says what luck alone brings the best of so many. Never simulate that yourself.
`--tries` gives the whole number where more were tried than the file holds. The most ever told of a
file is what counts: give fewer, as 1 for a rule written down before its days began, and the first
sentence adds what that one alone would need.

## Make a strategy of a table that scores each name

When a table you kept scores each name a day, as `Ranks` in its column `rise`, write no code for
it: `alphalattice strategy new my-ranks --from-table Ranks --score rise --names 20 --days weekly`
writes the file that holds the highest, and its scorecard says that rule in one sentence.

The new file is checked and judged like any other. For daily use its table needs a recipe the Host
can run again. A table taken from a file or script can be judged on its saved rows.

## Hold to the workspace's limits

Read `strategy limits` for workspace limits. Follow `strategy set-limit`'s decision offer when
setting, widening or removing a cap, or resuming purchases after a drawdown.
