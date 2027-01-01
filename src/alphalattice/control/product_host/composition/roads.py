"""Registered roads: the Host walks a road's deterministic steps and answers at its checkpoints.

A road is a registered, versioned list of steps (`RoadSpec`): Door operations and the Tasks they
admit, with the judgement and person points between them coded in. The agent approves a road
once and asks with one bounded call (`ROAD_RUN`); the Host walks it on its own thread. A walk asks
each step's owner its own reuse question by issuing the step's request again, so a finished step
answers from what it already did (a same-work join, `REUSED_EXACT`) and only a missing step admits
work; a step whose Task is still running holds the walk on that Task's events, never on a timer.
A walk ends at one answer: JUDGEMENT (briefs for the agent's own sub-agents), PERSON_DECISION,
REFUSED or ENDED; a call whose bound passes first answers STILL_RUNNING and the road goes on.

A road is advanced on the Host's existing owners, never on a pool of its own: on the calling
request's thread, and, when a Task it waits for ends or a place in the queue frees, on the
activity's wake thread from the Task-event hook that already sends the Codex wakes (its start
replay walks every road due). An advance never blocks on a Task: it stops at a running one and
the Task's end continues it. One lock per road orders cancel with each admission and each
answer it writes.

The ledger keeps only what the road decides: `road.approved`, `road.checkpoint`, `road.decided`
and `road.ended`, registered in the Host's log at their first use. A step's outcome stays with the
owner that records it: a checkpoint and an end keep only references to it (folders, answer
files, the result's hash, Task ids), and a held answer is read back from them. The road id is
minted once; a second approval of the same road, version and bound inputs joins the unended road
that has them, under the owner's lock, so two approvals at once are one road.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import cache, partial
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import TYPE_CHECKING, Any, Final, Literal, cast
from uuid import UUID

from alphalattice.capabilities.domain_contracts.project_layout import (
    bundle_workspace_location,
    review_folder_requires_binding,
)
from alphalattice.capabilities.domain_contracts.waits import CEILING
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.session_wakes import RoadWake
from alphalattice.control.task_control.contracts import START_REFUSALS, TaskLifecycle
from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.history import held
from alphalattice.foundation.data_layer.log import uuid7
from alphalattice.foundation.data_layer.project import ROAD_ANSWER_TEXT_VERSION
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    command,
    reflection_offer,
    wake_vendor,
    worded,
)
from alphalattice.interface.local_application.review_evidence import (
    REVIEW_DETAIL,
    analyst_dispatch_invocation,
)
from alphalattice.investment.portfolio_strategy_lab.application.advancement_task import (
    ADVANCEMENT_TASK_KIND,
)
from alphalattice.kernel.config import agent_app
from alphalattice.kernel.execution import EVENTS, EventDeadline
from alphalattice.kernel.files import resolved_path
from alphalattice.protocols.actor_execution.answers import answer_digest
from alphalattice.protocols.actor_execution.bundles import answer_read

if TYPE_CHECKING:
    from typing import Protocol

    from alphalattice.foundation.data_layer.log import HostLog
    from alphalattice.interface.local_application.portfolio_research import OperationCaller
    from alphalattice.protocols.actor_execution.bundles import AgentBundleRecord

    from .operation_route_families import WorkspaceOperationCall

    class _RoadBundleBindings(Protocol):
        """The bundle owner's three reads used by the road ledger."""

        def reopened_directory(
            self,
            directory: str,
            reference: str | None = None,
            *,
            origins: Callable[[], tuple[Path, ...]] | None = None,
        ) -> str:
            """Place an original sealed bundle in the open workspace."""
            ...

        def sealed_directory(self, directory: str) -> str:
            """Read the write-once name for this folder."""
            ...

        def agent_bundle(self, directory: str) -> AgentBundleRecord | None:
            """Read the selected workspace's slot for one bundle."""
            ...

        def bundle_by_reference(self, reference: str) -> AgentBundleRecord | None:
            """Read the sealed record a checkpoint names."""
            ...

        def binds_reopened(self, directory: Path, origin: Path) -> bool:
            """Verify a reopened folder against its named origin."""
            ...


AnswerKind = Literal[
    "JUDGEMENT", "PERSON_DECISION", "REFUSED", "ENDED", "STILL_RUNNING", "CARRIED_FORWARD"
]
StepKind = Literal["task", "read", "judgement", "person", "answers"]
WayOn = Literal[
    "WAIT_FOR_A_PLACE",
    "WAIT_FOR_ANSWER_ADMISSION",
    "WAIT_FOR_THE_GATE",
    "WALK_AGAIN",
    "STOP",
    "END",  # no walk of the road can pass it: the road ends, and holds its subject no longer
]
Mover = Literal["CALLER", "HOST", "NOBODY"]
Owed = Literal["ANSWERS", "RELAY", "NONE"]

_NEXT_MOVER: Final[Mapping[str, tuple[Mover, Owed]]] = {
    "JUDGEMENT": ("CALLER", "ANSWERS"),
    "PERSON_DECISION": ("CALLER", "RELAY"),
    "REFUSED": ("CALLER", "ANSWERS"),
    "STILL_RUNNING": ("HOST", "NONE"),
    "ENDED": ("NOBODY", "NONE"),
}
"""Who moves a road on from each answer, and the step that mover owes before its run. The caller:
after briefs, its readers' answers sent into the road (ANSWERS); at a person's question, their
word relayed (RELAY); after a refusal, the corrected answers its `answers` step awaits, else the
requests its code owes (a blocked install's network allowance, `RoadSpec.owed`) and the run that
walks the refused step again, and once that run meets the same refusal, the remedy the refusal
names (its `next_action`). The Host: a walk or a Task runs, or every answer a held
checkpoint awaits is in for its walk to file. Nobody: the road ended. A road call waits only
where the Host moves next (`next_mover`), and each answer's next requests are the owed step this
table names, then the run (`_next_requests`). A road that ended REFUSED_AT_START is moved by
nobody, and its answer names its caller's way on outside it (`_ended`)."""
_MOVED_BY_ITS_OWN_WAY: Final = frozenset({"BLOCKED", "DEFERRED"})
"""The states of a stopped Task that only the way on its status names moves."""
REFUSED_AT_START: Final = "REFUSED_AT_START"
"""A road's end where a Task it was given was refused at its start for good (`_failed`)."""
REFUSED: Final = "REFUSED"
"""A road's end at a refusal no walk of it can pass (`RoadSpec.way_on`, END)."""
REFUSED_AT_START_DETAIL: Final = (
    "The Task this road was given will never finish: what it was planned against changed before "
    "it could start, or it is a dated update that was cancelled or whose day another one did. The "
    "road has ended here. Review the Task in its place, which `successor` reads; where none is "
    "named, plan the work again with `replan`. A start refusal ends a "
    "Task only where its owner names it permanent: a research update's "
    "research_update.binding_changed. Any other start refusal leaves the Task queued for the "
    "worker's retry."
)
"""The words of that end: why the Task cannot run, the caller's way on, and which start refusals
are permanent."""
_UNKEPT: Final = "road.accepted_answer_unkept"
"""A received answer whose key ended, recorded before the road kept accepted answers, whose
folder no longer holds it and whose owner kept only its digest: refused by name, its way on
the accepted answer written back to its folder."""
FILE_IN_THE_WAY: Final = "road.file_in_the_way"
"""A file in a step's own folder that the step did not write, or that was changed since: refused
by its name until it is moved out, when the same run goes on."""
_STALLED: Final = "road.caller_step_owed"
"""A call naming the checkpoint it holds while the road still waits on that caller's own step:
answered at once with the step, never held for a move only the caller can make."""

_LOG = logging.getLogger(__name__)
_SUBJECT: Final = "road"
_WAIT_SECONDS: Final = 20.0
"""A road call's default bound: one Host read, as a Task's `--wait` read is."""
_TURNS: Final = 16
"""The walks one advance makes: each turn after the first follows a Task already ended or one
owned refusal; past them the road answers REFUSED `road.no_answer`, never a silent stop."""
_HELD: Final = frozenset({"PERSON_DECISION", "JUDGEMENT"})
_CORRECTIONS: Final = "road.answers_need_correction"
"""An `answers` step's owner asked for corrections: the road holds there for the answers
sent again."""
"""Checkpoints that wait on the agent's decision: answered as held until one is recorded."""
_EVENTS: Final[
    Mapping[str, tuple[tuple[str, ...], Literal["none", "optional", "required"], bool]]
] = {
    "road.approved": (("road", "version"), "required", True),
    "road.checkpoint": (("kind", "step"), "optional", False),
    "road.decided": (("checkpoint_seq",), "required", True),
    "road.ended": (("outcome",), "optional", True),
    "road.settled": ((), "none", True),
    "road.answer": (("folder", "digest"), "none", True),
    "road.wake": (("state",), "optional", True),
}
"""Each road event's required attributes, its text and whether it commits at once: an approval,
a decision, an end and an answer received are what no record can rebuild. An answer its thread
accepted carries that answer as its text in its own version (`ROAD_ANSWER_TEXT_VERSION`), which
the log installs at its first use, so a log an earlier Host made takes it beside its textless
rows (`RoadState.accepted`). A wake is recorded only when it is held, and once more when it is
sent or settled, so a Host that stopped in between decides it again."""

READS_ONLY: Final = "session_reads_only"
_SUBMITTER: Final = ("agent_vendor", "agent_session", "goal_id", READS_ONLY)
"""What an inbox entry or an approval keeps of its request's declared sender: references, and
whether its session may only read, never authority."""


def declared_sender() -> dict[str, str]:
    """The current request's declared sender as `_SUBMITTER` references; never the Host's
    delegation, which no road carries."""
    provenance = REQUEST_PROVENANCE.get()
    sent = {} if provenance is None else provenance.subject()
    if provenance is not None and provenance.reads_only:
        sent[READS_ONLY] = "1"
    return {key: sent[key] for key in _SUBMITTER if key in sent}


@dataclass(frozen=True, slots=True)
class RoadStepContext:
    """The road and the Analyst choice recorded for its own question."""

    road_id: str
    analyst_reads: tuple[str, int] | None


ROAD_STEP: Final[ContextVar[RoadStepContext | None]] = ContextVar("road_step", default=None)
"""The road issuing this step, whose person questions need a goal and session."""

FILING: Final[ContextVar[bool]] = ContextVar("road_filing", default=False)
"""Set while a road files its inbox's answers through the owners' own submission: such a submit
is the road's, never received into its inbox again."""


WAITING: Final = "ROAD_WAITING"
"""A step's answer while its Task still runs (`waiting_task_id`): the road stops there and the
Task's end continues it. Never recorded, never an answer to the agent."""


@dataclass(frozen=True, slots=True)
class RoadWalk:
    """One walk's context: the bound inputs, the step answers so far and the issuing chain."""

    inputs: Mapping[str, Any]
    chain: Any
    state: dict[str, Any] = field(default_factory=dict)
    held: Mapping[str, Any] = field(default_factory=dict)
    """The references of the JUDGEMENT checkpoint an `answers` step continues from."""
    inbox: Mapping[str, str] = field(default_factory=dict)
    """Each answer the road received, its folder to its content digest."""
    accepted: Mapping[str, dict[str, Any]] = field(default_factory=dict)
    """Each received answer its thread accepted, by folder, as the road read it then: the one
    filed, whatever the folder holds later (`RoadState.accepted`)."""
    submitters: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    """Each received answer's submitting Session, by folder, as its request declared it."""
    take: Callable[[str], Any] | None = None
    """The owner's read of a late input at the moment a step takes it."""
    filed: dict[str, str] = field(default_factory=dict)
    """Each answer this Host's walks of the road filed, its folder to the digest it filed: kept
    in memory only, so a restarted Host files them again, as its start replay does."""
    kept: dict[str, Any] = field(default_factory=dict)
    """What the road's steps keep from walk to walk (a collection the road chose): as its latest
    checkpoint recorded it, and recorded with each checkpoint this walk answers."""
    last: Mapping[str, Any] = field(default_factory=dict)
    """The references of the road's latest checkpoint, decided or not."""

    def late(self, key: str) -> Any:
        """A late input as the road holds it now, taken: the owner refuses another value until
        the walk's next checkpoint; with no owner, the bound one."""
        return self.inputs.get(key) if self.take is None else self.take(key)


