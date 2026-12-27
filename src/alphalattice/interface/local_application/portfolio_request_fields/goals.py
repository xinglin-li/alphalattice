"""Goal and committee request fields and their public descriptions."""

from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BeforeValidator, ConfigDict, Field
from pydantic_core import PydanticCustomError

from alphalattice.kernel.identity import BLAKE3_PATTERN

from ..report_lines import kept_lines
from .contracts import RequestFieldModel

_Position = Literal["SUPPORT", "OBJECT", "RESERVE"]
_Positions = Annotated[dict[str, _Position], Field(max_length=32)]


class _PositionRecord(RequestFieldModel):
    model_config = ConfigDict(extra="forbid")
    target: str
    position: _Position


def _positions_by_target(value: object) -> object:
    """Read each listed position once and keep the floor's mapping on the wire."""
    if not isinstance(value, list):
        return value
    positions: dict[str, str] = {}
    for item in value:
        if isinstance(item, dict) and item.keys() == {"target", "position"}:
            target, position = item["target"], item["position"]
        elif isinstance(item, list | tuple) and len(item) == 2:
            target, position = item
        else:
            raise PydanticCustomError(
                "committee_positions_shape",
                "Use a mapping or a list of target-position pairs",
            )
        if not isinstance(target, str) or not isinstance(position, str):
            raise PydanticCustomError(
                "committee_positions_shape", "Use a target alias and a position as text"
            )
        if target in positions and positions[target] != position:
            raise PydanticCustomError(
                "committee_positions_conflict",
                "Positions conflict. Use one position per target in a mapping or list of pairs",
            )
        positions[target] = position
    return positions


class CommitteeMessage(RequestFieldModel):
    """One message a committee member sends to its floor (`committee submit`)."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: Literal["STANCE", "CHALLENGE", "REPLY", "PASS", "RULING", "VERDICT", "PERSON_ANSWER"]
    """STANCE (blind first round), CHALLENGE, REPLY, PASS (a yielded turn); the PM's RULING,
    VERDICT, the person's answer to what the PM handed them (PERSON_ANSWER)."""
    text: str = Field(min_length=1, max_length=4000)
    """Its words; identify holdings and points by their aliases (H3, T2)."""
    targets: tuple[str, ...] = Field(default=(), max_length=16)
    """The tension points (T1), holdings (H3) or messages (M4) it is about."""
    reply_to: str | None = Field(default=None, pattern=r"^M[0-9]{1,4}$")
    """The message it answers, which a REPLY (any message), a RULING (a challenge not yet
    ruled) and a PERSON_ANSWER (an item the PM handed the person) name; no other kind."""
    positions: Annotated[
        _Positions,
        BeforeValidator(
            _positions_by_target,
            json_schema_input_type=_Positions | list[tuple[str, _Position] | _PositionRecord],
        ),
    ] = Field(default_factory=dict)
    """A stance's positions by target, as a mapping or as a list of target-position pairs."""
    lines: Annotated[
        dict[str, str], BeforeValidator(kept_lines, json_schema_input_type=dict[str, str])
    ] = Field(default_factory=dict, exclude_if=lambda value: not value)
    """Optional in a stance: a short line for the person on each holding, by its alias."""
    outcome: (
        Literal["ADOPT", "REJECT", "FOR_THE_PERSON", "PROCEED", "PROCEED_WITH_NOTES", "DECLINE"]
        | None
    ) = None
    """Required of a RULING (ADOPT, REJECT, FOR_THE_PERSON) and the VERDICT (PROCEED,
    PROCEED_WITH_NOTES, DECLINE, FOR_THE_PERSON); other kinds take none. A wrong shape is
    refused with its correction."""


class RequestFields(RequestFieldModel):
    """Goal and committee fields for the operations that admit them."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    goal_id: UUID | None = None
    """The goal, by the id its GOAL_OPEN answered with."""
    goal_hash: str | None = Field(default=None, pattern=BLAKE3_PATTERN)
    """The goal's version as last read; a goal that moved since refuses the change."""
    goal_reference_id: str | None = Field(default=None, min_length=1, max_length=64)
    """The reference ID saved in the exact goal revision; only that reference is verified."""
    goal_declaration: dict[str, Any] | None = None
    """The goal as written: its statement, scope and completion rule (`goal schema`)."""
    goal_reference: dict[str, Any] | None = None
    """What to attach to the goal: a Task, a study, a result or a publication, by reference."""
    goal_statement: dict[str, Any] | None = None
    """A note for the goal's record, written by the agent working for it."""
    goal_submission: dict[str, Any] | None = None
    """The completion document claiming the goal is met, naming its evidence."""
    person_sentence: str | None = Field(default=None, min_length=1, max_length=700)
    """The person's own sentence that asked for the work, as they typed it; never your wording.
    No report, bundle or shared page carries it."""
    from_step: str | None = Field(default=None, pattern=r"^[0-9a-f]{8}-[a-p]$")
    """The open next step this goal takes up, by the name `record show` gives it: the last eight
    characters of that work's id and the step's letter, as in 3f9a21bc-a."""
    change_reason: str | None = None
    """Why the goal changes, kept in its record beside the change."""
    opening_asks: bool | None = Field(default=None, strict=True)
    """true asks for a first use's opening questions to put to the person now; granted once."""
    page_size: int | None = Field(default=None, ge=1, le=50, strict=True)
    """How many whole Goal rows to read with token pagination (25 when only a token is given).
    Use token pagination or history_limit/history_cursor on a request."""
    page_token: str | None = None
    """The Goal listing's next_page_token, sent with the same workspace and selectors."""
    committee_daily_enabled: bool | None = Field(default=None, strict=True)
    """true: each daily update's review convenes the committee; false: the PM's view."""
    agent_session: str | None = Field(default=None, min_length=1, max_length=200)
    """An agent session: a Task listing shows the Tasks it submitted, 50 to a page, and a goal
    listing the goals whose record names it."""
    committee_role: Literal["PM", "ALPHA", "RISK", "CRO"] | None = None
    """The committee member this request speaks or reads for: the PM (the lead), ALPHA, RISK
    or CRO."""
    committee_key: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    """That member's key: a specialist's is in its bundle, the PM's in its own open's answer."""
    committee_message: CommitteeMessage | None = None
    """One committee message, as its YAML or JSON file."""
    committee_seen: int | None = Field(default=None, ge=0, le=9999, strict=True)
    """The last floor message the reader has seen, by its number (M4 is 4)."""
    goal_seen: str | None = Field(default=None, pattern=r"^[0-9a-f]{16}$")
    """The goal's narrative mark as last read; with `wait_seconds` the narrative answers once
    its Tasks, record or revision move on from it."""
