"""Whether this workspace may reach the network, and what decided it.

Network access is a workspace control, typed and visible: ``NETWORK_ACCESS`` reads it and names
what decided it, ``NETWORK_ACCESS_SET`` sets it, and every refusal for want of it can say why.
The operator's ``ALPHALATTICE_NETWORK_DISABLED=1`` forces the process offline (probes and QA
scenes rely on it); nothing else in the environment opens it. A person sets the control in
Settings; ``=0`` opened it before the control had a page and is not read any more.
A first-use goal's agent sets it under the person's delegation (OP19): that setting carries its
delegation and its end (``until``), and reads closed after it with no write. The person's
own setting, theirs or their yes an agent relayed, always wins: a delegation never writes over it.
A question that names companies is the yes to what is public of them, for that call alone
(`NetworkAccess.for_a_question`): it is written nowhere, and the person's own off stands above it.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, Literal

from alphalattice.capabilities.domain_contracts.environment import (
    OFFLINE_SWITCH,
    offline,
    running_held_offline,
)
from alphalattice.capabilities.domain_contracts.runtime_resources import message_entries
from alphalattice.control.workspace_runtime.content_store import replace_shared_file

NETWORK_SWITCH = OFFLINE_SWITCH
CONTROL_PATH = Path("runtime") / "network-access.json"
_SCHEMA = "network-access"
_USE: Final = {
    "PERSON": "AlphaLattice may use the network for this step: you turned it on in this "
    "workspace's settings.",
    "RELAYED_YES": "AlphaLattice may use the network for this step, under your yes for daily "
    "updates; say stop to turn it off.",
    "FIRST_USE_DELEGATION": "AlphaLattice may use the network for this step, under the first "
    "use's delegation, which ends with its goal.",
    "TRYOUT_DELEGATION": message_entries()["tryout.network_use"]["words"]["en"],
    "ASKED": "AlphaLattice used the network for this question alone, for what is public of the "
    "companies it names.",
}
_YES_SCOPE: Final = (
    "this workspace's daily updates, and SEC filings at the default budget, until the person "
    "says stop"
)
"""What the person's relayed daily yes answers, as the first use's daily question asks it."""
_YES_UNRECORDED: Final = (
    "relayed before the Host kept the person's words, the question and the time; ask the person "
    "if they want it confirmed"
)
_DELEGATED_OPEN: Final = (
    "The first use's delegation opened the network for its own steps; it closes when the goal "
    "ends. That does not answer the daily question, which stays open until the person answers "
    "it: ask it in the first use's `ask_now` words and, on their yes, run its offered commands "
    "with their words (`--person-said`, `--asked`)."
)


@dataclass(frozen=True, slots=True)
class NetworkAccess:
    """Effective network permission and the rule that decided it.

    Attributes:
        allowed: Whether a product network read may proceed.
        decided_by: Winning run hold, operator switch, workspace control or closed default.
    """

    allowed: bool
    decided_by: Literal[
        "RUN_HELD_OFFLINE", "OPERATOR_OFFLINE_SWITCH", "WORKSPACE_CONTROL", "DEFAULT", "ASKED"
    ]
    set_by: dict[str, str] | None = None
    """The delegation that set the control and its end, when a person's goal set it."""
    persons: bool = False
    """Whether the person's own setting is the control: theirs, or their yes an agent relayed."""
    delegation_holds: bool = False
    """Whether a first use's delegation holds the control open; the daily question outlives it."""

    def for_a_question(self, declined: Callable[[], bool]) -> NetworkAccess:
        """What decides for one call that names its companies, whose asking is the yes to their
        public data. An offline hold, the person's own setting and a control that does not read
        stand above it, and so does a network question they `declined`, also over a first use's or
        a trial's delegation; a delegation that has ended does not."""
        unread = self.decided_by == "WORKSPACE_CONTROL" and self.set_by is None
        held = self.decided_by in {"RUN_HELD_OFFLINE", "OPERATOR_OFFLINE_SWITCH"}
        if self.persons or unread or held:
            return self
        if declined():
            return replace(self, allowed=False)
        return self if self.allowed else NetworkAccess(True, "ASKED")

    def use(self) -> dict[str, object]:
        """Whose setting lets a step use the network, and the one line said each time it does.

        Returns:
            ``under``, ``words`` and, for a relayed yes, where it came from (``yes``).
        """
        goal = (self.set_by or {}).get("delegation")
        under = (
            "ASKED"
            if self.decided_by == "ASKED"
            else "TRYOUT_DELEGATION"
            if a_trials(goal)
            else "FIRST_USE_DELEGATION"
            if goal
            else "RELAYED_YES"
            if "relayed_by" in (self.set_by or {})
            else "PERSON"
        )
        origin = {"yes": self.set_by} if under == "RELAYED_YES" else {}
        return {"under": under, "words": _USE[under], **origin}

    def body(
        self, *, for_refusal: bool = False, delegation: str | None = None
    ) -> dict[str, object]:
        """Render effective permission and the available typed workspace-control action.

        Args:
            for_refusal: Whether a network-dependent step has actually been refused.
            delegation: Active authority validated by the calling first-use owner.

        Returns:
            Network-access read model; held-offline decisions expose no set request.
        """
        words = {
            "RUN_HELD_OFFLINE": "A research run holds its reads offline while it runs. "
            "Wait for that run to finish; changing the workspace control cannot lift its hold.",
            "OPERATOR_OFFLINE_SWITCH": (
                f"Tell the person in one line that the operator's {NETWORK_SWITCH}=1 "
                "setting keeps network off and blocks network-dependent work."
                if for_refusal
                else f"{NETWORK_SWITCH}=1 keeps this process offline. "
                "Network-dependent steps refuse; steps with already admitted recorded "
                "or captured sources may proceed. Workspace settings cannot lift the switch."
            ),
            "WORKSPACE_CONTROL": (
                "The person turned this workspace's network off, and only they turn it on. SEC "
                "acquisition stops before its next request; a data update already fetching "
                "finishes the stage it is in, and `task cancel <task-id>` stops it now."
                if self.persons and not self.allowed
                else "This workspace's network control decides."
            ),
            "DEFAULT": message_entries()["network_access.off_but_for_a_question"]["words"]["en"],
            "ASKED": _USE["ASKED"],
        }
        # After the person's own setting, their stop included, no delegation is offered.
        delegated = (
            delegation is not None
            and self.decided_by in {"DEFAULT", "WORKSPACE_CONTROL"}
            and not self.persons
        )
        return {
            "status": "NETWORK_ACCESS",
            "network_allowed": self.allowed,
            "decided_by": self.decided_by,
            "detail": (
                words[self.decided_by]
                if self.allowed or not delegated
                else "The five-minute trial's goal delegates the network decision to its agent "
                "until the trial ends."
                if a_trials(delegation)
                else "The first-use goal delegates the network decision to its agent "
                "for the goal's hours."
            ),
            # A refused step is told its way out; a plain read says whom or what it waits for.
            "next_action": (
                "WAIT_FOR_THE_OFFLINE_RUN_TO_FINISH"
                if self.decided_by == "RUN_HELD_OFFLINE"
                else "STOP_AND_TELL_PERSON_NETWORK_IS_HELD_OFFLINE"
                if self.decided_by == "OPERATOR_OFFLINE_SWITCH" and for_refusal
                else "RETRY_THE_REFUSED_STEP"
                if self.allowed and for_refusal
                else "SET_NETWORK_UNDER_THE_TRIALS_DELEGATION"
                if delegated and for_refusal and a_trials(delegation)
                else "SET_NETWORK_UNDER_FIRST_USE_DELEGATION"
                if delegated and for_refusal
                else None
                if self.allowed or delegated or self.decided_by == "OPERATOR_OFFLINE_SWITCH"
                else "ASK_A_PERSON_TO_ALLOW_NETWORK_ACCESS"
            ),
            # Past the person's own stop nothing offers to open it: they say so themselves.
            "next_requests": {
                "set": {
                    "operation": "NETWORK_ACCESS_SET",
                    "network_enabled": not self.allowed,
                }
            }
            if self.decided_by not in {"OPERATOR_OFFLINE_SWITCH", "RUN_HELD_OFFLINE"}
            and (self.allowed or not self.persons)
            else {},
            **({"set_by": self.set_by} if self.set_by else {}),
            **({"delegation": delegation} if delegated else {}),
            **({"daily_question": _DELEGATED_OPEN} if self.delegation_holds else {}),
        }