@dataclass(frozen=True, slots=True)
class RoadStep:
    """One registered step: the operations it issues, its kind and the steps it follows.

    `run` returns None to go on, or the walk's final answer, which is `WAITING` while its Task
    runs."""

    name: str
    kind: StepKind
    operations: tuple[str, ...]
    run: Callable[[RoadWalk], dict[str, Any] | None]
    after: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RoadSpec:
    """A registered road: its name, version, inputs, steps and the refusals it answers itself."""

    name: str
    version: int
    inputs: tuple[str, ...]
    required: tuple[str, ...]
    steps: tuple[RoadStep, ...]
    way_on: Mapping[str, WayOn]
    walk: Callable[[Any, Mapping[str, Any], OperationCaller, Mapping[str, str]], Any]
    """The chain a walk issues its steps through, made for one walk on behalf of the road's
    requester (`RoadState.requester`)."""
    refs: Callable[[Mapping[str, Any]], dict[str, Any]]
    """What a checkpoint or an end keeps of the walk's answer: its kind's words and references
    to what the owners recorded, never their outputs."""
    late: Mapping[str, str] = field(default_factory=dict)
    """Inputs an approved road may still be given, each to the step that first reads it: they do
    not key the road, and once a checkpoint at or past that step is recorded, a different value
    is refused (`road.input_used`)."""
    owed: Mapping[str, Mapping[str, dict[str, Any]]] = field(default_factory=dict)
    """Refusals whose remedy is a request its caller sends before the run that walks the refused
    step again, by failure code: the requests that answer owes."""
    handed: Mapping[str, tuple[str, str, str]] = field(default_factory=dict)
    """Inputs late only when a road binds another input. Each names that input, the step that
    locks a handed value, and the last step before which the Host can give an absent value.
    The latter lets a saved road admit its first handoff when its old walk reached the new
    lock step with no value. The Host alone hands one over (`Roads.given`)."""
    selectors: tuple[str, ...] = ()
    """Inputs that name what the road works on: an approval by name whose every given selector is
    an unended road's own joins that road, whatever its other inputs (a folder) say, so one
    subject is never walked twice at once. None: only equal inputs join."""
    asked: Callable[[Any, Mapping[str, Any]], dict[str, Any]] | None = None
    """What the person reads beside a PERSON_DECISION's question, read from its owners through
    a walk's chain whenever the answer is read (`Roads.asked`): fields added to the checkpoint's
    answer, never kept in the checkpoint, which keeps references only."""
    folder_refusal: (
        Callable[
            [Any, str, RoadState | None, AgentBundleRecord | None, OperationCaller],
            dict[str, Any] | None,
        ]
        | None
    ) = None
    """Check the owner's record before continuing an unmatched folder or reading a road's end."""
    accepted_answer: Callable[[Any, str, str], tuple[bool, dict[str, Any] | None]] | None = None
    """Whether a folder's answer, by the digest the road received, is one its key ended on, as
    the answer's owner records it, and that answer when the owner kept it (None when it kept
    only its digest): how a receipt recorded before the road kept accepted answers is read."""
    folders: tuple[str, ...] = ()
    """Inputs that name a folder of the road's: recorded relative to the workspace it reviews
    (`recorded_folder`) and read at the workspace's current place (`workspace_folder`), so a
    copied or moved workspace's road writes only inside it."""
    names_folder: str | None = None
    """The folder input the Host names when a start leaves it out, as every offer of the road
    does, so an offered start runs as it is printed."""
    restart_admitted: Callable[[Any, Mapping[str, Any]], bool] | None = None
    """Whether a restart may reuse an input the Host already handed the cancelled road."""
    shared_selector: str | None = None
    """A subject held by one open road across Sessions, regardless of the offered folder."""

    def late_of(self, inputs: Mapping[str, Any]) -> dict[str, str]:
        """The road's late inputs for these bound inputs, each to the step that first reads it:
        its own, and each handed input where the input that makes it late is bound."""
        handed = {
            name: step if inputs.get(name) is not None else first
            for name, (when, step, first) in self.handed.items()
            if inputs.get(when)
        }
        return {**self.late, **handed}

    def __post_init__(self) -> None:
        """Refuse a step that follows one not before it, or a duplicate step."""
        seen: set[str] = set()
        for step in self.steps:
            if step.name in seen or not set(step.after) <= seen:
                raise ValueError(f"road.step_order_invalid: {self.name} {step.name}")
            seen.add(step.name)


def bound_inputs(spec: RoadSpec, given: Mapping[str, Any] | None) -> dict[str, Any]:
    """The road's declared inputs as given, None dropped; an unknown or missing one refused."""
    given = dict(given or {})
    if unknown := sorted(set(given) - set(spec.inputs)):
        raise ValueError(f"road.inputs_invalid:{unknown[0]}")
    bound = {name: given[name] for name in spec.inputs if given.get(name) is not None}
    if missing := [name for name in spec.required if name not in bound]:
        raise ValueError(f"road.inputs_required:{missing[0]}")
    return bound


FOLDER_OUTSIDE: Final = "road.folder_outside_workspace"


def _inside(path: Path, root: Path) -> Path | None:
    """`path` relative to `root` when it lies strictly inside it, each read through its links (a
    workspace held through a junction, a folder a link places elsewhere) and compared as the
    platform compares; None for `root` itself and for anything outside it."""
    real, base = resolved_path(path), resolved_path(root)
    if base not in real.parents:
        return None
    return Path(*real.parts[len(base.parts) :])


def _contained(workspace: Path, path: Path) -> Path:
    """`path` relative to the workspace, read once (`_inside`), when it lies strictly inside it;
    else refused (`road.folder_outside_workspace`)."""
    if (inside := _inside(path, workspace)) is None:
        raise ValueError(f"{FOLDER_OUTSIDE}:{path}")
    return inside


def inside_workspace(workspace: Path, path: Path) -> Path:
    """A road's folder where the road writes it: `path` when it lies strictly inside the
    workspace, links read through; else refused (`road.folder_outside_workspace`). The workspace
    folder itself is refused too: a road derives its other collections beside its folder."""
    _contained(workspace, path)
    return path


def recorded_folder(workspace: Path, given: str) -> str:
    """A road folder as its road records it: relative to the workspace it reviews, in POSIX form;
    one not strictly inside that workspace is refused (`_contained`)."""
    path = Path(given) if Path(given).is_absolute() else workspace / given
    return _contained(workspace, path).as_posix()


def workspace_folder(workspace: Path, stored: str) -> Path:
    """A recorded road folder at the workspace's current place: an absolute one inside it as it
    is, a relative one under it, and an absolute one a road recorded before folders were kept
    relative, inside the workspace's old place -- the path's last folder named as the workspace
    is -- at the same path under the workspace now. Each is kept only strictly inside the
    workspace, links read through, each read once; any other is refused by name."""
    path = Path(stored)
    if path.is_absolute():
        if _inside(path, workspace) is not None:
            return path
        name = os.path.normcase(workspace.name)
        at = [index for index, part in enumerate(path.parts) if os.path.normcase(part) == name]
        if not at:
            raise ValueError(f"{FOLDER_OUTSIDE}:{stored}")
        path = Path(*path.parts[at[-1] + 1 :])
    return inside_workspace(workspace, workspace / path)


def road_identity(
    road: str, version: int, inputs: Mapping[str, Any], late: Mapping[str, str] | None = None
) -> tuple[str, int, bytes]:
    """The road's identity as approved: its name, version and bound inputs but its late ones."""
    return road, version, canonical({k: v for k, v in inputs.items() if k not in (late or {})})


def answer_of(final: Mapping[str, Any]) -> tuple[AnswerKind, str | None]:
    """A walk's final answer as the one answer kind the agent acts on, with its failure code.

    A question the person answers is PERSON_DECISION; briefs for Analysts or the CRO to read are
    JUDGEMENT; a published review, or prepared Evidence with nothing to read, is ENDED; answers an
    owner asks to correct, a refusal, or a Task stopped for a request (one left for recovery), are
    REFUSED. A carried review still owes its publication proof before it can end."""
    action, status = final.get("next_action"), final.get("status")
    if status == "REVIEW_PUBLISHED":
        return "ENDED", None
    code = final.get("failure_code")
    if final.get("disposition") == "REVIEW_CARRIED_FORWARD" and status != "REFUSED" and not code:
        return "CARRIED_FORWARD", None
    if status == "REVIEW_ANSWERS_NEED_CORRECTION":
        return "REFUSED", _CORRECTIONS
    if action == "ASK_THE_PERSON_ONCE":
        return "PERSON_DECISION", None
    if action in {"DISPATCH_ANALYSTS", "READ_EACH_BUNDLE_HERE", "DISPATCH_CRO"}:
        return "JUDGEMENT", None
    if status == "EVIDENCE_PREPARED":
        return "ENDED", None
    return "REFUSED", str(code) if code else "road.step_stopped"


@dataclass(frozen=True, slots=True)
class RoadState:
    """A road as its ledger events leave it."""

    road_id: str
    road: str
    version: int
    inputs: dict[str, Any]
    caller: OperationCaller
    wake: dict[str, Any] | None
    checkpoint: tuple[int, str, str, dict[str, Any] | None] | None
    """The latest checkpoint not yet decided: its seq, kind, step and references."""
    ended: str | None
    ended_refs: dict[str, Any] | None = None
    decisions: dict[int, Any] = field(default_factory=dict)
    """Each decision recorded, by the seq of the checkpoint it answers."""
    analyst_reads: tuple[str, int] | None = None
    """The reading method and count accepted for this road."""
    inbox: dict[str, str] = field(default_factory=dict)
    """Each answer received, its folder to the content digest last received for it."""
    received: dict[str, frozenset[str]] = field(default_factory=dict)
    """Every content digest received for each folder: a replay of one is acknowledged."""
    accepted: dict[str, dict[str, Any]] = field(default_factory=dict)
    """Each folder's last received answer when its thread accepted it, as the road read it at
    receipt: its key ended, so no other answer is ever admitted for it, and a rewrite of the
    folder neither replaces it nor is owed. Absent for an answer still open to correction, and
    for one recorded before the road kept what it read."""
    submitters: dict[str, dict[str, str]] = field(default_factory=dict)
    """The submitting Session of each folder's last received answer, by reference."""
    requester: dict[str, str] = field(default_factory=dict)
    """The Session and goal of the accepted advance, by reference."""
    advancing: bool = False
    """The advance has committed its requester and still owes a checkpoint or end."""
    kept: dict[str, Any] = field(default_factory=dict)
    """What its steps keep from walk to walk, as its latest checkpoint recorded it."""
    last: dict[str, Any] = field(default_factory=dict)
    """The references of its latest checkpoint, decided or not."""


@dataclass(frozen=True, slots=True)
class UpdateRoad:
    """A road's recorded hold on an update and the outcome that ended it."""

    road_id: str
    ended: str | None
    end_status: str | None = None
    committee_request: dict[str, str] | None = None
    update_publication_hash: str | None = None

    @property
    def review_published(self) -> bool:
        """The successful end's checkpoint records publication."""
        return self.ended == "ENDED" and self.end_status == "REVIEW_PUBLISHED"

    def run_request(self) -> dict[str, str]:
        """Continue the recorded road."""
        return {"operation": "ROAD_RUN", "road_id": self.road_id}


def _bundle_places(packet: dict[str, Any], translate: Callable[[str], str]) -> dict[str, Any]:
    """Place reference paths relative to the bundle bindings the road actually holds."""
    places: dict[str, str] = {}
    for folder in packet.get("answer_folders") or ():
        placed = translate(folder)
        if _folder_key(placed) == _folder_key(folder):
            continue
        old, new = Path(folder), Path(placed)
        for source, target in zip((old, *old.parents), (new, *new.parents), strict=False):
            if os.path.normcase(source.name) != os.path.normcase(target.name):
                break
            places[_folder_key(str(source))] = str(target)

    if not places:
        return packet

    def place(value: str) -> str:
        path = Path(value)
        if path.name == "answer.json" and (parent := places.get(_folder_key(str(path.parent)))):
            return str(Path(parent) / path.name)
        return places.get(_folder_key(value), value)

    def brief(item: dict[str, Any]) -> dict[str, Any]:
        return {
            key: place(value)
            if value and key in {"bundle_directory", "answer_file", "analyst_parent"}
            else value
            for key, value in item.items()
        }

    result = dict(packet)
    for name in ("analyst_bundles", "corrections", "receipts"):
        if result.get(name):
            result[name] = [brief(item) for item in result[name]]
    if result.get("cro_bundle"):
        result["cro_bundle"] = brief(result["cro_bundle"])
    if result.get("answer_folders"):
        result["answer_folders"] = [place(folder) for folder in result["answer_folders"]]
    if result.get("analyst_packs"):
        result["analyst_packs"] = [
            [place(folder) for folder in pack] for pack in result["analyst_packs"]
        ]
    if result.get("analyst_collection"):
        result["analyst_collection"] = place(result["analyst_collection"])
    return result


