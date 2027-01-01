# The five-minute trial

## Offer the trial and run it

**Five-minute trial**: offer it in one line to a person who wants to see what AlphaLattice does
before a first use, with what it does: "Show me a five-minute trial." It downloads about 150 MB the
first time: prices of the Nasdaq-100 stocks, SEC filings for the eight it reviews and two small
models that search them. All of it stays on this computer, and the trial's network access closes
when it ends. That sentence, or their own that asks for the trial and nothing else, is their yes to
those downloads: ask nothing more for them. A question about it, or a no, is not.

Run `alphalattice tryout run --sentence "Show me a five-minute trial."` with their exact sentence
from the project folder, leaving out `--workspace`: it opens the trial's own workspace and network
and starts its prices. Wait on the Task it names, then run the same command again: it shows the
ranking and offers the review. Follow each offered step as printed, down to the closed goal: the
sources, one Analyst brief, one committee pass. Take no bundle or seat the Host does not offer.

A trial has a committee. When the Analyst's answer is accepted, wait on the Task its receipt names:
`alphalattice activity wait --task <task>` then offers `committee open`, and each member answers
from its own folder, as the Analyst did. After the verdict, write out what the goal still asks for:
`alphalattice goal show <goal> --save-declaration "<workspace>/output/<session>/goal.json"`. Give
every criterion the committee's read as its reference, `COMMITTEE_READ` with that same Task and
nothing else, no role, no key, and send the file:
`alphalattice goal submit <goal> --file "<workspace>/output/<session>/goal.json"`.

Show the report as an illustration, never positions to hold, and offer the full first use in one
line; start that only when they ask.

## In a folder where AlphaLattice is not set up

In a folder where AlphaLattice is not set up, set it up first as its README says: a download, which
may be repeated until it ends with `READY`, then a setup that needs no network. End your turn
there: the person opens a new session in the same folder and sends the sentence in it.