def a_trials(delegation: str | None) -> bool:
    """Whether a delegation is a five-minute trial's goal, not a first use's."""
    return delegation is not None and delegation.startswith("tryout-goal:")


def _control(workspace: Path, now: datetime) -> tuple[bool | None, dict[str, str] | None, bool]:
    """The control's setting, the delegation that set it, and whether it is the person's own."""
    path = workspace / CONTROL_PATH
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, None, False
    except (OSError, ValueError):
        return False, None, False  # An unreadable control fails closed.
    # Anything but the two mappings the writer writes reads as closed (OP5): a person's
    # (version 1), or a delegation's, open only until its end (version 2, OP19), or the
    # person's yes an agent relayed (version 3, OP23), or their click on a question (version 5).
    keys = {1: {"schema", "version", "network_enabled"}}
    keys[2] = keys[1] | {"delegation", "until"}
    keys[3] = keys[1] | {"relayed_by"}
    keys[4] = keys[3] | {"words", "asked", "at"}
    keys[5] = keys[1] | {"asked", "at"}
    keys[6] = keys[3] | {"words", "at"}  # their stop, which an agent relayed and nobody asked for
    if (
        not isinstance(record, dict)
        or record.get("schema") != _SCHEMA
        or type(record.get("version")) is not int
        or set(record) != keys.get(record["version"])
        or not isinstance(record["network_enabled"], bool)
    ):
        return False, None, False
    if record["version"] == 1:
        return bool(record["network_enabled"]), None, True
    if record["version"] in {3, 4, 5, 6}:
        try:
            return bool(record["network_enabled"]), _yes_origin(record), True
        except ValueError:
            return False, None, False
    try:
        until = datetime.fromisoformat(str(record["until"]))
    except ValueError:
        return False, None, False
    if until.tzinfo is None or not isinstance(record["delegation"], str):
        return False, None, False
    set_by = {"delegation": record["delegation"], "until": until.isoformat()}
    return bool(record["network_enabled"]) and now < until, set_by, False