class RoadLedger:
    """The road events in the Host's log, read back by the road's id."""

    def __init__(
        self,
        workspace_id: str,
        log: Callable[[], HostLog] = held,
        *,
        bundle_owner: Callable[[], _RoadBundleBindings | None] | None = None,
    ) -> None:
        """Write to and read from the held log, for one workspace."""
        self.workspace_id = workspace_id
        self._log = log
        self._bundle_owner = bundle_owner

    @property
    def _bundles(self) -> _RoadBundleBindings | None:
        return None if self._bundle_owner is None else self._bundle_owner()

    def _read_refs(self, packet: dict[str, Any]) -> dict[str, Any]:
        bundles = self._bundles if packet.get("answer_folders") else None
        if bundles is None:
            return packet
        references = {
            row["bundle_directory"]: row["bundle_reference"]
            for row in (*packet.get("analyst_bundles", ()), packet.get("cro_bundle") or {})
            if row.get("bundle_directory") and row.get("bundle_reference")
        }
        origins = cache(self._workspace_origins)
        return _bundle_places(
            packet,
            lambda directory: bundles.reopened_directory(
                directory, references.get(directory), origins=origins
            ),
        )

    def _workspace_origins(self) -> tuple[Path, ...]:
        """Locations recorded for the selected workspace's own durable identity."""
        return tuple(
            Path(row[0])
            for row in self._log().read(
                "SELECT DISTINCT json_extract(attrs, '$.folder') FROM event"
                " WHERE workspace_id = ? AND subject_id = ? AND subject_kind = 'workspace'"
                " AND type IN ('workspace.created', 'workspace.opened')",
                (self.workspace_id, self.workspace_id),
            )
            if row[0]
        )

    def _prepared(self) -> HostLog:
        log = self._log()
        for name, (required, text, durable) in _EVENTS.items():
            if log.lineage("event_type", name) is not None:
                continue
            definition = {"family": "event_type", "name": name, "version": 1}
            spec = {
                "work": False,
                "subject": _SUBJECT,
                "required": list(required),
                "text": text,
                "durable": durable,
            }
            words = "A registered road's " + name.removeprefix("road.") + ", as the Host walks it."
            log.record(
                "definition.registered",
                ("definition", f"event_type/{name}"),
                definition,
                text=canonical(
                    {**definition, "spec": spec, "text": words, "status": "standard"}
                ).decode(),
                node="host",
            )
        return log

    def _record(
        self,
        kind: str,
        road_id: str,
        attrs: dict[str, Any],
        text: Any = None,
        actor: str = "host",
        version: int | None = None,
    ) -> int:
        log = self._prepared()
        seq = log.record(
            kind,
            (_SUBJECT, road_id),
            attrs,
            text=None if text is None else canonical(text).decode(),
            workspace=self.workspace_id,
            actor=(actor, actor),
            node="roads",
            version=version,
        )
        log.flush()
        return int(seq)

    def approve(
        self,
        spec: RoadSpec,
        inputs: Mapping[str, Any],
        *,
        caller: str,
        wake: Mapping[str, Any] | None,
        requester: Mapping[str, str],
        road_id: str | None = None,
        advancing: bool = False,
    ) -> str:
        """Approve a road or record its next advance and wake under its existing id."""
        if road_id is None and (joined := self.joined(spec, inputs)) is not None:
            if not wake:
                return joined.road_id
            road_id, inputs = joined.road_id, joined.inputs
        road_id = road_id or uuid7()
        attrs = {
            "road": spec.name,
            "version": spec.version,
            "caller": caller,
            **({"wake": dict(wake)} if wake else {}),
            **({"advancing": True} if advancing else {}),
            **requester,
        }
        self._record("road.approved", road_id, attrs, {"inputs": dict(inputs)}, actor="agent")
        return road_id

    def amended(self, state: RoadState, inputs: Mapping[str, Any]) -> None:
        """Record a late input as the road's latest approval: its inputs as they now stand."""
        attrs = {
            "road": state.road,
            "version": state.version,
            "caller": state.caller,
            **state.requester,
        }
        self._record("road.approved", state.road_id, attrs, {"inputs": dict(inputs)}, actor="agent")

    def _read(self) -> HostLog | None:
        """The log, when it holds road events at all: a read registers nothing."""
        log = self._log()
        return None if log.lineage("event_type", "road.approved") is None else log

    def joined(
        self,
        spec: RoadSpec,
        inputs: Mapping[str, Any],
        keyed: Callable[[Mapping[str, Any]], Mapping[str, Any]] = dict,
    ) -> RoadState | None:
        """The unended road approved on these inputs or already holding their shared subject; each
        road's recorded inputs read through `keyed`, as these were recorded (a folder a road
        recorded whole, before folders were kept relative, as its relative path)."""
        identity = road_identity(spec.name, spec.version, inputs, spec.late_of(inputs))
        shared = spec.shared_selector
        value = inputs.get(shared) if shared is not None else None
        return next(
            (
                state
                for road_id in self.unended()
                if (state := self.read(road_id)) is not None
                and (state.road, state.version) == (spec.name, spec.version)
                and (
                    (shared is not None and value is not None and state.inputs.get(shared) == value)
                    or road_identity(
                        state.road, state.version, keyed(state.inputs), spec.late_of(state.inputs)
                    )
                    == identity
                )
            ),
            None,
        )

    def selected(
        self, spec: RoadSpec, inputs: Mapping[str, Any], requester: Mapping[str, str]
    ) -> str | None:
        """The unended road of this road and version that this requester's own Session walks and
        whose own value of each selector these inputs give is that value (`selectors`): one
        subject is never walked twice at once for one Session, whatever its folder."""
        given = {name: inputs[name] for name in spec.selectors if name in inputs}
        return next(
            (
                road_id
                for road_id in self.unended()
                if given
                and (state := self.read(road_id)) is not None
                and (state.road, state.version) == (spec.name, spec.version)
                and state.requester == requester
                and all(state.inputs.get(name) == value for name, value in given.items())
            ),
            None,
        )

    def read(self, road_id: str) -> RoadState | None:
        """The road's state from its events, or None when no approval names it."""
        if (log := self._read()) is None:
            return None
        rows = log.read(
            "SELECT e.seq, e.type, e.attrs, t.text FROM event e"
            " LEFT JOIN event_text t ON t.seq = e.seq"
            " WHERE e.subject_kind = ? AND e.subject_id = ? AND e.workspace_id = ?"
            " ORDER BY e.seq",
            (_SUBJECT, road_id, self.workspace_id),
        )
        state: dict[str, Any] = {}
        for seq, kind, attrs_text, text in rows:
            attrs = json.loads(attrs_text)
            if kind == "road.approved":
                state.update(
                    road=attrs["road"],
                    version=attrs["version"],
                    caller=attrs.get("caller", "EXTERNAL_AUTOMATION"),
                    inputs=json.loads(text)["inputs"],
                    wake=attrs.get("wake", state.get("wake")),
                    requester={key: attrs[key] for key in _SUBMITTER if key in attrs},
                )
                if attrs.get("advancing"):
                    state["advancing"] = True
            elif kind == "road.checkpoint":
                packet = None if text is None else self._read_refs(json.loads(text))
                state["checkpoint"] = (seq, attrs["kind"], attrs["step"], packet)
                state["last"] = packet or {}
                if packet and "kept" in packet:  # a checkpoint no walk kept for keeps the last
                    state["kept"] = packet["kept"]
                state["advancing"] = False
            elif kind == "road.decided":
                bound = int(attrs["checkpoint_seq"])
                decision = None if text is None else json.loads(text)
                state.setdefault("decisions", {})[bound] = decision
                held = state.get("checkpoint")
                if held is not None and held[0] == bound:
                    if (
                        (question_id := _person_question_id(held)) is not None
                        and isinstance(decision, dict)
                        and decision.get("question_id") == question_id
                        and (choice := decision.get("analyst_reads")) is not None
                    ):
                        mode, count = choice
                        state["analyst_reads"] = mode, count
                    state["checkpoint"] = None
                if attrs.get("advancing"):
                    state["requester"] = {key: attrs[key] for key in _SUBMITTER if key in attrs}
                    state["advancing"] = True
            elif kind == "road.settled":
                state["advancing"] = False
            elif kind == "road.ended":
                state["advancing"] = False
                state["ended"] = attrs["outcome"]
                state["ended_refs"] = None if text is None else self._read_refs(json.loads(text))
            elif kind == "road.answer":
                folder, digest = attrs["folder"], attrs["digest"]
                if (bundles := self._bundles) is not None:
                    folder = _folder_key(bundles.reopened_directory(folder))
                state.setdefault("inbox", {})[folder] = digest
                kept = state.setdefault("accepted", {})
                if text is None:
                    kept.pop(folder, None)
                else:
                    kept[folder] = json.loads(text)
                seen = state.setdefault("received", {})
                seen[folder] = seen.get(folder, frozenset()) | {digest}
                state.setdefault("submitters", {})[folder] = {
                    key: attrs[key] for key in _SUBMITTER if key in attrs
                }
        if "road" not in state:
            return None
        return RoadState(
            road_id=road_id,
            road=state["road"],
            version=state["version"],
            inputs=state["inputs"],
            caller=cast("OperationCaller", state["caller"]),
            wake=state.get("wake"),
            checkpoint=state.get("checkpoint"),
            ended=state.get("ended"),
            ended_refs=state.get("ended_refs"),
            decisions=state.get("decisions", {}),
            analyst_reads=state.get("analyst_reads"),
            inbox=state.get("inbox", {}),
            received=state.get("received", {}),
            accepted=state.get("accepted", {}),
            submitters=state.get("submitters", {}),
            requester=state.get("requester", {}),
            advancing=state.get("advancing", False),
            kept=state.get("kept", {}),
            last=state.get("last", {}),
        )

    def update_road(self, task: str | None, *, road_id: str | None = None) -> UpdateRoad | None:
        """Read a given update and its road's end together, preferring an open holder.

        A named road restricts the read to that road's latest approval. A named Task
        restricts the read to the update in that approval's inputs.
        """
        rows = self._log().read(
            """
            SELECT approval.subject_id, json_extract(ended.attrs, '$.outcome'),
                json_extract(final.text, '$.status'),
                json_extract(final.text, '$.next_requests.committee'),
                json_extract(final.text, '$.publication.subject.update_publication_hash')
            FROM event approval
            JOIN event_text given ON given.seq = approval.seq
            LEFT JOIN event ended
                ON ended.workspace_id = approval.workspace_id
                AND ended.subject_kind = approval.subject_kind
                AND ended.subject_id = approval.subject_id AND ended.type = 'road.ended'
            LEFT JOIN event_text final ON final.seq = ended.seq
            WHERE approval.workspace_id = ? AND approval.subject_kind = ?
                AND approval.type = 'road.approved'
                AND (? IS NULL OR approval.subject_id = ?)
                AND json_extract(given.text, '$.inputs.update_task_id') IS NOT NULL
                AND (? IS NULL OR json_extract(given.text, '$.inputs.update_task_id') = ?)
                AND NOT EXISTS (
                    SELECT 1 FROM event newer
                    WHERE newer.workspace_id = approval.workspace_id
                        AND newer.subject_kind = approval.subject_kind
                        AND newer.subject_id = approval.subject_id
                        AND newer.type = approval.type AND newer.seq > approval.seq
                )
            ORDER BY ended.seq IS NOT NULL, approval.seq DESC, ended.seq DESC LIMIT 1
            """,
            (self.workspace_id, _SUBJECT, road_id, road_id, task, task),
        )
        if not rows:
            return None
        road, outcome, status, committee, publication = rows[0]
        return UpdateRoad(
            road, outcome, status, json.loads(committee) if committee else None, publication
        )

    def outside_update_holder(self, task: str) -> UpdateRoad | None:
        """The open holder, when the caller is outside that road's own step."""
        road = self.update_road(task)
        step = ROAD_STEP.get()
        return (
            road
            if road is not None
            and road.ended is None
            and (step is None or step.road_id != road.road_id)
            else None
        )

    def located(self, road: str, folder: str, workspace: Path) -> RoadState | None:
        """The newest road of this name, unended first, whose checkpoints name this folder.

        An open road that stopped before briefs still owns its approved collection."""
        if (log := self._read()) is None:
            return None
        named = _folder_key(folder)
        rows = log.read(
            "SELECT e.subject_id, e.type, t.text FROM event e JOIN event_text t ON t.seq = e.seq"
            " WHERE e.type IN ('road.checkpoint', 'road.approved')"
            " AND e.subject_kind = ? AND +e.workspace_id = ?"
            " ORDER BY e.seq DESC",
            (_SUBJECT, self.workspace_id),
        )
        found, approvals = [], []
        for road_id, kind, text in rows:
            packet = json.loads(text) or {}
            if kind == "road.approved":
                if (root := packet["inputs"].get("bundle_directory")) and named == _folder_key(
                    str(workspace / root)
                ):
                    approvals.append(str(road_id))
                continue
            packet = self._read_refs(packet)
            if named in _answer_places(packet):
                found.append(str(road_id))
        states = [
            state
            for road_id in dict.fromkeys([*found, *approvals])
            if (state := self.read(road_id)) is not None
            and state.road == road
            and (state.ended is None or road_id in found)
        ]
        unended = [state for state in states if state.ended is None]
        return next(iter(unended or states), None)

    def unended(self) -> list[str]:
        """Every approved road of this workspace with no end, oldest first."""
        if (log := self._read()) is None:
            return []
        rows = log.read(
            "SELECT DISTINCT subject_id FROM event WHERE type = 'road.approved'"
            " AND workspace_id = ? AND subject_id NOT IN (SELECT subject_id FROM event"
            " WHERE type = 'road.ended' AND workspace_id = ?) ORDER BY seq",
            (self.workspace_id, self.workspace_id),
        )
        return [str(row[0]) for row in rows]

    def checkpoint(self, road_id: str, kind: str, step: str, packet: Mapping[str, Any]) -> int:
        """Record the walk's answer; the seq a decision on it names."""
        bundles = self._bundles if packet.get("answer_folders") else None
        refs = packet if bundles is None else _bundle_places(dict(packet), bundles.sealed_directory)
        return self._record("road.checkpoint", road_id, {"kind": kind, "step": step}, refs)

    def answered(
        self,
        road_id: str,
        folder: str,
        digest: str,
        submitter: Mapping[str, str],
        accepted: Mapping[str, Any] | None = None,
        *,
        workspace: Path | None = None,
    ) -> None:
        """Record an answer the road received, by its folder, content digest and submitting
        Session, at once: the inbox a restarted Host reads its road on from. An answer its
        thread `accepted` is recorded as the road read it, the one the road files."""
        attrs = {"folder": folder, "digest": digest, **submitter}
        if workspace is not None:
            attrs["received_at_workspace"] = _folder_key(str(workspace.resolve()))
        version = None if accepted is None else ROAD_ANSWER_TEXT_VERSION
        self._record("road.answer", road_id, attrs, accepted, actor="agent", version=version)

    def answer_received_elsewhere(self, sealed: str, workspace: Path) -> bool:
        """The first copy that submitted this sealed bundle is the only one that may retry."""
        if (log := self._read()) is None:
            return False
        rows = log.read(
            "SELECT json_extract(attrs, '$.received_at_workspace') FROM event"
            " WHERE subject_kind = ? AND workspace_id = ? AND type = 'road.answer'"
            " AND json_extract(attrs, '$.folder') = ? ORDER BY seq LIMIT 1",
            (_SUBJECT, self.workspace_id, sealed),
        )
        if not rows:
            return False
        received = rows[0][0]
        if received is None:  # old receipts were only issued at the sealed folder
            return _inside(Path(sealed), workspace) is None
        return received != _folder_key(str(workspace.resolve()))

    def decided(
        self,
        road_id: str,
        checkpoint_seq: int,
        decision: Mapping[str, Any],
        requester: Mapping[str, str],
    ) -> None:
        """Settle the checkpoint and accept the decision's advance in one event."""
        attrs = {"checkpoint_seq": checkpoint_seq, "advancing": True, **requester}
        self._record("road.decided", road_id, attrs, dict(decision), actor="agent")

    def wake(self, road_id: str, state: str, wake: RoadWake | None = None) -> None:
        """Record a road's wake: HELD with the wake, then what became of it."""
        value = list(wake) if wake is not None else None
        if value is not None and value[-1] is None:  # the legacy wake kept five fields
            value.pop()
        self._record("road.wake", road_id, {"state": state}, value)

    def held_wakes(self) -> dict[str, RoadWake]:
        """Each road's wake a stopped Host still held."""
        log = self._log()
        if log.lineage("event_type", "road.wake") is None:
            return {}
        rows = log.read(
            "SELECT e.subject_id, t.text, max(e.seq) FROM event e"
            " LEFT JOIN event_text t ON t.seq = e.seq WHERE e.type = 'road.wake'"
            " AND e.subject_kind = ? AND e.workspace_id = ? GROUP BY e.subject_id",
            (_SUBJECT, self.workspace_id),
        )  # beside max(), SQLite reads the other columns from that same row
        return {road: RoadWake(*json.loads(text)) for road, text, _ in rows if text is not None}

    def settled(self, road_id: str) -> None:
        """Settle an advance whose answer matches the checkpoint already recorded."""
        self._record("road.settled", road_id, {}, actor="host")

    def ended(
        self,
        road_id: str,
        outcome: str,
        refs: Mapping[str, Any] | None = None,
        *,
        actor: str = "host",
    ) -> None:
        """Record the road's end: ENDED with its answer's references, or CANCELLED by its agent."""
        self._record("road.ended", road_id, {"outcome": outcome}, refs, actor=actor)


