# Committee refusals and their fixes

Prepare each offered member bundle and start the agent named by its answer's
`agent_type` in Codex `spawn_agent` or as `subagent_type` in Claude Code `Agent`.
Give that agent its own bundle. If the named agent is unavailable, make the
answer's `next_command` call; without one, report its name and stop at the checkpoint. The lead speaks only for the PM.

A refused committee message answers `committee.message_refused:<RULE>` with the rule's words in
`detail`, its `next_action` and, where only the message's shape or a typed name is wrong, the same
message offered as `corrected`: send that as it stands. Otherwise fix the field the rule names and
send again. A member's key is in its own bundle; the PM's is the open's `pm_key`.

Before writing, read the floor with `committee show`. Check every `T<n>` alias in the message text against `agenda.aliases` and `agenda.raised`, including aliases used in a range.

Messages name points (T17), holdings (H3), messages (M4) and facts (S2) by alias. In a STANCE or a
REPLY another figure may stand where the packet or an accepted finding holds it, with its reference;
no other message types a digit outside an alias. `--seen` takes a message's number: the answer's `seen`, so message M7 is `--seen 7`.

| Rule | What was wrong | Corrected example |
|---|---|---|
| ROLE | The kind is not this member's: STANCE and REPLY any member; CHALLENGE and PASS a specialist; RULING, VERDICT and PERSON_ANSWER the PM. Its `may_send` lists what this sender may send now. | A specialist that disagrees sends `kind: CHALLENGE`, never `kind: RULING`; the PM has no turn to pass, so it sends a REPLY, a RULING or the VERDICT. |
| STANCES | The blind round takes only one STANCE from each member. | Send the STANCE; run `committee wait` until the stances are revealed, then challenge or reply. |
| DEBATE | The stances are revealed; a STANCE is no longer taken. | Send `kind: REPLY` with `reply_to: M2` instead. |
| CLOSED | The floor closed by its verdict or its time box. | A specialist sends nothing more and returns its receipt. The PM sends the offered `report` request, or `kind: PERSON_ANSWER` with `reply_to` naming the item handed to the person. |
| LATE | A stance after the blind round's window, or a turn after the discussion window. | Nothing more is taken from this member: return what you would have said to your lead. Take a turn before the answer's `discussion_closes_at`. |
| STANCE_IN | This member's stance is already on the floor. | After the reveal, send `kind: CHALLENGE` or `kind: REPLY` with `reply_to: M3`. |
| CAP | This member has sent its three challenges or replies. | Nothing more: the floor takes no further message from it. |
| TURN | A PASS came after the member spoke, before its stance, or with a target or positions. | `kind: PASS`, `text: Nothing to add.`, with no `targets`, `positions` or `reply_to`. |
| TARGET | A target, position or alias names nothing on the floor, or names a role. | `targets: [M4]`, not `targets: [CRO]`; `positions: {T1: OBJECT}`, not `{"Turnover": OBJECT}`. |
| REPLY_TO | The named message cannot be answered by this kind. | A RULING answers an unruled challenge: `reply_to: M5` where M5 is a CHALLENGE. |
| SHAPE | `reply_to` or `outcome` on a kind that does not take it, or missing where required. | A CHALLENGE drops `reply_to`; a RULING carries `reply_to: M5` and `outcome: ADOPT`; a VERDICT carries `outcome: PROCEED_WITH_NOTES` and no `reply_to`. |
| UNRULED | The verdict came while a challenge stands unruled. | Send the offered `kind: RULING`, `reply_to: M5`, `outcome: REJECT` with your words, then the VERDICT. |
| FACTS | A RESERVE cites none of the floor's facts for this member's questions. The refusal's `fact_aliases` lists them. | `positions: {T2: RESERVE}` with `S3` written in the message's own `text`. |
| NUMBER | A digit typed outside an alias, in a message that is no STANCE or REPLY. | `text: H3 carries the most of T17's risk.`, not `AAPL carries 12% of the risk.` |
| AGENDA | Positions keyed outside the agenda, or by a fact alias; a text naming a below-line point is the author's to revise, and `agenda_points` lists the points it may name. | `positions: {T1: SUPPORT}` or `{H3: OBJECT}`, never `{S2: SUPPORT}`: an S alias is cited in the text. The PM may raise one below-line point through a REPLY's positions. |
| MEMBER | A member's submit came without its key, or from another session. | Run the command under Your route in the bundle's README.md as it stands: it carries `--key` and the key. A lead starts the member with its bundle instead. |
| KEY | The key belongs to another member or bundle. | Use the key in this member's own bundle; the PM's is the open's `pm_key`. |
| ENDED | The member's thread has ended. | Return the receipt it gave to your lead. |

`committee.not_open` names the update without an open floor: run `committee open --update <task>`
on the date's published review. `committee.update_task_unknown` means a member's
`bundle prepare --task` named no update Task the Host holds: name the date's update Task, the
one `committee open --update` used. `committee.daily_setting_human_only` means the daily setting is the
person's. Relay the Host's offered question with
`alphalattice committee daily --enabled true --person-said "Yes, convene it." --question-code committee.daily --question-id <id>`.
Use the offered question ID. Relay only the person's words that answer that question.
If the person has not answered that question, leave it open and ask it again.
Set `--enabled false` to keep it off. The same relay works after first use closes.
To change the setting, run `alphalattice committee ask-daily`, ask the person the
returned question, and relay their new answer with the new question ID.
`person_confirmation.question_answered` refuses a second answer to the old ID.