def _yes_origin(record: Mapping[str, object]) -> dict[str, str]:
    """Where a yes came from; an older record says what it lacks.

    A relayed one: who relayed it, the person's words, the question, when (UTC beside the Host's
    local time) and what it answers. The person's own click: the question and when. Their stop:
    who relayed it, their words and when.
    """
    if record["version"] == 3:
        return {"relayed_by": str(record["relayed_by"]), "origin": _YES_UNRECORDED}
    at = datetime.fromisoformat(str(record["at"]))
    origin = {
        "at": at.isoformat(),
        "at_host_local": at.astimezone().isoformat(timespec="seconds"),
    }
    if record["version"] == 6:
        by, words = str(record["relayed_by"]), str(record["words"])
        return {"relayed_by": by, "words": words, **origin}
    origin = {"asked": str(record["asked"]), **origin}
    if record["version"] == 5:
        return origin
    by, words = str(record["relayed_by"]), str(record["words"])
    return {"relayed_by": by, "words": words, **origin, "scope": _YES_SCOPE}


def persons_setting(workspace: Path, now: datetime) -> tuple[bool, dict[str, str]] | None:
    """The person's own setting, past any offline hold: whether it is on, and the yes it came
    from, if it was one. None where they set nothing."""
    control, set_by, persons = _control(workspace, now)
    return (bool(control), set_by or {}) if persons else None


def persons_stop(workspace: Path | None, now: datetime) -> bool:
    """Whether the person's own setting holds the control off: their stop.

    No delegation lifts it, so its way on is their yes.
    """
    if workspace is None:
        return False
    own = persons_setting(workspace, now)
    return own is not None and not own[0]


def workspace_permits(workspace: Path, now: datetime) -> bool:
    """The workspace's own control alone, apart from the run's and the operator's offline holds:
    on only when set on, so the person's stop and the closed default read False. A receiver on
    this machine's loopback, which is no egress, asks only this."""
    return _control(workspace, now)[0] is True