class Roads:
    """The Host's roads for one workspace: approval, advancing them, and cancel."""

    def __init__(
        self,
        operations: Any,
        specs: tuple[RoadSpec, ...],
        live: frozenset[Any],
        *,
        bundle_owner: Callable[[], _RoadBundleBindings | None] | None = None,
    ) -> None:
        """Advance the registered roads on the Host's own threads, recording to its log.

        `operations` is the Host's operation owner, which composes this owner and is not
        imported back; `live` is its set of Task states a road waits on."""
        self.operations = operations
        self.specs = {spec.name: spec for spec in specs}
        self._live = live
        registry = operations.workspace_session.task_control_registry
        self.ledger = RoadLedger(registry.workspace_id, bundle_owner=bundle_owner)
        self._bundle_owner = bundle_owner
        self._lock = Lock()
        self._road_locks: dict[str, Lock] = {}
        self._waiting: dict[str, tuple[str, str, dict[str, Any] | None]] = {}
        """Each road stopped at a running Task: the Task, its step and any carried review's
    answer to finish when the Task ends. The Task's
        end answers if it fails."""
        self._placeless: set[str] = set()
        """Each road the queue refused for want of a place."""
        self._issued: dict[str, int] = {}
        """Each road's last ticket, issued to a call once its write is recorded."""
        self._walked: dict[str, int] = {}
        """Each road's last ticket an answered walk covers: a walk that started after a ticket
        was issued read that call's write, so its answer is that call's answer."""
        self._taken: dict[str, dict[str, int]] = {}
        self._filed: dict[str, dict[str, str]] = {}
        """Each road's answers its walks filed (`RoadWalk.filed`)."""
        self._cancel_after: set[str] = set()
        """Each road whose cancel waits for the walk that holds it to let go."""
        """Each road's late inputs its walk took, each with the checkpoint it took it after."""

    # ------------------------------------------------------------ the calls

    def propose(
        self,
        road: str,
        given: Mapping[str, Any] | None,
        folder: str | None = None,
        *,
        caller: OperationCaller,
    ) -> dict[str, Any]:
        """The road's steps, kinds and operations for these inputs, and its id once approved.

        With `folder`, the newest road of this name whose checkpoints named that answer folder
        or the collection holding it, and the folders its held checkpoint still awaits: what
        `review continue` sends before it runs the road on. An ended road offers the open road
        holding its update, or its own end after the folder's owner checks it. An unmatched
        folder has no road id."""
        spec = self.specs[road]
        state = (
            None if folder is None else self.ledger.located(spec.name, folder, self._workspace())
        )
        ownership: dict[str, Any] = {}
        bound = None
        if folder is not None and self._bundle_owner is not None:
            origin = bundle_workspace_location(Path(folder))
            bundles = self._bundle_owner()
            bound = None if bundles is None else self._checkpoint_bundle(state, bundles, folder)
            if bound is None and bundles is not None:
                bound = bundles.agent_bundle(folder)
            if bound is not None:
                if self.answer_received_elsewhere(bound):
                    return refused("agent_bundle.answer_settled")
                ownership.update(bound_folder=folder, bundle_reference=bound.record_hash)
            elif review_folder_requires_binding(Path(folder), self._workspace(), origin):
                if bundles is None or not self._owns_reopened_folder(
                    bundles, folder, origin, state
                ):
                    return refused(FOLDER_OUTSIDE)
                ownership["bound_folder"] = folder
        if folder is None:
            try:
                inputs = self._start(spec, given)
            except ValueError as error:
                if not str(error).startswith(FOLDER_OUTSIDE):
                    raise
                return refused(FOLDER_OUTSIDE)
            joined = self.ledger.joined(spec, inputs, partial(self._keyed, spec))
            approved = None if joined is None else joined.road_id
            if joined is not None:
                inputs = dict(joined.inputs)
        else:
            inputs, approved = ({}, None) if state is None else (dict(state.inputs), state.road_id)
            check = spec.folder_refusal
            if (
                check is not None
                and (refusal := check(self.operations, folder, state, bound, caller)) is not None
            ):
                return {**refusal, **ownership}
        awaited: dict[str, Any] = {}
        if state is not None and (elsewhere := self._held_elsewhere(state)) is not None:
            return elsewhere
        if state is not None and state.ended is None and (held_at := state.checkpoint):
            awaited.update(
                {
                    "checkpoint_seq": held_at[0],
                    "step": held_at[2],
                    "answers_awaited": _awaited_folders(state, held_at),
                }
            )
            if collection := (held_at[3] or {}).get("analyst_collection"):
                awaited["analyst_collection"] = collection
        return {
            "status": "ROAD_PROPOSED",
            "road": spec.name,
            "version": spec.version,
            "road_inputs": self._shown(spec, inputs),
            **({"road_id": approved} if approved else {}),
            **({"ended": state.ended} if state is not None and state.ended else {}),
            **ownership,
            **awaited,
            "steps": [
                {
                    "step": s.name,
                    "kind": s.kind,
                    "operations": list(s.operations),
                    "after": list(s.after),
                }
                for s in spec.steps
            ],
            "next_requests": (
                {"run": {"operation": "ROAD_RUN", "road_id": approved}}
                if approved
                else {}
                if folder is not None
                else {"run": {"operation": "ROAD_RUN", "road": spec.name, "road_inputs": inputs}}
            ),
        }

    def run(
        self,
        *,
        road: str | None,
        given: Mapping[str, Any] | None,
        road_id: str | None,
        decision: Mapping[str, Any] | None,
        checkpoint: int | None,
        wake: Mapping[str, Any] | None,
        wait_seconds: float | None,
        caller: OperationCaller,
        unasked: bool = False,
    ) -> dict[str, Any]:
        """Approve or join the road, let it advance, and answer at its checkpoint or at the bound.

        The call never takes a walk's lock and never walks: its approval, wake or decision is
        one read and one append under the owner's lock, which every write that moves a road
        takes, and the walk runs on the activity's wake thread. The call waits on the road's
        own events, until its bound, only while the Host moves it next (`next_mover`); where
        its caller does, it answers at once with the steps owed.

        A `checkpoint` named with no decision is the one the caller already holds: the call then
        answers once the road moves past it, or STILL_RUNNING at its bound, so a lead that sent
        every answer a checkpoint awaits waits in one call for the next. Named while the road
        still waits on the caller's own step there, it answers the stall `road.caller_step_owed`
        with that step.

        A step nobody was asked to approve (`unasked`) moves the first use's own review alone:
        any other, or a new one, is refused before anything is written."""
        deadline = monotonic() + min(wait_seconds or _WAIT_SECONDS, CEILING)
        past = checkpoint if decision is None else None
        requester = declared_sender()
        by_name = road_id is None
        with self._lock:
            fresh, late = False, given
            if road_id is None:  # one approval: a join or a new road, never both for the inputs
                if road is None:
                    return refused("road.road_required")
                spec = self.specs[road]
                try:
                    inputs = self._start(spec, given)
                except ValueError as error:
                    if not str(error).startswith(FOLDER_OUTSIDE):
                        raise
                    return refused(FOLDER_OUTSIDE)
                joined = self.ledger.joined(spec, inputs, partial(self._keyed, spec))
                held = {} if joined is None else self._keyed(spec, joined.inputs)
                if (
                    handed := [
                        key
                        for key in sorted(
                            set(inputs) & set(spec.handed) & set(spec.late_of(inputs))
                        )
                        if held.get(key) != inputs[key]  # a request sent again claims nothing new
                    ]
                ) and (
                    spec.restart_admitted is None
                    or not spec.restart_admitted(self.operations, inputs)
                ):
                    return refused(f"road.inputs_invalid:{handed[0]}")  # the Host's alone
                road_id = (
                    joined.road_id
                    if joined is not None
                    else self.ledger.selected(spec, inputs, requester)
                )
                fresh = road_id is None
                late = {k: v for k, v in inputs.items() if k in spec.late}  # a join's late ones
            state = None if road_id is None else self.ledger.read(road_id)
            if unasked and not self.operations.goals.own_review(state):
                return refused("goal.lead_step_not_covered")
            if road_id is None:
                road_id = self.ledger.approve(
                    spec, inputs, caller=caller, wake=wake, requester=requester, advancing=True
                )
                state = self.ledger.read(road_id)
            elif state is not None and self._retired(state):
                return refused(f"road.version_retired:{state.road}")  # nothing is written on it
            if not fresh and late:
                stands = self._amend(state, late)
                if isinstance(stands, dict):
                    return stands
                state = stands
            if state is None:
                return refused("road.unknown")
            if next_mover(self.specs.get(state.road), state) == "NOBODY":
                return self._ended(state)  # ended: no wake or decision, and it starts none
            if (elsewhere := self._held_elsewhere(state)) is not None:
                return elsewhere
            if (
                past is not None
                and state.checkpoint
                and state.checkpoint[0] > past
                and not self._all_in(state)
            ):
                return _answer(
                    state, state.checkpoint, self.specs.get(state.road)
                )  # already past it: no wake to hold
            if (held := _person_question(state)) is not None and (
                decision is None or checkpoint == held[0]
            ):
                checkpoint, question_id = held
                settled = self.operations.goals.store.decisions.question_by_id(
                    question_id, "ANALYST_READS", settled=True
                )
                question = settled[1] if settled is not None else {}
                if (choice := question.get("choice")) is not None:
                    reading = (choice, question["analyst_reads_bundles"])
                elif goal_id := state.requester.get("goal_id"):
                    pending = self.operations.goals.store.decisions.question_by_id(
                        question_id, "ANALYST_READS", settled=False
                    )
                    reading = (
                        self.operations.goals.first_use_analyst_reading(
                            UUID(goal_id), state.road_id, pending[1]
                        )
                        if pending is not None
                        else None
                    )
                else:
                    reading = None
                if reading is not None:
                    decision = {"question_id": question_id, "analyst_reads": list(reading)}
                    requester = state.requester
                elif decision is not None:  # only the person's relayed answer decides it
                    assert state.checkpoint is not None
                    return _answer(state, state.checkpoint, self.specs.get(state.road))
            new_decision = decision is not None and checkpoint not in state.decisions
            if decision is not None:
                if (stopped := self._decide(state, checkpoint, decision, requester)) is not None:
                    return stopped
            elif (
                (held_at := state.checkpoint) is not None
                and self._holds(state)
                and next_mover(self.specs.get(state.road), state) == "CALLER"
            ):
                state, unkept = self._accepted_receipts(state, held_at)
                if unkept:
                    return self._unkept(state, held_at, unkept)
                if next_mover(self.specs.get(state.road), state) == "CALLER":
                    return self._owed(state, held_at, past)
            held_now = state.checkpoint if not new_decision and self._holds(state) else None
            if (
                wake
                and decision is None
                and past is None
                and held_now is not None
                and not self._all_in(state)
            ):
                return _answer(
                    state, held_now, self.specs.get(state.road)
                )  # held now: the wake is for the next one
            retry = (
                not state.advancing
                and decision is None
                and held_now is None
                and (by_name or state.checkpoint is not None or not state.requester)
            )
            if not fresh and (retry or wake):
                sender = requester if new_decision or retry else state.requester
                self.ledger.approve(
                    self.specs[state.road],
                    state.inputs,
                    caller=state.caller,
                    wake=wake,
                    requester=sender,
                    advancing=retry,
                    road_id=road_id,
                )
            seen = 0 if state.checkpoint is None else state.checkpoint[0]
            ticket = None
            if fresh or new_decision or not state.advancing:
                ticket = self._issued[road_id] = self._issued.get(road_id, 0) + 1
        if ticket is not None:
            self._queue_advance(road_id)
        if wake:
            return self._still_running(road_id, waked=True, past=past)
        return self._awaited(road_id, seen if past is None else past, ticket, deadline, past)

    def _amend(
        self, state: RoadState | None, given: Mapping[str, Any], *, handed: bool = False
    ) -> RoadState | dict[str, Any]:
        """A named road's late inputs, recorded before its walk reads them; under the owner's
        lock. The road as it then stands, read again only where an input was recorded, or the
        refusal: a value its step already read is refused unless it is the one read. An input the
        Host hands over (`handed`) only the Host's own call gives."""
        spec = None if state is None else self.specs.get(state.road)
        if state is None or spec is None:
            return refused("road.unknown")
        late = spec.late_of(state.inputs) if handed else spec.late
        if unknown := sorted(set(given) - set(late)):
            return refused(f"road.inputs_invalid:{unknown[0]}")
        try:
            given = self._recorded(spec, given)
        except ValueError as error:
            return refused(str(error).partition(":")[0])
        changed = {k: v for k, v in given.items() if state.inputs.get(k) != v}
        if not changed or state.ended is not None:
            return state
        names = [step.name for step in spec.steps]
        reached = names.index(state.checkpoint[2]) if state.checkpoint else -1
        seq = state.checkpoint[0] if state.checkpoint else 0
        taken = self._taken.get(state.road_id, {})
        if any(reached >= names.index(late[k]) or taken.get(k) == seq for k in changed):
            used = refused("road.input_used")
            if state.checkpoint is not None:  # where the value it took went
                used |= {"checkpoint_seq": seq, "checkpoint": state.checkpoint[3] or {}}
            return used
        self.ledger.amended(state, {**state.inputs, **changed})
        return self.ledger.read(state.road_id) or state

    def given(self, road_id: str, inputs: Mapping[str, Any]) -> dict[str, Any] | None:
        """A late input the Host hands a road it approved, recorded as a named road's amendment
        is (`_amend`), then the road walked on: a step that holds until it arrives goes on.
        None once recorded, else the amendment's refusal."""
        with self._lock:
            stands = self._amend(self.ledger.read(road_id), inputs, handed=True)
        if isinstance(stands, dict):
            return stands
        self._queue_advance(road_id)
        return None

    def take(self, road_id: str, key: str) -> Any:
        """The road's late input as it stands now, taken by its walk under the owner's lock: a
        call that gave another value before this read wins; one after it is refused until the
        walk's next checkpoint."""
        with self._lock:
            state = self.ledger.read(road_id)
            assert state is not None
            seq = state.checkpoint[0] if state.checkpoint else 0
            self._taken.setdefault(road_id, {})[key] = seq
            spec = self.specs.get(state.road)
            return (
                state.inputs.get(key) if spec is None else self._placed(spec, state.inputs).get(key)
            )

    def _workspace(self) -> Path:
        return Path(self.operations.workspace_session.workspace)

    def _start(self, spec: RoadSpec, given: Mapping[str, Any] | None) -> dict[str, Any]:
        """A start's inputs, bound and recorded; the folder it leaves out for the Host to name
        (`names_folder`) is the first free one of its subject's under `output/reviews`."""
        given, folder = dict(given or {}), spec.names_folder
        if folder is not None and given.get(folder) is None:
            subject = given.get("update_task_id") or given.get("book_task_id") or "book"
            base, count = f"output/reviews/{str(subject)[:8]}", 1
            given[folder] = base
            while (self._workspace() / given[folder]).exists():
                given[folder] = f"{base}-{(count := count + 1)}"
        return self._recorded(spec, bound_inputs(spec, given))

    def _recorded(self, spec: RoadSpec, inputs: Mapping[str, Any]) -> dict[str, Any]:
        """These inputs with each folder recorded relative to the workspace (`recorded_folder`)."""
        folders = {k: v for k, v in inputs.items() if k in spec.folders and v is not None}
        if not folders:
            return dict(inputs)
        workspace = self._workspace()
        return {**inputs, **{k: recorded_folder(workspace, str(v)) for k, v in folders.items()}}

    def _placed(self, spec: RoadSpec, inputs: Mapping[str, Any]) -> dict[str, Any]:
        """These recorded inputs with each folder at the workspace's current place
        (`workspace_folder`), as a walk reads them; refused by name for one outside it."""
        folders = {k: v for k, v in inputs.items() if k in spec.folders and v is not None}
        if not folders:
            return dict(inputs)
        workspace = self._workspace()
        return {
            **inputs,
            **{k: str(workspace_folder(workspace, str(v))) for k, v in folders.items()},
        }

    def _walk_inputs(self, spec: RoadSpec, inputs: Mapping[str, Any]) -> dict[str, Any]:
        """The inputs a walk reads: each folder placed (`_placed`), or as recorded where it cannot
        be, so the step that first writes it refuses it by name (`inside_workspace`) and the
        road records that refusal before it prepares anything there."""
        try:
            return self._placed(spec, inputs)
        except ValueError:
            return dict(inputs)

    def _owns_reopened_folder(
        self,
        bundles: _RoadBundleBindings,
        folder: str,
        origin: Path | None,
        state: RoadState | None,
    ) -> bool:
        """A checkpoint's own named collection or bundle with a sealed member here."""
        if origin is None or state is None or state.ended is not None or state.checkpoint is None:
            return False
        refs = state.checkpoint[3] or {}
        if _folder_key(folder) not in _answer_places(refs):
            return False
        return any(
            bundles.binds_reopened(Path(member), origin)
            for member in refs.get("answer_folders") or ()
            if Path(member).is_relative_to(Path(folder))
        )

    def _held_elsewhere(self, state: RoadState) -> dict[str, Any] | None:
        """Refuse a checkpoint with any answer folder still outside the workspace."""
        refs = (state.checkpoint[3] or {}) if state.checkpoint and state.ended is None else {}
        folders = [
            *(refs.get("answer_folders") or ()),
            refs.get("analyst_collection"),
            *(bundle.get("bundle_directory") for bundle in refs.get("analyst_bundles") or ()),
            (refs.get("cro_bundle") or {}).get("bundle_directory"),
        ]
        named = [Path(str(folder)) for folder in folders if folder]
        if all(_inside(path, self._workspace()) for path in named if path.is_absolute()):
            return None
        cancel = {"operation": "ROAD_CANCEL", "road_id": state.road_id}
        return {
            **refused(FOLDER_OUTSIDE),
            "road_id": state.road_id,
            "next_requests": {"cancel": cancel},
        }

    def _keyed(self, spec: RoadSpec, inputs: Mapping[str, Any]) -> dict[str, Any]:
        """A road's recorded inputs as a new approval records them: each folder at the
        workspace's current place, recorded relative; one outside it as it was recorded."""
        try:
            return self._recorded(spec, self._placed(spec, inputs))
        except ValueError:
            return dict(inputs)

    def _shown(self, spec: RoadSpec | None, inputs: Mapping[str, Any]) -> dict[str, Any]:
        """These recorded inputs as an answer shows them: each folder at the workspace's current
        place, so the caller reads a folder it can open; one outside it as it was recorded."""
        try:
            return dict(inputs) if spec is None else self._placed(spec, inputs)
        except ValueError:
            return dict(inputs)

    def _queue_advance(self, road_id: str) -> None:
        """The road's walk, on the activity's wake thread; a Roads with no activity (no Host
        session observes it) walks on the caller's thread."""
        observer = self.operations.observer
        if observer is not None:
            observer.queue_road_advance(road_id)
        else:
            self.advance(road_id)

    def cancel(self, road_id: str) -> dict[str, Any]:
        """End the road CANCELLED and ask the Task it waits on to stop at its safe point, unless
        the road was given that Task as an input (a date's update it reviews), which is not the
        road's to stop. Under the road's lock: an advance under way finishes its step first, and
        none starts after."""
        with self._road_lock(road_id), self._lock:  # the end: one read and one append
            state = self.ledger.read(road_id)
            if state is None:
                return refused("road.unknown")
            if state.ended is None:
                self.ledger.ended(road_id, "CANCELLED", actor="agent")
            task = (self._waiting.pop(road_id, None) or (None, None))[0]
            if task in state.inputs.values():
                task = None
            self._placeless.discard(road_id)
        cancelled = task is not None and self.operations.dispatcher.request_cancel(UUID(task))
        return {
            "status": "ROAD_CANCELLED",
            "road_id": road_id,
            "road": state.road,
            "cancelled_task_id": task if cancelled else None,
        }

    def cancel_when_free(self, road_id: str) -> None:
        """End the road CANCELLED once no walk holds it: at once when none does, else by the
        walk that holds it, as it lets go. A stop issued from inside that walk (a goal one of its
        steps settled) never waits on the walk's own lock, and none waits on a walk."""
        with self._lock:
            self._cancel_after.add(road_id)
        lock = self._road_lock(road_id)
        if lock.acquire(blocking=False):
            lock.release()
            self._cancel_deferred(road_id)

    def _cancel_deferred(self, road_id: str) -> None:
        """The deferred cancel, once: whoever takes it from the set cancels."""
        with self._lock:
            if road_id not in self._cancel_after:
                return
            self._cancel_after.discard(road_id)
        self.cancel(road_id)

    def task_moved(self, task_id: str | None) -> None:
        """Advance each road the Task's event lets go on: the roads stopped at it once it ended,
        and those the queue refused, now that a place may be free. None, at the Host's start,
        advances every road approved and not ended nor held for the agent. A refusal from a Task
        that blocked stays its caller's until that caller's retry is accepted (`advancing`): a
        blocked Task never resumes, while one left for recovery resumes at this start."""
        if task_id is None:
            due = [
                road_id
                for road_id in self.ledger.unended()
                if (state := self.ledger.read(road_id)) is not None
                and (
                    state.checkpoint is None
                    or (
                        state.checkpoint[1] not in _HELD
                        and (state.advancing or not _blocked(state.checkpoint))
                    )
                    or (
                        (spec := self.specs.get(state.road)) is not None
                        and _resumes(spec, state) is not None
                    )
                )
            ]
        else:
            with self._lock:
                waiting = [
                    road for road, (task, _, _) in self._waiting.items() if task == str(task_id)
                ]
                placeless = sorted(self._placeless - set(waiting))
            # A road waiting on its own Task goes on at that Task's end; a road the queue
            # refused goes on at any Task event, since a start or a cancel frees a place too.
            if waiting and self._running(str(task_id)):
                waiting = []
            due = waiting + placeless
        for road_id in due:
            self.advance(road_id)

    def place_freed(self) -> None:
        """A queued Task started, so a waiting place is free: each road the queue refused goes
        on; one that meets a full queue again waits for the next start."""
        with self._lock:
            placeless = sorted(self._placeless)
        for road_id in placeless:
            self.advance(road_id)

    def prepared_bundle(self, folder: str) -> AgentBundleRecord | None:
        """An open road's sealed binding at the selected workspace's place."""
        bundles = None if self._bundle_owner is None else self._bundle_owner()
        if bundles is None:
            return None
        state = self.ledger.located("evidence-review", folder, self._workspace())
        return self._checkpoint_bundle(state, bundles, folder)

    @staticmethod
    def _checkpoint_bundle(
        state: RoadState | None, bundles: _RoadBundleBindings, folder: str
    ) -> AgentBundleRecord | None:
        if state is None or state.checkpoint is None:
            return None
        refs = state.checkpoint[3] or {}
        for row in (*refs.get("analyst_bundles", ()), refs.get("cro_bundle") or {}):
            if row.get("bundle_directory") and _folder_key(row["bundle_directory"]) == _folder_key(
                folder
            ):
                if reference := row.get("bundle_reference"):
                    return bundles.bundle_by_reference(reference)
                return bundles.agent_bundle(folder)
        return None

    def answer_received_elsewhere(self, bundle: AgentBundleRecord) -> bool:
        """A later copy cannot submit a bundle the road received from another place."""
        return bundle.role in {"ANALYST", "CRO"} and self.ledger.answer_received_elsewhere(
            bundle.bundle_directory, self._workspace()
        )

    def holding(self, folder: str) -> tuple[str, int] | None:
        """The unended road held at a checkpoint that names this answer folder, and which an
        `answers` step continues, with that checkpoint's seq: its answers are the road's to
        file."""
        named = _folder_key(folder)
        for road_id in self.ledger.unended():
            state = self.ledger.read(road_id)
            if state is None or state.checkpoint is None:
                continue
            spec = self.specs.get(state.road)
            folders = (state.checkpoint[3] or {}).get("answer_folders") or ()
            if (
                spec is not None
                and _resumes(spec, state) is not None
                and named in {_folder_key(str(each)) for each in folders}
            ):
                return road_id, state.checkpoint[0]
        return None

    def receive(
        self,
        road_id: str,
        checkpoint: int,
        folder: str,
        digest: str,
        submitter: Mapping[str, str],
        *,
        accepted: bool = False,
    ) -> bool:
        """Keep an answer in the road's inbox and let the road file it on the activity's wake
        thread: the submitter never waits on the workspace's gate.

        Kept only while the road is still held at `checkpoint` and only when the folder holds
        that answer now, read under the owner's lock: that one observation decides between a
        replay and an append. An answer its thread `accepted`, which ends its key, is kept as
        that observation read it, and the road files that one. A replay of an answer received
        before is acknowledged and moves nothing back; any other answer is not the road's
        (False)."""
        named = _folder_key(folder)
        with self._lock, self.ledger._log().unit():
            state = self.ledger.read(road_id)
            if (
                state is None
                or state.ended is not None
                or state.checkpoint is None
                or state.checkpoint[0] != checkpoint
            ):
                return False
            workspace = self._workspace()
            bundles = self.ledger._bundles
            sealed = named if bundles is None else _folder_key(bundles.sealed_directory(folder))
            if self.ledger.answer_received_elsewhere(sealed, workspace):
                raise ValueError("agent_bundle.answer_settled")
            now = folder_answer(folder)
            if now is not None and now[1] == digest:
                if state.inbox.get(named) != digest:
                    kept = now[0] if accepted else None
                    self.ledger.answered(
                        road_id, sealed, digest, submitter, kept, workspace=workspace
                    )
            elif digest not in state.received.get(named, frozenset()):
                return False
        # The answer is a helper's; the session it works for waits for it in its own turn.
        if (observer := self.operations.observer) is not None and (
            agent_app(state.requester.get("agent_vendor")).behavior.track_session_requests
        ):
            observer.session_worked(
                state.requester["agent_session"], state.requester.get("agent_vendor")
            )
        self._queue_advance(road_id)  # a replay too: the road files what it holds once free
        return True

    # ------------------------------------------------------------ the advance

    def _road_lock(self, road_id: str) -> Lock:
        with self._lock:
            return self._road_locks.setdefault(road_id, Lock())

    def _running(self, task_id: str) -> bool:
        return bool(self.operations.dispatcher.status(UUID(task_id)).lifecycle in self._live)

    def advance(self, road_id: str) -> dict[str, Any] | None:
        """Walk the road under its lock until it answers, or stops at a running Task or a full
        queue (None): the wake thread's walk, after a Task event, a start or the Host's start.
        A cancel asked while it walked ends the road once it lets go."""
        try:
            with self._road_lock(road_id):
                with self._lock:  # every call whose ticket is issued by now: this walk reads it
                    covers = self._issued.get(road_id, 0)
                answer = self._advanced(road_id)
                if answer is not None:  # a walk stopped at a Task or a full queue answers no call
                    with self._lock:
                        self._walked[road_id] = max(self._walked.get(road_id, 0), covers)
                    EVENTS.publish((_SUBJECT, road_id))
                return answer
        finally:
            self._cancel_deferred(road_id)

    def _advanced(self, road_id: str) -> dict[str, Any] | None:
        """The walk, under the road's lock. A road already stopped at a Task that still runs is
        not walked again: that Task's end continues it, and a second walk would ask its step
        again while it runs. One that ended without succeeding is the road's answer."""
        state = self.ledger.read(road_id)
        if state is None or state.ended is not None:
            return None if state is None else self._ended(state)
        with self._lock:
            stopped_at, at_step, carried = self._waiting.get(road_id) or (None, None, None)
        if stopped_at is not None and self._running(stopped_at):
            return None
        spec = self.specs.get(state.road)
        if spec is None or self._retired(state):
            return refused(f"road.version_retired:{state.road}")
        inputs = self._walk_inputs(spec, state.inputs)
        if (elsewhere := self._held_elsewhere(state)) is not None:
            return elsewhere
        held, start = state.checkpoint, _resumes(spec, state)
        if held is not None and (_stops(spec, held) or (held[1] in _HELD and start is None)):
            return _answer(state, held, spec)  # the agent's decision moves it
        if (
            stopped_at is not None
            and at_step is not None
            and carried is None
            and (failed := self._failed(state, spec, stopped_at, at_step)) is not None
        ):
            return failed
        if state.advancing and held is not None:
            self._take_up(state, spec, held)
        owned: set[str] = set()
        placed = False
        kept = dict(state.kept)
        judged: tuple[dict[str, Any], RoadWalk] | None = None
        for _turn in range(_TURNS):
            walk = RoadWalk(
                inputs,
                spec.walk(self.operations, inputs, state.caller, state.requester),
                held=(held[3] or {}) if start is not None and held is not None else {},
                inbox=state.inbox,
                accepted=state.accepted,
                submitters=state.submitters,
                take=lambda key: self.take(road_id, key),
                filed=self._filed.setdefault(road_id, {}),
                kept=dict(kept),
                last=state.last,
            )
            token = ROAD_STEP.set(RoadStepContext(road_id, state.analyst_reads))
            try:
                if carried is None:
                    final = _walk_steps(spec, walk, start or 0)
                else:
                    walk.state["step"] = at_step
                    final = carried
                kind, code = answer_of(final)
                if kind == "CARRIED_FORWARD":
                    carried = final
                    final = walk.chain.carried_review(final)
                    kind, code = answer_of(final)
            finally:
                ROAD_STEP.reset(token)
            if final.get("status") == WAITING:
                if final.get("waiting_task_id") is None:  # its inbox waits: an answer moves it
                    if judged is not None:  # an answer is still to come: the caller's step
                        return self._answered(state, "JUDGEMENT", None, *judged, spec)
                    # Nothing runs for it: a call is answered its checkpoint at once.
                    held_at = state.checkpoint
                    return None if held_at is None else _answer(state, held_at, spec)
                task, at_step = str(final["waiting_task_id"]), str(walk.state["step"])
                with self._lock:
                    self._waiting[road_id] = (task, at_step, carried)
                if self._running(task):  # its end continues the road
                    return None
                if carried is None and (failed := self._failed(state, spec, task, at_step)):
                    return failed
                continue
            reaction = None if code is None else spec.way_on.get(code.partition(":")[0])
            if (
                kind == "REFUSED"
                and reaction == "WAIT_FOR_THE_GATE"
                and (seen := self.operations.observer) is not None
            ):
                with self._lock:
                    self._waiting.pop(road_id, None)
                    self._placeless.discard(road_id)
                seen.queue_road_advance_at_release(road_id)
                return None
            if kind == "REFUSED" and reaction in ("WAIT_FOR_A_PLACE", "WAIT_FOR_ANSWER_ADMISSION"):
                with self._lock:
                    self._placeless.add(road_id)
                if placed:  # still full once it is registered: a Task's end continues it
                    if reaction == "WAIT_FOR_ANSWER_ADMISSION" and (
                        seen := self.operations.observer
                    ):
                        seen.queue_road_advance_at_release(road_id)  # and the gate's release
                    return None
                placed = True
                continue
            if kind == "REFUSED" and reaction == "WALK_AGAIN" and code not in owned:
                owned.add(cast(str, code))
                continue
            if kind == "REFUSED" and reaction == "END":
                owed = cast(dict[str, Any], final.get("next_requests") or {})
                return self._answered(state, "ENDED", code, final, walk, spec, refused=owed)
            on = _answers_in(spec, state, walk, final) if kind == "JUDGEMENT" else None
            if judged is None and on is not None:
                # Every answer it names is in: its answers step files them in this walk, from its
                # own read, and only an answer still missing there hands the step to the caller.
                (held, start), judged, kept = on, (final, walk), dict(walk.kept)
                continue
            return self._answered(state, kind, code, final, walk, spec)
        stopped = {"status": "REFUSED", "failure_code": "road.no_answer"}
        return self._answered(state, "REFUSED", "road.no_answer", stopped, walk, spec)

    def _take_up(
        self, state: RoadState, spec: RoadSpec, held: tuple[int, str, str, dict[str, Any] | None]
    ) -> None:
        """At a caller's accepted retry, the interrupted Task its step stopped at resumed by the
        recovery's own owner, so the walk joins it. One not resumed is answered by the walk, as
        its status says."""
        refs, interrupted = held[3] or {}, TaskLifecycle.RECOVERY_REQUIRED
        if refs.get("lifecycle") != interrupted.value or (
            self.operations.dispatcher.status(UUID(refs["task_id"])).lifecycle is not interrupted
        ):
            return
        chain = spec.walk(self.operations, state.inputs, state.caller, state.requester)
        chain.send(held[2] + "_recovery", {"operation": "RECOVER", "task_id": refs["task_id"]})

    def _failed(
        self, state: RoadState, spec: RoadSpec, task: str, step: str
    ) -> dict[str, Any] | None:
        """A Task the road waited on that ended without succeeding, answered as its step's stop
        (None once it succeeded): a blocked install's remedy is its caller's step, so the road
        never walks that step again on its own wake, which would admit the Task again. A Task the
        road was given that will never finish ends the road: no walk of it moves that Task, and
        the road takes no other in its place."""
        if self.operations.dispatcher.status(UUID(task)).lifecycle is TaskLifecycle.SUCCEEDED:
            return None
        inputs = self._walk_inputs(spec, state.inputs)
        walk = RoadWalk(
            inputs,
            spec.walk(self.operations, inputs, state.caller, state.requester),
            kept=dict(state.kept),
            last=state.last,
        )
        walk.state["step"] = step
        ended = walk.chain.send(step + "_task", {"operation": "STATUS", "task_id": task})
        final = walk.chain.stop(step, ended)
        kind, code = answer_of(final)
        if task in state.inputs.values() and never_finishes(ended):
            ways = ended.get("next_requests") or {}
            # The Task in its place, once one is; the plan that leads to one until then.
            way = next((name for name in ("successor", "replan") if ways.get(name)), None)
            owed = {way: ways[way]} if way else {}
            return self._answered(state, "ENDED", code, final, walk, spec, refused=owed)
        return self._answered(state, kind, code, final, walk, spec)

    def _answered(
        self,
        state: RoadState,
        kind: AnswerKind,
        code: str | None,
        final: dict[str, Any],
        walk: RoadWalk,
        spec: RoadSpec,
        *,
        refused: Mapping[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Commit this walk's answer and wake the agent once. With `refused`, the road ends
        refused, owing its caller those requests (`_ended`): REFUSED where its spec ends it at
        this code, else REFUSED_AT_START."""
        step = str(walk.state["step"])
        refs = {**spec.refs(final), **({"failure_code": code} if code else {})}
        if walk.kept:
            refs["kept"] = dict(walk.kept)
        if refused is not None:
            refs["next_requests"] = dict(refused)
        held_at = state.checkpoint
        checkpoint = None
        with self._lock:
            if not state.advancing:
                latest = self.ledger.read(state.road_id)
                if latest is not None and latest.advancing:
                    return None  # a retry was accepted after this replay read the road
            self._waiting.pop(state.road_id, None)
            self._placeless.discard(state.road_id)
            if held_at is not None and (held_at[1], held_at[2], held_at[3]) == (kind, step, refs):
                if state.advancing:
                    self.ledger.settled(state.road_id)
                return _answer(state, held_at, spec)
            if kind == "ENDED":
                ends = spec.way_on.get(str(code).partition(":")[0]) == "END"
                outcome = "ENDED" if refused is None else REFUSED if ends else REFUSED_AT_START
                self.ledger.ended(state.road_id, outcome, {"step": step, **refs})
            else:
                seq = self.ledger.checkpoint(state.road_id, kind, step, refs)
                checkpoint = (seq, kind, step, refs)
            current = self.ledger.read(state.road_id) or state
            if checkpoint is not None:
                answer = _answer(state, checkpoint, spec)
            else:
                answer = self._ended(current)
            # A call that waits on this answer reads it under the same lock: never before its wake
            # is there for that read to settle.
            self._wake(current, kind, answer)
        return answer

    def _decide(
        self,
        state: RoadState,
        checkpoint: int | None,
        decision: Mapping[str, Any],
        requester: Mapping[str, str],
    ) -> dict[str, Any] | None:
        """Record the decision against the checkpoint the caller names; the same decision sent
        again is replayed, and one naming a checkpoint the road has moved on from is refused."""
        if checkpoint is None:
            return refused("road.no_checkpoint")
        if checkpoint in state.decisions:
            same = state.decisions[checkpoint] == dict(decision)
            return None if same else refused("road.checkpoint_moved")
        held_at = state.checkpoint
        if state.advancing or held_at is None or held_at[0] != checkpoint:
            return refused("road.checkpoint_moved")
        self.ledger.decided(state.road_id, checkpoint, decision, requester)
        return None

    def asks(self, road_id: str, question_id: str) -> bool:
        """Whether the road stands now at the checkpoint asking that question: not ended,
        cancelled or moved on."""
        with self._lock:
            state = self.ledger.read(road_id)
            held = _person_question(state) if state is not None else None
            return held is not None and held[1] == question_id

    @contextmanager
    def hold_person_question(self, road_id: str, question_id: str) -> Iterator[RoadState | None]:
        """Hold the exact checkpoint while its relayed answer is written and committed."""
        with self._lock:
            state = self.ledger.read(road_id)
            held = _person_question(state) if state is not None else None
            yield state if held is not None and held[1] == question_id else None

    def dispatch_accepted_analysts(
        self, state: RoadState, question_id: str, count: int, vendor: str | None
    ) -> dict[str, Any]:
        """Release already prepared briefs under the held question after consent settles."""
        assert state.checkpoint is not None
        seq, _, step, original = state.checkpoint
        spec = self.specs.get(state.road)
        if spec is None or state.version != spec.version or not original:
            return {}
        bundles = original.get("analyst_bundles") or ()
        if not bundles or len(bundles) != count:
            return {}
        action = "DISPATCH_ANALYSTS"
        refs = {
            **{
                key: value
                for key, value in original.items()
                if key not in {"person_questions", "ask_now"}
            },
            "analyst_reads": "SUBAGENTS",
            "next_action": action,
            "detail": REVIEW_DETAIL[action],
        }
        self.ledger.decided(
            state.road_id,
            seq,
            {"question_id": question_id, "analyst_reads": ["SUBAGENTS", count]},
            state.requester,
        )
        checkpoint = self.ledger.checkpoint(state.road_id, "JUDGEMENT", step, refs)
        EVENTS.publish((_SUBJECT, state.road_id))
        return {
            "road_id": state.road_id,
            "checkpoint_seq": checkpoint,
            "checkpoint": _analyst_checkpoint(refs),
            "next_action": action,
            "next_command": analyst_dispatch_invocation(vendor),
        }

    def _awaited(
        self, road_id: str, seen: int, ticket: int | None, deadline: float, past: int | None = None
    ) -> dict[str, Any]:
        """Hold the call on the road's own events until it answers past `seen`, or a walk that
        covers the call's `ticket` answers, or the call's deadline. A call that named the
        checkpoint it holds (`past`) is answered only past it: a walk that answers that
        checkpoint again does not end it, unless that walk, or the one a ticketless call joined,
        settles there with the next move its caller's (a step that refuses the same way again):
        that call answers the stall at once (`_owed`). Briefs whose every answer is in are no
        answer to any call: the walk that files them is still to come or to end (`_all_in`).

        The road and the walks' cover are one observation under the owner's lock: a covering walk
        records its answer before it raises the cover, so a covered call reads that answer."""

        def observed() -> tuple[RoadState | None, bool, bool]:
            with self._lock:
                state = self.ledger.read(road_id)
                walked = ticket is not None and self._walked.get(road_id, 0) >= ticket
                settled = ticket is None and state is not None and not state.advancing
                stalled = (
                    (walked or settled)  # its own walk, or the one it joined, settled
                    and past is not None
                    and state is not None
                    and not state.advancing
                    and state.checkpoint is not None
                    and state.checkpoint[0] == past
                    and next_mover(self.specs.get(state.road), state) == "CALLER"
                )
            # A settled walk without an answer does not end the caller's wait.
            covered = (
                (walked or settled)
                and past is None
                and state is not None
                and state.checkpoint is not None
            )
            done = covered or stalled or _moved_past(state, seen)
            if done and state is not None and self._all_in(state):
                done = state.checkpoint is not None and state.checkpoint[1] == "REFUSED"
            return state, done, stalled

        with EVENTS.subscribed((_SUBJECT, road_id)) as moved:
            heard, (state, done, stalled) = 0, observed()
            while not done and (left := deadline - monotonic()) > 0:
                with suppress(EventDeadline):
                    heard = moved.wait(heard, timeout=left, what=f"road {road_id}")
                state, done, stalled = observed()
        if state is not None and next_mover(self.specs.get(state.road), state) == "NOBODY":
            return self._ended(state)
        if stalled and state is not None and state.checkpoint is not None:
            return self._owed(state, state.checkpoint, past)
        if state is not None and state.checkpoint and done:
            return _answer(state, state.checkpoint, self.specs.get(state.road))
        if (
            past is None
            and state is not None
            and state.checkpoint
            and self._holds(state)
            and not self._all_in(state)
        ):
            return _answer(
                state, state.checkpoint, self.specs.get(state.road)
            )  # still there: its briefs and what came in
        return self._still_running(road_id, past=past)

    def _retired(self, state: RoadState) -> bool:
        """Whether an unended road is of a version this release has not: nobody moves it on."""
        spec = self.specs.get(state.road)
        return state.ended is None and (spec is None or spec.version != state.version)

    def _all_in(self, state: RoadState) -> bool:
        """Whether every answer the checkpoint names is in, so that the work it offers is done
        and paid for, and the Host files it."""
        held, spec = state.checkpoint, self.specs.get(state.road)
        return (
            state.ended is None
            and held is not None
            and spec is not None
            and _resumes_at(spec, held) is not None
            and bool((held[3] or {}).get("answer_folders"))
            and not _awaited_folders(state, held)
        )

    def _holds(self, state: RoadState) -> bool:
        """The road waits at its checkpoint for the agent: a decision, or answers to file."""
        held, spec = state.checkpoint, self.specs.get(state.road)
        return held is not None and (
            held[1] in _HELD
            or _stops(spec, held)
            or (spec is not None and _resumes(spec, state) is not None)
        )

    def _accepted_receipts(
        self, state: RoadState, held_at: tuple[int, str, str, dict[str, Any] | None]
    ) -> tuple[RoadState, list[tuple[str, str]]]:
        """Each answer the checkpoint still awaits that the road received before it kept
        accepted answers (its receipt has no text), asked of its owner by the digest the road
        received (`RoadSpec.accepted_answer`). One its key ended on, as the owner kept it, is
        recorded as the road keeps an accepted answer, so the road files it and never owes that
        ended key; one the owner kept by its digest alone is returned, (folder, digest), to be
        refused by name. Any other still waits for its own send. Under the owner's lock."""
        spec = self.specs.get(state.road)
        if spec is None or spec.accepted_answer is None:
            return state, []
        unkept: list[tuple[str, str]] = []
        recorded = False
        for folder in _awaited_folders(state, held_at):
            key = _folder_key(folder)
            if (digest := state.inbox.get(key)) is None:
                continue  # never received: its reader sends it
            ended, answer = spec.accepted_answer(self.operations, folder, digest)
            if not ended:
                continue
            if answer is None or answer_digest(answer_read(answer)[0]) != digest:
                unkept.append((folder, digest))
                continue
            submitter = state.submitters.get(key, {})
            self.ledger.answered(state.road_id, key, digest, submitter, answer)
            recorded = True
        return (self.ledger.read(state.road_id) or state) if recorded else state, unkept

    def _unkept(
        self,
        state: RoadState,
        held_at: tuple[int, str, str, dict[str, Any] | None],
        unkept: list[tuple[str, str]],
    ) -> dict[str, Any]:
        """The checkpoint refused by name for each accepted answer no record holds: its folder
        and the digest its key accepted, the way on that answer written back to the folder, and
        the run that files it then; never the send its ended key refuses."""
        answer = _answer(state, held_at, self.specs.get(state.road))
        restore = [{"bundle_directory": f, "answer_digest": d} for f, d in unkept]
        run: dict[str, Any] = {"operation": "ROAD_RUN", "road_id": state.road_id}
        run["road_checkpoint"] = held_at[0]
        return {
            **answer,
            **refused(_UNKEPT),
            "accepted_answers": restore,
            "next_requests": {"run": run},
        }

    def _owed(
        self,
        state: RoadState,
        held_at: tuple[int, str, str, dict[str, Any] | None],
        past: int | None,
    ) -> dict[str, Any]:
        """A checkpoint whose next move is its caller's, answered at once with the steps owed.
        A call that names this very checkpoint has read it already and asked again without
        them: a named stall that offers only those steps, each answer still missing among them,
        never the run it repeated."""
        if past != held_at[0]:
            return _answer(state, held_at, self.specs.get(state.road))
        answer = _answer(state, held_at, self.specs.get(state.road), missing=True)
        owed = {name: v for name, v in answer["next_requests"].items() if name != "run"}
        return {
            **answer,
            "status": "REFUSED",
            "failure_code": _STALLED,
            "stalled_at": held_at[1],
            "next_requests": owed,
        }

    def asked(self, answer: dict[str, Any]) -> dict[str, Any]:
        """A person's decision with what the person reads beside its question (`RoadSpec.asked`),
        read now on the chain the road's walk issues its requests on, as its requester; any other
        answer as it is."""
        spec = self.specs.get(str(answer.get("road")))
        if answer.get("status") != "PERSON_DECISION" or spec is None or spec.asked is None:
            return answer
        state = self.ledger.read(str(answer["road_id"]))
        assert state is not None  # the answer was just read from it
        chain = spec.walk(self.operations, state.inputs, state.caller, state.requester)
        held = answer["checkpoint"]
        return {**answer, "checkpoint": {**held, **spec.asked(chain, held)}}

    def _wake(self, state: RoadState, kind: str, answer: Mapping[str, Any]) -> None:
        """Queue the road's Codex wake once, at the answer it waits for: a Host-authored line on
        the activity's wake sender, through the Host's own Codex. A refusal's line names the
        requests it owes before its retry, since a bare run there walks the refused step again.
        Under the owner's lock, on the state read with that answer, so a wake registered while its
        walk ran counts."""
        observer, thread = self.operations.observer, (state.wake or {}).get("thread")
        if observer is None or not thread:
            return
        line = (
            f"The road {state.road} reached {kind}. "
            f"Read it with: alphalattice road run --road-id {state.road_id}"
        )
        if (outcome := answer.get("outcome")) in {REFUSED_AT_START, REFUSED}:
            owed = [
                command(request, prefix=("alphalattice",))
                for request in answer["next_requests"].values()
            ]
            line = (
                f"The road {state.road} ended {outcome} ({answer['failure_code']}): "
                + (
                    "the Task it was given was refused at its start and will never run."
                    if outcome == REFUSED_AT_START
                    else str(answer["detail"])
                )
                + (f" Send: {'; '.join(owed)}." if owed else "")
            )
        elif kind == "REFUSED":
            owed = [
                command(request, prefix=("alphalattice",))
                for name, request in answer["next_requests"].items()
                if name != "run"
            ]
            if state.checkpoint and _stops(self.specs.get(state.road), state.checkpoint):
                line = (
                    f"The road {state.road} stopped ({answer['failure_code']}). "
                    f"Read it with: alphalattice road run --road-id {state.road_id}"
                )
            else:
                line = (
                    f"The road {state.road} reached REFUSED ({answer['failure_code']}). "
                    + (f"Send first: {'; '.join(owed)}. " if owed else "")
                    + f"Then try it again: alphalattice road run --road-id {state.road_id}"
                )
        goal, checkpoint = state.requester.get("goal_id"), answer.get("checkpoint_seq")
        wake = RoadWake(
            str(thread), line, checkpoint, goal, vendor=(state.wake or {}).get("vendor")
        )
        observer.queue_road_wake(state.road_id, wake)

    def _still_running(
        self, road_id: str, *, waked: bool = False, past: int | None = None
    ) -> dict[str, Any]:
        state = self.ledger.read(road_id)
        with self._lock:
            task = (self._waiting.get(road_id) or (None, None))[0]
        run = {
            "operation": "ROAD_RUN",
            "road_id": road_id,
            **({"road_checkpoint": past} if past is not None else {}),
        }
        return {
            "status": "STILL_RUNNING",
            "wait_status": "STILL_RUNNING",
            "road_id": road_id,
            "road": None if state is None else state.road,
            **({"running_task_id": task} if task is not None else {}),  # a walk elsewhere: none
            **({"wake": "REGISTERED"} if waked else {}),
            "next_requests": {"run": run},
        }

    def _ended(self, state: RoadState) -> dict[str, Any]:
        refs = state.ended_refs or {}
        answer: dict[str, Any] = {
            "status": "ENDED",
            **_checkpoint_offer(refs),
            "road_id": state.road_id,
            "road": state.road,
            "outcome": state.ended,
            "checkpoint": refs,
        }
        if summary := refs.get("summary"):
            answer["summary"] = summary
            answer["checkpoint"] = {
                name: value for name, value in refs.items() if name != "summary"
            }
        if state.ended in {REFUSED_AT_START, REFUSED}:  # its caller's way on, outside the road
            answer |= {
                "failure_code": refs.get("failure_code"),
                "detail": REFUSED_AT_START_DETAIL
                if state.ended == REFUSED_AT_START
                else refs.get("detail"),
                "next_requests": dict(refs.get("next_requests") or {}),
            }
        if offer := reflection_offer("road_id", state.road_id):
            answer["next_requests"] = {**answer.get("next_requests", {}), **offer}
        return answer


def never_finishes(status: Mapping[str, Any]) -> bool:
    """Whether a Task's STATUS answer names one that no request moves any more. One is refused at
    its start for good: BLOCKED, it never ran (`running_since`), and its owner's code is one that
    ends a start (`START_REFUSALS`). The other is a dated update cancelled, or one stopped whose
    day another Task has published since. A lost store's Task listed again is BLOCKED and never
    ran too, and keeps its own way on."""
    done = (status.get("attention") or {}).get("resolution") == "SUCCESSOR_SUCCEEDED"
    if done or status.get("lifecycle") == TaskLifecycle.CANCELLED.value:
        return status.get("task_kind") == ADVANCEMENT_TASK_KIND
    return (
        status.get("lifecycle") == TaskLifecycle.BLOCKED.value
        and "running_since" in status
        and status["running_since"] is None
        and status.get("latest_failure_code") in START_REFUSALS
    )


def _blocked(held: tuple[int, str, str, dict[str, Any] | None]) -> bool:
    """A checkpoint that answered a Task that blocked, which only its caller's step moves on."""
    return (held[3] or {}).get("lifecycle") == TaskLifecycle.BLOCKED.value


def _waits_on_its_task(state: RoadState, refs: Mapping[str, Any]) -> bool:
    """Whether a stop is at a Task no walk moves: one its owner does not resume as it stands, or
    one the road was given, stopped for its own way on. An interrupted one is resumed by the
    retry (`Roads._take_up`), and one the road admits itself, by its step."""
    return bool(refs.get("resume_refusal")) or (
        refs.get("lifecycle") in _MOVED_BY_ITS_OWN_WAY
        and refs.get("task_id") in state.inputs.values()
    )


def _stops(spec: RoadSpec | None, held: tuple[int, str, str, dict[str, Any] | None]) -> bool:
    """A terminal refusal stays readable at its checkpoint."""
    code = (held[3] or {}).get("failure_code")
    return held[1] == "REFUSED" and spec is not None and spec.way_on.get(code) == "STOP"


def _walk_steps(spec: RoadSpec, walk: RoadWalk, start: int = 0) -> dict[str, Any]:
    """Run the steps in order from `start`; the first that answers ends the walk."""
    for step in spec.steps[start:]:
        walk.state["step"] = step.name
        try:
            final = step.run(walk)
        except ValueError as error:  # a folder it would write outside the workspace, refused
            if not str(error).startswith(FOLDER_OUTSIDE):
                raise
            return {"status": "REFUSED", "failure_code": FOLDER_OUTSIDE}
        if final is not None:
            return final
    return {"status": "REFUSED", "failure_code": "road.no_answer"}


def _person_question(state: RoadState) -> tuple[int, str] | None:
    """The question this road can still take an answer to."""
    held = state.checkpoint
    if state.ended is not None or state.advancing or held is None:
        return None
    question_id = _person_question_id(held)
    return (held[0], question_id) if question_id is not None else None


def _person_question_id(held: tuple[int, str, str, dict[str, Any] | None]) -> str | None:
    """The exact question named by a person-decision checkpoint."""
    if held[1] != "PERSON_DECISION":
        return None
    questions = (held[3] or {}).get("person_questions") or ()
    if len(questions) != 1 or not (question_id := questions[0].get("question_id")):
        return None
    return str(question_id)


def _resumes(spec: RoadSpec, state: RoadState) -> int | None:
    """The `answers` step a held checkpoint goes on at, filing the answers the road receives:
    the one after a JUDGEMENT's step, or the same step when its owner asked for corrections.
    None where the agent's decision moves the road."""
    return None if state.checkpoint is None else _resumes_at(spec, state.checkpoint)


def _resumes_at(spec: RoadSpec, held: tuple[int, str, str, dict[str, Any] | None]) -> int | None:
    """`_resumes` for one checkpoint."""
    names = [step.name for step in spec.steps]
    at = names.index(held[2]) if held[2] in names else len(names)
    if held[1] == "JUDGEMENT":
        at += 1
    elif (held[1], (held[3] or {}).get("failure_code")) != ("REFUSED", _CORRECTIONS):
        return None
    return at if at < len(names) and spec.steps[at].kind == "answers" else None


def folder_answer(
    folder: str, *, raise_unreadable: bool = False
) -> tuple[dict[str, Any], str] | None:
    """Read a bundle's answer and its digest, optionally distinguishing unreadable from absent."""
    try:
        document = json.loads((Path(folder) / "answer.json").read_bytes())
        if raise_unreadable and not isinstance(document, dict):
            raise ValueError("The bundle's answer is not an object.")
        held_answer, _read = answer_read(document)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        if raise_unreadable:
            raise
        return None
    return document, answer_digest(held_answer)


def _folder_key(folder: str) -> str:
    """One spelling of an answer folder, as the inbox keys it."""
    return os.path.normcase(os.path.abspath(folder))


def _answer_places(refs: Mapping[str, Any]) -> set[str]:
    folders = (Path(folder) for folder in refs.get("answer_folders") or ())
    places = {str(place) for folder in folders for place in (folder, folder.parent)}
    if collection := refs.get("analyst_collection"):
        places.add(collection)
    return {_folder_key(place) for place in places}


def _moved_past(state: RoadState | None, seen: int) -> bool:
    """The road ended, or answered at a checkpoint later than `seen`."""
    return state is not None and (
        state.ended is not None or bool(state.checkpoint and state.checkpoint[0] > seen)
    )


def _awaited_folders(
    state: RoadState, held: tuple[int, str, str, dict[str, Any] | None]
) -> list[str]:
    """The answer folders a checkpoint names whose answer the road has not received as the
    folder holds it now: none written yet, never sent, or rewritten after it was sent. One its
    thread accepted is in whatever the folder holds now: its key ended, so no rewrite of it is
    ever owed or admitted, and the road files the answer it kept (`RoadState.accepted`)."""
    return [
        str(each)
        for each in (held[3] or {}).get("answer_folders") or ()
        if (key := _folder_key(str(each))) not in state.accepted
        and (
            key not in state.inbox
            or (now := folder_answer(str(each))) is None
            or state.inbox[key] != now[1]
        )
    ]


def _answers_in(
    spec: RoadSpec, state: RoadState, walk: RoadWalk, final: Mapping[str, Any]
) -> tuple[tuple[int, str, str, dict[str, Any]], int] | None:
    """A JUDGEMENT this walk reached whose every answer folder is in the road's inbox (a date
    briefed beside the book, answered in the book's round): the checkpoint its `answers` step
    goes on from in this walk, and that step, which reads and files them (`next_mover`: the
    Host's move, never a caller's). Read from the inbox alone; the answers step's own read of
    them decides. None while a folder has nothing received."""
    refs = spec.refs(final)
    held = (0, "JUDGEMENT", str(walk.state["step"]), refs)
    folders = refs.get("answer_folders") or ()
    if (at := _resumes_at(spec, held)) is None or not folders:
        return None
    return (held, at) if all(_folder_key(str(f)) in state.inbox for f in folders) else None


def next_mover(spec: RoadSpec | None, state: RoadState) -> Mover:
    """Who moves the road on from where it stands, read from `_NEXT_MOVER`: the Host while it
    advances, and at a checkpoint whose `answers` step has every answer it awaits."""
    if state.ended is not None:
        return _NEXT_MOVER["ENDED"][0]
    held = state.checkpoint
    if held is None or state.advancing:
        return _NEXT_MOVER["STILL_RUNNING"][0]
    if (
        spec is not None
        and _resumes_at(spec, held) is not None
        and not _awaited_folders(state, held)
    ):
        return _NEXT_MOVER["STILL_RUNNING"][0]  # every answer it awaits is in: its walk files them
    return _NEXT_MOVER[held[1]][0]


def _next_requests(
    state: RoadState,
    held_at: tuple[int, str, str, dict[str, Any] | None],
    spec: RoadSpec | None,
    awaited: list[str],
    missing: bool,
) -> dict[str, Any]:
    """The step `_NEXT_MOVER` names the checkpoint's mover owes, then the run that reads past it.
    ANSWERS are its readers' to send, each by its bundle's own route, which the road receives as
    its thread accepts it: the caller owes only the run, and, once that run finds an answer an
    `answers` step still awaits (`missing`), that answer sent into the road from its folder
    (`bundle submit`). RELAY, the person's word on the question. A refusal owes the requests its
    step's own answer named, then those its code names (`RoadSpec.owed`), then the run, which
    walks the refused step again, an interrupted Task resumed (`Roads._take_up`)."""
    seq, kind, _step, refs = held_at
    run: dict[str, Any] = {"operation": "ROAD_RUN", "road_id": state.road_id}
    owed: dict[str, Any] = {}
    mover, step = _NEXT_MOVER[kind]
    if mover == "CALLER" and step == "ANSWERS" and missing:
        for at, folder in enumerate(awaited, start=1):
            owed[f"answer_{at}"] = {
                "operation": "AGENT_ANSWER_SUBMIT",
                "bundle_directory": folder,
                "agent_answer": None,  # the folder's answer.json, as `--file` reads it
            }
    elif mover == "CALLER" and step == "RELAY":
        for question in (refs or {}).get("person_questions") or ():
            if (bundles := question.get("analyst_reads_bundles")) is not None:
                owed["relay"] = analyst_relay(question, bundles)
    elif kind == "REFUSED" and spec is not None:
        code = str((refs or {}).get("failure_code") or "").partition(":")[0]
        named = (refs or {}).get("next_requests") or {}  # the step's own answer's way on
        owed.update({name: dict(sent) for name, sent in named.items() if name != "run"})
        owed.update({name: dict(sent) for name, sent in spec.owed.get(code, {}).items()})
    if kind in _HELD or (refs or {}).get("failure_code") == _CORRECTIONS:
        run["road_checkpoint"] = seq  # the run that reads past it, once its steps are sent
    return {**owed, "run": run}


def analyst_relay(question: Mapping[str, Any], bundles: int) -> dict[str, Any]:
    """The person's word on the question the checkpoint recorded, as its offer's relay sends
    it (`analyst_reads_offer`): the bundles it covers, the one method offered or the person's
    choice, and the question's code, id and words; their words are left to relay."""
    offered = list(question.get("choices") or ())
    return {
        "operation": "ANALYST_READS_SET",
        "analyst_reads_bundles": bundles,
        "analyst_reads_mode": offered[0] if len(offered) == 1 else None,
        "person_confirmation": {
            "question": question.get("words"),
            "question_code": question.get("code"),
            **({"question_id": qid} if (qid := question.get("question_id")) else {}),
            "words": None,  # the person's own, as they said them
        },
    }


def _analyst_checkpoint(checkpoint: dict[str, Any]) -> dict[str, Any]:
    """Project sealed Analyst bundles with their recorded packs and current dispatch words."""
    if (action := checkpoint.get("next_action")) in (
        "DISPATCH_ANALYSTS",
        "READ_EACH_BUNDLE_HERE",
    ):
        # Version-3 checkpoints keep their original bundles and recorded reading choice; one
        # sealed before packing reads as it ran, one Analyst a bundle.
        checkpoint = {**checkpoint, "detail": REVIEW_DETAIL[action]}
        checkpoint.pop("analyst_shares", None)
        if "analyst_packs" not in checkpoint:
            checkpoint["analyst_packs"] = [
                [str(bundle["bundle_directory"])]
                for bundle in checkpoint.get("analyst_bundles", ())
            ]
    return checkpoint


def _checkpoint_offer(checkpoint: dict[str, Any]) -> dict[str, Any]:
    """Lift the step the checkpoint recorded so it leads the answer, and before its detail what
    the step says of its subject (`says_first`)."""
    said = " ".join(filter(None, (checkpoint.get("says_first"), checkpoint.get("detail"))))
    offer = {
        key: value
        for key in ("next_action", "detail", "next_requests")
        if (value := said if key == "detail" else checkpoint.get(key))
    }
    if (
        offer.get("next_action") == "DISPATCH_ANALYSTS"
        and (requester := REQUEST_PROVENANCE.get()) is not None
        and (invocation := analyst_dispatch_invocation(requester.vendor))
    ):
        offer["next_command"] = invocation
    return offer


def _answer(
    state: RoadState,
    held_at: tuple[int, str, str, dict[str, Any] | None],
    spec: RoadSpec | None,
    missing: bool = False,
) -> dict[str, Any]:
    """The answer the agent acts on, read from its checkpoint: its kind, the next action and
    detail its checkpoint names, the step, the references under it, the seq a decision on it
    names and the steps its mover owes (`_next_requests`, `missing` once a run found answers
    still missing)."""
    seq, kind, step, refs = held_at
    checkpoint = refs or {}
    if kind == "JUDGEMENT":
        checkpoint = _analyst_checkpoint(checkpoint)
    awaited = (
        _awaited_folders(state, held_at)
        if spec is not None and _resumes_at(spec, held_at) is not None
        else []
    )
    if awaited and (packs := checkpoint.get("analyst_packs")):  # of these alone a reader is owed
        out = {_folder_key(folder) for folder in awaited}
        left = [[one for one in pack if _folder_key(str(one)) in out] for pack in packs]
        checkpoint = {**checkpoint, "analyst_packs": [pack for pack in left if pack]}
    requests = _next_requests(state, held_at, spec, awaited, missing)
    answer: dict[str, Any] = {
        "status": kind,
        **_checkpoint_offer(checkpoint),
        "road_id": state.road_id,
        "road": state.road,
        "step": step,
        "checkpoint_seq": seq,
        "checkpoint": checkpoint,
        "next_requests": requests,
    }
    in_the_way = checkpoint.get("failure_code") == FILE_IN_THE_WAY  # met again until it is moved
    if in_the_way or awaited or _waits_on_its_task(state, checkpoint):
        condition = "road.run_after_receipts" if awaited else "road.run_after_its_task"
        condition = "road.run_after_the_file_is_moved" if in_the_way else condition
        answer["next_templates"] = {
            "run": {"request": requests.pop("run"), "condition": worded(condition)}
        }
    if kind == "REFUSED":
        answer["failure_code"] = (refs or {}).get("failure_code") or "road.step_stopped"
        if answer["failure_code"] == "road.step_stopped":  # no answer named a code of its own
            held = refs or {}
            answer["stopped"] = {
                "step": step,
                "at": held.get("stopped_at") or step,
                "task_id": held.get("task_id"),
            }
    if folders := (refs or {}).get("answer_folders"):
        named = {_folder_key(str(folder)) for folder in folders}
        answer["answers_awaited"] = len(named)
        answer["answers_received"] = len(named & set(state.inbox))
    return answer


def route(call: WorkspaceOperationCall[Any]) -> dict[str, object]:
    """Serve ROAD_PROPOSE, ROAD_RUN and ROAD_CANCEL."""
    operations, request = call.operations, call.request
    owner: Roads = operations.roads
    try:
        match request.operation:
            case "ROAD_PROPOSE":
                assert request.road is not None
                folder = request.bundle_directory
                return owner.propose(
                    request.road,
                    request.road_inputs,
                    None if folder is None else str(folder),
                    caller=call.caller,
                )
            case "ROAD_RUN":
                wake = None
                if request.wake_thread is not None:
                    try:
                        vendor = wake_vendor(REQUEST_PROVENANCE.get(), request.wake_thread)
                    except ValueError:
                        return refused("local_client.codex_queue_unavailable")
                    wake = {"thread": request.wake_thread}
                    if vendor is not None:
                        wake["vendor"] = vendor
                answer = owner.run(
                    road=request.road,
                    given=request.road_inputs,
                    road_id=request.road_id,
                    decision=request.road_decision,
                    checkpoint=request.road_checkpoint,
                    wake=wake,
                    wait_seconds=request.wait_seconds,
                    caller=call.caller,
                    unasked=(sent := REQUEST_PROVENANCE.get()) is not None and sent.lead_step,
                )
                given = request.road_inputs or {}
                road_id = answer.get("road_id")
                state = None if road_id is None else owner.ledger.read(str(road_id))
                shown = (
                    {} if state is None else owner._shown(owner.specs.get(state.road), state.inputs)
                )
                if any(shown.get(k, v) != v for k, v in given.items()):
                    # A road joined on its selectors: its own inputs (its folder) are the answer's.
                    answer = {**answer, "road_inputs": shown}
                return owner.asked(answer)
            case "ROAD_CANCEL":
                assert request.road_id is not None
                return owner.cancel(request.road_id)
    except KeyError:
        return refused("road.unknown")
    except ValueError as error:
        code = str(error).partition(":")[0]
        if not code.startswith("road."):
            raise
        return refused(code)
    raise ValueError("road.operation_unknown")
