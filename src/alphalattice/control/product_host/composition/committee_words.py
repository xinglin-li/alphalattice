"""The committee floor's words: its refusals, rules, routes, report phrases and road ends.

Owned by the committee floor (`committee.py`), which reads and re-exports them, so readers
of `committee.MEMBER_COMMANDS` and the like are unchanged; split from it for size, so the
floor's logic and the sentences agents learn from are kept apart.
"""

from __future__ import annotations

from typing import Final

from alphalattice.capabilities.domain_contracts.project_layout import tool_command
from alphalattice.interface.local_application.cli_contract import join, shell
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.kernel.config import agent_app, longest_wait

COMMAND: Final = join(list(tool_command()), shell())
RULE_WORDS: Final = {
    "ROLE": "Only its senders send this kind, each with the key in its own bundle: a STANCE or "
    "REPLY any member, a CHALLENGE or PASS a specialist, a RULING, VERDICT or PERSON_ANSWER the "
    "PM. This sender may send now: {subject}",
    "STANCES": "The floor is in its blind first round, which takes only one STANCE from each "
    f"member; follow `{COMMAND} committee wait` until the stances are revealed.",
    "DEBATE": "The floor is past its stances; it takes challenges, replies, passes, rulings and "
    "the verdict, not a STANCE.",
    "CLOSED": "The floor is closed, by its verdict or its time box, and takes only the PM's "
    "PERSON_ANSWER to an item handed to the person. A specialist sends nothing more and returns "
    "its receipt to its lead; the PM sends the offered `report` request as it stands.",
    "STANCE_IN": "This member's stance is on the floor already, one each; speak again by a "
    "CHALLENGE or REPLY once the stances are revealed.",
    "CAP": "This member has sent its three challenges or replies after its stance; the floor "
    "takes no more from it.",
    "TURN": "A PASS yields this member's one discussion turn: it comes from a member whose stance "
    "is on the floor, before it challenged or replied, and names no target or position; after it "
    "the member sends nothing more.",
    "ONE_PASS": catalog_words()["committee.one_pass.detail"]["en"],
    "TARGET": "A target, position or alias names nothing on the floor; name only the points, "
    f"holdings, messages and facts `aliases` lists (`{COMMAND} committee show` shows them). A "
    "member's role is never a target: answer its message by M alias. A point typed by its kind, "
    "a holding by its name or a role named as a target is offered corrected.",
    "REPLY_TO": catalog_words()["committee.reply_to.detail"]["en"],
    "SHAPE": catalog_words()["committee.shape.detail"]["en"],
    "UNRULED": "A verdict closes the floor, so the PM rules on every challenge first and one "
    "stands unruled; read it, send its ruling in your own words, then the verdict.",
    "MEMBER": "This bundle's member submits from its own session with its key: run the command "
    "under Your route in its bundle's README.md as it stands, which carries `--key` and the key, "
    "and take the Host's corrections yourself. A lead starts the member with its bundle, then "
    "runs this again for its receipt.",
    "KEY": "This key is not this bundle's: a member's key admits only its own bundle's answer, "
    "with the command its route names.",
    "ENDED": "This bundle's answer is accepted and its key has ended; only that answer reads its "
    "receipt again. Return the receipt it gave to your lead.",
    "FACTS": catalog_words()["committee.facts.detail"]["en"],
    "NUMBER": catalog_words()["committee.number.detail"]["en"],
    "LATE": "This member's window has passed: a stance after the blind round's window, or a "
    "turn after the discussion window, is not recorded, and a silent turn counts as passed. "
    "Nothing more is taken from this member; return to your lead what you would have said, so "
    "the lead can carry it to the person.",
    "AGENDA": catalog_words()["committee.agenda.detail"]["en"],
    "LINES": catalog_words()["committee.lines.detail"]["en"],
}
"""Each floor rule's own words, as its refusal says them."""

OTHER_CAUSE_WORDS: Final = {
    rule: catalog_words()[f"committee.{name}.detail"]["en"]
    for rule, name in (("AGENDA", "agenda_key"), ("LINES", "lines_alias"))
}
"""What a rule that refuses for two causes says of the second."""
REPAIR_WORDS: Final = {
    name: catalog_words()[f"committee.repair.{name}"]["en"]
    for name in ("send", "choose", "none", "revise")
}
"""How a SHAPE or REPLY_TO refusal ends: the corrected message to send, the author's own choice,
nothing it can answer, or another rule its text breaks."""

