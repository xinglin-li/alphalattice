"""The words an answer that succeeded may say in `next_action`: a closed list, kept here alone.

Such an answer gives no order. A word here is a fact of a thing already begun: what is waited for,
whose yes it lacks, whose turn it is, or the one step the same thing still owes. What may follow
beside that stands in the answer's requests, by name and with what each gives, and the reader
chooses. An answer that did not succeed names its way out in a word of its own, never one of these
alone.
"""

from typing import Final

WAITS: Final = frozenset(
    {
        "READ_ITS_STATUS_AND_WAIT_AGAIN",
        "WAIT_FOR_NEXT_COMPLETED_SESSION",
        "WAIT_FOR_PROTECTED_AUTHORITY",
        "WAIT_FOR_TASK",
        "WAIT_FOR_THE_OFFLINE_RUN_TO_FINISH",
        "WAIT_FOR_THE_REVEAL",
        "WAIT_FOR_THE_TURNS",
    }
)
"""What runs, or has not come yet."""
THEIR_YES: Final = frozenset(
    {
        "ADMIT_SOURCE_ACCESS_THEN_PREVIEW_AGAIN",
        "ASK_A_PERSON_TO_ALLOW_NETWORK_ACCESS",
        "ASK_THE_PERSON_ONCE",
        "ASK_THE_PERSON_THEN_PLUGIN_LIBRARY",
        "ASK_THE_PERSON_THEN_RUN_THE_CONTINUATION",
        "DATA_CHANGE_CONFIRM",
        "DATA_ISSUE_CONFIRM",
        "RELAY_FIRST_USE_ANSWERS",
        "REPAIR_FAILURE_THEN_CONFIRM_RETRY",
        "SELECT_PERMITTED_OPTION",
        "WORKSPACE_PREPARE_CONFIRM",
    }
)
"""What the person has yet to say, or a plan that starts on its confirmation."""
TURNS: Final = frozenset(
    {
        "GIVE_THE_VERDICT",
        "RETURN_THE_RECEIPT_TO_YOUR_LEAD",
        "RULE_THE_CHALLENGES",
        "SEND_YOUR_STANCE",
        "START_THE_MEMBERS_THEN_SEND_YOUR_STANCE",
        "TAKE_YOUR_DISCUSSION_TURN",
        "YOUR_TURN_IS_IN",
    }
)
"""Whose turn it is where several work on one thing and each waits for another."""
OWED: Final = frozenset(
    {
        "CHOOSE_WORKSPACE_THEN_CONFIGURE",
        "COMPLETE_SETUP_THEN_SERVE",
        "COMPLETE_THE_FIRST_USE_GOAL",
        "COMPLETE_THE_GOAL",
        "CONFIGURE_THE_AGENT_PROJECT",
        "CONTINUE_FIRST_USE",
        "DISPATCH_ANALYSTS",
        "DISPATCH_CRO",
        "READ_EACH_BUNDLE_HERE",
        "RESUME_APPROVED_WORK",
        "RESUME_THE_FIRST_USE",
        "SERVE_WORKSPACE_THEN_FIRST_USE",
    }
)
"""The one step a goal, a road or a setup that was begun still owes."""
NEXT_STEPS: Final = WAITS | THEIR_YES | TURNS | OWED
