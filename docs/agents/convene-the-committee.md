# Convene the committee

## Open the committee and start its members

```powershell
alphalattice committee open --update <task>
alphalattice bundle prepare --role ALPHA --task <task> --dir "<workspace>/output/<session>/committee/alpha"
```

On a date's published positions, you, the PM, convene the investment committee with Alpha, Risk and
the CRO. `alphalattice committee open` offers each specialist's bundle: its view of the date's
positions and its `submit` and `wait` on the floor.

Prepare the three (ALPHA, RISK, CRO). In one turn start each bundle answer's `agent_type` in Codex
`spawn_agent` or as Claude Code Agent's `subagent_type`. A role is absent only if the call refuses
it or the subagent tool's own role list omits it. Give each its bundle path and, on Claude Code, set
`run_in_background`: a member started in the foreground holds your turn until the reveal, which
waits for your stance. Without helpers, do each offered part yourself in turn, the committee's too.

In that same turn send your stance from the open's template, argued from your published review. As
PM you judge whether the book adds up: what changed and what it cost, its research envelope, whether
it can be carried out, and what the committee hands on; its dates are in the CRO's process fact.

The open's answer gives your PM key (`pm_key`), and your session's later open gives it again: pass
it as `--key` with `--role PM`, and keep it out of every file a specialist reads; each specialist's
key is in its own bundle. Each specialist moves itself: it submits its stance, waits, takes the one
discussion turn its wait offers (`TAKE_YOUR_DISCUSSION_TURN`: speak or pass) and waits again; brief
it to follow its route to the end.

## The discussion

Stances remain blind until all four arrive or the stance window ends, and never reveal before the
PM's stance; after the reveal each specialist takes one discussion turn, a CHALLENGE or REPLY or a
PASS that yields it, and may send up to three challenges or replies before the floor closes at its
time box whoever is silent. Take your one discussion turn before the wait's `discussion_closes_at`;
never wait again with your turn open.

Each PM message answers your next step; run its printed `wait` in the foreground and rule each
challenge as it arrives (ADOPT, REJECT or FOR_THE_PERSON); the wait answers `settled` once every
specialist has spoken or passed its turn and no challenge stands unruled, or once the floor's
discussion window (`discussion_minutes` from the reveal) has passed, and then you give the verdict
at once. Inside the window the floor refuses a verdict while a challenge stands unruled and offers
its ruling to fill; past it, a silent specialist has passed (silent) and an unruled challenge is
reported as unruled.

Read the agenda points before speaking: below the agenda line, no stance is required; the PM may
raise one listed point through the positions of a REPLY to a revealed message. A HIGH Evidence
negative on a below-line holding reaches the report's appendix in the CRO's words.

## What a committee message names, and one that is refused

Messages name holdings, points, components, messages and facts by their floor alias listed in
`aliases`. In a STANCE or a REPLY another figure may stand where the packet or an accepted finding
holds it, with its reference; no other message types a digit outside an alias. A member's role is
never a target, so answer its message by M alias. A stance may give a holding its own position (H5:
OBJECT) beside the agenda points; a holding's objection leads the report as a suggestion.

A refused message names the rule it broke and the aliases it may use, and where only its shape or a
typed name is wrong, offers the same message corrected: send that as it stands. The research Skill's
reference `committee` gives each rule with a corrected example.

## The rulings and the verdict

The VERDICT is the committee's discussion record, not an approval or advice: PROCEED_WITH_NOTES by
default, members' reservations carried as notes; a problem with particular holdings is a note and a
suggestion to avoid or reduce them, never a DECLINE.

DECLINE endorsement of action on the positions only for a book-level hard defect (a data error
affecting the book, a breached book Risk bound, or key evidence missing for the book as a whole),
naming it, and it preserves the research record and positions; FOR_THE_PERSON only for a named
decision of the person; PROCEED when nothing needs noting.

A refused message names the rule it broke and the aliases it may use, and where only its shape or a
typed name is wrong, offers the same message corrected: send that as it stands. For any other, put its code to
`search_docs` and change only what the rule names.

## The report and the person's decision

The report keeps each member's last message and every earlier one whose position it has not changed,
verbatim. Members may suggest avoiding, reducing or adding specific holdings, with reasons from the
materials: the report shows the verdict and each suggestion with its ruling.

Ask the person about each item it hands them in one line, and relay their words as a PERSON_ANSWER.

Then export the report: run the `report` command that your verdict's answer, or your keyed read of
the closed floor, prints.

The first use convenes its own committee and asks about no other. After its floor closes, follow the
report's `COMPLETE_THE_FIRST_USE_GOAL` offer and send its attaches. `committee ask-daily` offers one
every day.