VERDICT_RULE: Final = (
    "not an approval or advice. PROCEED_WITH_NOTES by default, members' reservations carried as "
    "notes; a problem with particular holdings is a note and a suggestion to avoid or reduce them, "
    "never a DECLINE. DECLINE endorsement only for a book-level hard defect (a data error "
    "affecting the book, a breached book Risk bound, or key evidence missing for the book as a "
    "whole), "
    "naming it; FOR_THE_PERSON only for a named decision of the person; PROCEED when nothing "
    "needs noting."
)
"""How the PM chooses its verdict: the committee is a showcase of discussion, never a gate."""

ALIAS_RULE: Final = (
    "Name every target and position by its floor alias: a point (T1), a holding (H3), a message "
    "(M4) or a fact (S2); a member's role (ALPHA, RISK, CRO) is never a target, so answer its "
    "message by M alias. Cite floor figures by alias. A STANCE or REPLY may include other "
    "figures in its prose."
)
MESSAGE_TEMPLATE_RULES: Final = (
    "For a RESERVE, cite a fact alias. Use aliases for figures, with no digits outside aliases."
)
"""How every member and the PM name what they speak of; NUMBER and TARGET refusals hold it."""
BELOW_FINDING: Final = "Below the agenda line, a HIGH Evidence negative on {holdings}"
"""The report's appendix row for a HIGH issue no stance judged, in the CRO's own words."""
TAKE_TURN: Final = (
    "Your one discussion turn is open: take it now, before {at}, when the window closes and "
    "silence counts as a pass. Send the offered challenge with your words, a REPLY, or the offered "
    "pass; never wait again with your turn open."
)
"""The open turn's words, with the discussion window's close."""
TAKE_LATE_TURN: Final = (
    "Your stance missed its window, but your one discussion turn is open: take it now, before "
    "{at}, when the window closes and silence counts as a pass. Send the offered challenge with "
    "your words, or a REPLY; a pass needs a stance, so none is offered. Never wait again with "
    "your turn open."
)
"""The open turn's words for a specialist whose stance missed its window."""
BY_ITS_FILE: Final = (
    "To send the offered `{name}`, write {message} to your message file, then run your route's "
    "submit."
)
"""How a member whose card runs its route alone sends a message the floor offers whole."""
RULE_OWED: Final = (
    "A challenge addressed to you stands unruled: send one offered ruling for each (ADOPT, REJECT "
    "or FOR_THE_PERSON), its words written, now. Inside the discussion window the debate settles "
    "only once you have; past it, the offered verdict closes the floor with it unruled."
)
"""The PM's words while it owes a ruling on a debating floor."""
GIVE_VERDICT: Final = (
    "The debate has settled: give the VERDICT now, one offered outcome with its words written. "
    "It closes the floor."
)
"""The PM's words once the debate has settled and the verdict is its step."""
SEND_STANCE: Final = (
    "Send your STANCE now, with its reason: the round is blind, and its reveal still waits on "
    "these stances: {roles}. " + MESSAGE_TEMPLATE_RULES
)
"""Every member's words, the PM's included, while its own stance is the floor's next step,
naming the stances that can still arrive."""
MEMBER_START: Final = (
    "Prepare the three members' bundles. Use each bundle answer's agent_type in Codex "
    "spawn_agent or as subagent_type in Claude Code Agent. Start them together in their own "
    "sessions. If the named agent is unavailable, report its name and stop at the checkpoint."
)
HOLD_EVERY_SEAT: Final = (
    "Your app starts no helpers, so you hold every seat yourself, one after another. Prepare one "
    "member's bundle, read it whole, judge from it alone and send that seat's STANCE by its own "
    "key before you prepare the next. Wait only once all four stances are in, then take each "
    "seat's one turn by its key."
)
"""The members' start for an app whose one agent does every part (`AgentHost.start_member`)."""
STANCE_THEN_SEATS: Final = (
    "Send your own STANCE first, with its reason (the offered stance): the round is blind, and no "
    "seat's bundle shows another's answer. " + HOLD_EVERY_SEAT + " " + MESSAGE_TEMPLATE_RULES
)
"""The open's words to the PM of such an app."""
_THEN_STANCE: Final = (
    " Right after starting them, before any "
    "wait and before you answer the person, send your own STANCE with its reason (the offered "
    "stance): the round is blind and reveals only once all four stances are in, so the members "
    "wait on yours. " + MESSAGE_TEMPLATE_RULES
)
"""The open's words to the PM after the members' start: why its stance cannot wait."""
WAIT_REVEAL: Final = (
    "The round reveals once {roles} send theirs; no stance of yours is owed, and your wait then "
    "answers with your next step."
)
"""A member's words while the reveal waits on the named stances, its own in or past its
window."""
WAIT_TURNS: Final = (
    "The members move: {roles} take their one discussion turn. Your wait answers when a "
    "challenge needs your ruling or the debate settles."
)
"""The PM's words while the specialists' turns are the floor's next step."""
TURN_IN: Final = (
    "You passed your one discussion turn, and nothing more on this floor is yours: return to "
    "the lead now, without waiting again. The PM follows the floor to its verdict."
)
"""A specialist's words once it passed: it has nothing to add, so its part ends with no wait."""

