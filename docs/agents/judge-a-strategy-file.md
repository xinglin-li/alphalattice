# Judge a strategy file

## Write each version, check it and judge it

**Picking stocks by a rule is a strategy, not a signal.** Does buying some of a list beat holding
all of it (the past year's winners, the calmest companies, "try eight versions")? Answer with
strategy files, never with a Factor study, which ranks names and measures no portfolio.

Open one research goal for the question, with `required_stages: [ALPHA]`, the stage its tries are
cited under. Hand over the question as the person typed it with `--sentence`: at `goal open`, or
with no goal open at the first `strategy judge` or `study plan`.

Each version is a file of its own with one thing changed:
`alphalattice strategy new my-idea --like momentum`, edit the file,
`alphalattice strategy check my-idea`, then `alphalattice strategy judge my-idea` with `--idea`,
`--label` and `--chance`; the label is that version's own name, and two versions never share one.
Write the next version from it, `strategy new <name> --like my-idea`: the copy knows the try it was
changed from, and `--change` says the one thing changed, what it is now and what it was before: a
change in another version's words is refused. `--considered` says what you weighed and left out.

Set each file's `universe` when the person names another supported list. Compare a version with its
own list and give its verdict, try count and judged dates with any return you cite.

Judge every version asked for in this same turn, then submit the goal with the conclusion in the
scorecards' own words, what you considered and did not run, and what it taught.

## Judge several values of one idea at once

Several values of one idea are named at once, before the first runs, never one after another:
`strategy judge my-idea --vary HOLD=10,20,40 --vary parts=1,3` (up to thirty, each written as a
file), or `strategy judge one two three`. One Task judges them with the app closed; the same
command gives the table so far, and `in_words` is the sentence to say.

## Make a strategy of a table that scores each name

When a table you kept scores each name a day, as `Ranks` in its column `rise`, write no code for
it: `alphalattice strategy new my-ranks --from-table Ranks --score rise --names 20 --days weekly`
writes the file that holds the highest, and its scorecard says that rule in one sentence.

Check and judge the new file. Before daily use, check that the table has a recipe the Host can run
again. A table taken from a file or script can be judged on its saved rows.

## Hold to the workspace's limits

Read `strategy limits` for workspace limits. Follow `strategy set-limit`'s decision offer when
setting, widening or removing a cap, or resuming purchases after a drawdown.