def network_access(
    workspace: Path | None = None,
    environment: Mapping[str, str] | None = None,
    now: datetime | None = None,
) -> NetworkAccess:
    """What decides network access for ``workspace``, the operator's offline switch first.

    Who set the workspace's control is named whatever decides, a hold or the switch included:
    it is a fact about the control (OP19, U70). A workspace's control is read on the caller's
    clock, the Host's: a delegation's end is the Host's instant, so the machine's never decides.
    """
    if workspace is None:
        control, set_by, persons = None, None, False
    elif now is None:
        raise TypeError("network_access reads a workspace control on the caller's clock: pass now")
    else:
        control, set_by, persons = _control(workspace, now)
    return _effective(control, set_by, persons, environment)


def standing_access(
    workspace: Path,
    *,
    enabled: bool | None,
    now: datetime,
    environment: Mapping[str, str] | None = None,
) -> NetworkAccess | None:
    """What decides network access where the person's own setting already is ``enabled``.

    One read of the control serves the comparison and the answer. The setting is compared past an
    offline hold, which the answer still names. None where the setting differs or is not theirs.
    """
    control, set_by, persons = _control(workspace, now)
    if not persons or control is not enabled:
        return None
    return _effective(control, set_by, persons, environment)


def _effective(
    control: bool | None,
    set_by: dict[str, str] | None,
    persons: bool,
    environment: Mapping[str, str] | None,
) -> NetworkAccess:
    """The access one reading of the control gives under the offline holds."""
    goal = (set_by or {}).get("delegation")
    held = (set_by, persons, bool(control and goal and not a_trials(goal)))
    if running_held_offline():
        return NetworkAccess(False, "RUN_HELD_OFFLINE", *held)
    if offline(environment):
        return NetworkAccess(False, "OPERATOR_OFFLINE_SWITCH", *held)
    if control is not None:
        return NetworkAccess(control, "WORKSPACE_CONTROL", *held)
    return NetworkAccess(False, "DEFAULT")


def set_network_access(
    workspace: Path,
    *,
    enabled: bool,
    delegation: str | None = None,
    until: datetime | None = None,
    relayed: tuple[str, str, str | None] | None = None,
    asked: str | None = None,
    now: datetime,
) -> NetworkAccess:
    """Atomically persist the typed workspace setting and read effective permission.

    Args:
        workspace: Physical workspace root containing the control or writer-lock file.
        enabled: Requested workspace network setting; offline holds still take precedence.
        delegation: The person's delegation that sets it (a first-use goal), with ``until``.
        until: When that delegation's setting ends; after it the control reads closed.
        relayed: The agent session that relayed the person's answer, their words and the question
            asked, None for a stop nobody asked for, kept with the Host's time.
        asked: The question the person's own click answered, kept with the Host's time.
        now: The Host's clock, on which ``until`` was computed and is read back.

    Returns:
        Effective access after applying higher-priority run and operator offline holds; a
        delegation's setting over the person's own is not written, and answers theirs.
    """
    if delegation is not None and _control(workspace, now)[2]:
        return network_access(workspace, now=now)
    record: dict[str, object] = {"schema": _SCHEMA, "version": 1, "network_enabled": enabled}
    if delegation is not None and until is not None:
        record.update(version=2, delegation=delegation, until=until.isoformat())
    elif relayed is not None:
        by, words, question = relayed
        put = {"version": 6} if question is None else {"version": 4, "asked": question}
        record.update(put, relayed_by=by, words=words)
    elif asked is not None:
        record.update(version=5, asked=asked)
    if "asked" in record or "words" in record:
        record["at"] = now.astimezone(UTC).isoformat()
    path = workspace / CONTROL_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_suffix(".json.tmp")
    staged.write_text(json.dumps(record), "utf-8")
    replace_shared_file(staged, path)  # every request reads the control
    return network_access(workspace, now=now)


__all__ = [
    "CONTROL_PATH",
    "NETWORK_SWITCH",
    "NetworkAccess",
    "network_access",
    "persons_setting",
    "persons_stop",
    "set_network_access",
    "standing_access",
]