COMPLETE_FIRST_USE: Final = (
    "The first use's review is published. Complete its goal now: its outcome and each "
    "criterion's answer are yours, taken from the recorded evidence, never the person's, so "
    "send it without asking them."
)
"""What the first use's last answer says while its goal stands open."""

COMPLETE_DATE: Final = (
    "This date's review is published. Complete the Session's open goal now, before your final "
    "message: its outcome and each criterion's answer are yours, taken from the recorded "
    "positions and review, never the person's, so send it without asking them; then give them "
    "the report or the PM's view."
)
"""What a date's last answer says while the Session's goal stands open."""

COMPLETE_HOW: Final = (
    "Its offered goal read writes the completion to fill. Use `goal show` with the goal ID "
    "and name the completion file with `--save-declaration`. Write your judgment, submit it, "
    "and send each attach its answer offers for a reference it lacks."
)
"""How a goal's completion is written, from the read its road's end offers."""

COMPLETE_HERE: Final = (
    "Its completion is offered here whole, its references selected (`next_requests.complete`), "
    "so no goal read comes first: write its `goal_submission` as shown to a file, with your "
    "judgment in its outcome, summary and each criterion's answer. Send it with `goal submit`, "
    "the request's goal ID, its goal hash as `--revision` and the completion path as `--file`. "
    "Shortened IDs and hashes are made whole when sent. Then send each attach its answer "
    "offers for a reference it lacks."
)
"""How a goal's completion is written where its road's end offers it whole."""

COMPLETE_CRITERIA: Final = "Its criteria, each yours to answer from the record: {criteria}."
"""Each criterion the completion answers, by id and text, so no read is needed to learn them."""

NO_PM_STANCE: Final = (
    "The PM gave no stance, so the floor never reached its debate; its time box closed it "
    "without a verdict."
)

SUGGESTIONS: Final = {
    "OBJECT": "Consider avoiding or reducing {holdings}: {member}",
    "SUPPORT": "Could keep or add to {holdings}: {member}",
}
"""The report's lead: a member's standing OBJECT or SUPPORT on holdings, as a suggestion."""
NO_SUGGESTION: Final = "No member suggested avoiding, reducing or adding a holding"
NO_NUMBER: Final = (
    "The committee changed no number; whether to act on its suggestions is the person's decision."
)

MEMBER_COMMANDS: Final = ("committee submit", "committee wait")
"""What a member's own route runs; its card's allowlist names the same (materialize)."""

OPENER_WORDS: Final = (
    "The PM's key and route belong to the session that opened this floor; its wait goes on "
    "there. Read the floor here, or continue in that session."
)
"""Why another session's open names no key, and its way on."""

DAILY_ASK: Final = (
    "Should each daily update also convene the investment committee, about ten more minutes? "
    "Without it, the PM gives its view on the reviewed positions."
)
"""The one question the first use's report asks, word for word, until the person answers it."""
DAILY_WORDS: Final = {
    "ON": "Each daily update's published review convenes the investment committee.",
    "UNANSWERED": "Never answered, so off: a daily update's review gets the PM's view, and the "
    "committee is offered.",
}
DAILY_OFF: Final = "committee.daily.off"
"""The person's daily no, worded from the message catalog."""
DAILY_VIEW: Final = {
    False: "The committee is optional.",
    True: "Daily committee is off and this date has no floor, so its review ends with the PM's "
    "view. The person can ask to convene the committee for this date.",
}
"""Added to the PM's view, by whether the person declined the daily committee."""

CONVENES: Final = {
    "FLOOR": "The committee's floor on these positions is open.",
    "DAILY": "The person has the committee meet on each daily update's published review.",
    "FIRST_USE": "A first use's goal is complete only after its date's committee.",
}
"""Why a date's committee is owed, beside its request: a fact only the product knows."""

DAILY_REPORT: Final = "`report` saves the date's report as a page, for the person."
"""Added to the PM's view of a date with no committee: its report is a page all the same."""

LEAD_PUBLISHED: Final = (
    "Nothing was submitted for this bundle; the date's review is already published, so its "
    "committee is offered."
)
"""A refusal to the lead where the review stands published: the committee, not a new bundle."""
LEAD_REVIEWED: Final = (
    "Nothing was submitted for this bundle; the date's review is already published."
)
"""The same refusal where the review offers no committee, before the review's own words."""

RELAY_WORD: Final = "Relayed by the agent"
PASSED: Final = "{member} passed its discussion turn"
"""A yielded turn, as the report reads it."""

PASSED_SILENT: Final = "{member} passed its discussion turn (silent)"
"""A turn the discussion window closed on silence, as the report reads it."""
UNRULED_ON: Final = "Challenge stood unruled on {targets}"

ROUTE_STANCE: Final = (
    "On the committee's floor you are {role}. Send one STANCE first (the round is blind); "
    "its position on each {point} point (T1, never a question) is about the date's "
    "positions: SUPPORT, they may stand; OBJECT, they should not stand as they are; RESERVE, "
    "this bundle cannot tell, citing by S alias the facts it rests on. A standing OBJECT or "
    "SUPPORT leads the report as a suggestion on the holdings its point is about (turnover is "
    "about none), less any you set apart: give one its own position (H5: RESERVE), or name it "
    "in a sentence on that point with that one position word. You may suggest avoiding, "
    "reducing or adding specific holdings, with reasons from the materials; the person decides."
)
"""A member route's first step, its stance, for its role and the floor's kind of point."""

_SENT: Final = (
    "When you send positions, write `committee_message.positions` as a JSON object keyed by "
    'agenda point, for example `{"H3":"OBJECT","H5":"SUPPORT"}`. Use one position word per '
    "point. The Host renders every number. A message resent as it stands is answered with its "
    "first admission and spends nothing; a refusal names its rule and offers its way back, which "
    "you send as it stands. "
)
_STAYS: Final = (
    "Your position on each point stays in the report verbatim until you change it on that point."
)
ROUTE_SENT: Final = {
    "ALPHA": _SENT + "Name a component by its C alias. " + _STAYS,
    "RISK": _SENT + _STAYS,
    "CRO": _SENT + "A major negative you raise, by an objection you have not changed on its point "
    "or a challenge the PM does not adopt, stays in the report verbatim; your bundle names the "
    "review of this proposal as it stands now.",
}
"""How a member's message is sent and what of it stays, by its role: each read it on its role
card until 0.3.4, so a bundle of before has no such line."""

ROUTE_END: Final = (
    "This route is the bundle's only final action: there is no answer file and nothing for "
    "the lead to submit. Its steps: send your STANCE, wait, then take the turn the wait "
    "offers (TAKE_YOUR_DISCUSSION_TURN: a CHALLENGE or REPLY, or its offered pass). Return "
    "when the floor accepts your turn. The PM follows the floor to its verdict."
)
"""A member route's last step: the route is its only final action."""


def member_start(host: object) -> str:
    """Use the call the PM's app declares to start each seat with its own bundle."""
    if host is None:
        return MEMBER_START
    app = agent_app(host)
    if app.start_member is None:
        return HOLD_EVERY_SEAT
    call = (
        app.start_member.replace('description="Read Analyst bundle"', 'description="<seat title>"')
        .replace('description="{role}"', 'description="<seat title>"')
        .replace("<role and pack>", "<seat title>")
        .replace("{role}", "<agent_type>")
        .replace("<pack assignment>", "<bundle path>")
    )
    return (
        "Prepare the three members' bundles. Start them together, each in its own session by "
        f"`{call}`, with the seat's title, its bundle path and the bundle answer's agent_type. "
        "If the named agent is "
        "unavailable, report its name and stop at the checkpoint."
    )


def opens_with(host: object) -> str:
    """The open's words to the PM: who moves after the open, and its own stance."""
    start = member_start(host)
    return STANCE_THEN_SEATS if start == HOLD_EVERY_SEAT else start + _THEN_STANCE


def floor_wait(host: object) -> tuple[str, str]:
    """The seconds one wait on the floor may take in this app, and its own words for a wait
    where the route's do not already serve it."""
    app = agent_app(host)
    if host is None or app.behavior.first_use_launch_message:
        return "540", ""
    return str(longest_wait(host, 540)), f" {app.follow[0].upper()}{app.follow[1:]}."
