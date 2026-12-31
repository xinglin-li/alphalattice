"""Revisioned goals, the sessions bound to them and what was done under them, on the log."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path
from secrets import token_hex
from typing import Any, Final, NamedTuple, Protocol, cast
from uuid import UUID

from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo
from alphalattice.control.data_platform.data_decision_rule import (
    QUARANTINE,
    KeptListing,
    KeptObservations,
    KeptPanel,
    approved_audits,
    kept_listings,
    kept_observations,
    kept_panel,
)
from alphalattice.control.workspace_runtime.content_store import (
    ContentAddressedStore,
    ContentAddressedStoreError,
)
from alphalattice.control.workspace_runtime.verified_facts import full_proof
from alphalattice.foundation.data_layer.admit import text_secret, without_secrets
from alphalattice.foundation.data_layer.goal_files import GoalFolder
from alphalattice.foundation.data_layer.goal_record import (
    BOUND,
    FILED,
    PLACED,
    Entry,
    GoalRecord,
    Revision,
    session_key,
)
from alphalattice.foundation.data_layer.project import uuid7
from alphalattice.interface.local_application.cli_contract import refusal_words
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.goals import (
    Goal,
    GoalAcceptedAnswerContext,
    GoalDeclaration,
    GoalSession,
    is_first_use,
)
from alphalattice.interface.local_application.message_catalog import language_of
from alphalattice.interface.local_application.operations import GRAMMAR
from alphalattice.interface.local_application.thin_cli import workspace_connection_key
from alphalattice.kernel.config import AGENT_HOSTS
from alphalattice.kernel.door import DECISIONS_DATABASE, AnsweredQuestion, Decisions
from alphalattice.kernel.identity import integrity_blake3_canonical, is_blake3
from alphalattice.kernel.telemetry import resolved_input


class GoalRefusal(ValueError):
    """A Goal refusal carrying its already-read revision for an exact recovery offer."""

    def __init__(self, code: str, goal: Goal) -> None:
        """Keep the refusal's code and already-read revision for its recovery forms."""
        super().__init__(code)
        self.goal = goal


def session_work_declaration(operation: str, vendor: str) -> dict[str, object]:
    """The Host's automatic declaration, also identifying exact historical declarations."""
    command = GRAMMAR[operation]
    name = AGENT_HOSTS[vendor].title
    return {
        "title": f"{SESSION_WORK_TITLE}{command.noun} {command.verb}",
        "objective": (
            f"The work this {name} session began with `{command.noun} {command.verb}`: "
            f"{command.purpose}"
        )[:2400],
        "kind": "RESEARCH",
        "scope": "Opened by the Host at the session's first research request, which held no "
        "goal; the session may open its own goal to replace it.",
        "criteria": [
            {
                "criterion_id": "recorded",
                "text": "The session's requests, Tasks and results are recorded here.",
            }
        ],
    }


SESSION_WORK_TITLE = "Session work: "
_SESSION_WORK = re.compile(rf"{SESSION_WORK_TITLE}[a-z-]+ [a-z-]+")


def session_work_named(title: str | None) -> str | None:
    """The operation a title names as a session's own work; None for any other title."""
    command = (title or "").removeprefix(SESSION_WORK_TITLE)
    if command == title:
        return None
    return next((o for o, g in GRAMMAR.items() if f"{g.noun} {g.verb}" == command), None)


def opened_by_host(title: str | None) -> bool:
    """Whether a goal of this title is one the Host opened by itself for a session, the commands of
    earlier releases among them: what was done under it is its name, never this."""
    return title is not None and _SESSION_WORK.fullmatch(title) is not None


HOST_OPENED: Final = {"goal_origin": "SESSION_WORK"}
"""What a goal's record says where the Host opened it for a session's first request."""
AUTHORED: Final = {"goal_origin": "AUTHORED"}
"""What it says where a person or an agent declared it in the words the Host uses."""


def session_work_operation(declaration: GoalDeclaration) -> str | None:
    """The operation whose automatic declaration this looks to be; None for any other. Who opened
    a goal is `GoalStore.session_work`'s to say, which asks its record too.
    It is known by what it holds, never by the sentences a release would write today: the
    command its title names, quoted in its objective, and its one criterion's id. The record
    keeps its declaration as written: a page says it in the operation's own words, never its
    command."""
    if (operation := session_work_named(declaration.title)) is None:
        return None
    command = GRAMMAR[operation]
    own = [one.criterion_id for one in declaration.criteria] == ["recorded"]
    quoted = f"`{command.noun} {command.verb}`: " in declaration.objective
    return operation if own and quoted else None


def _deliverables(goal: Goal) -> list[dict[str, object]] | None:
    """A complete goal's deliverables, each with what its submission put in it.

    None before the Host saved a submission, which it does only once it found the record
    complete; each deliverable names its kind and the declaration's description.
    """
    if goal.submission is None:
        return None
    declared = {item.deliverable_id: item for item in goal.declaration.deliverables}
    return [
        {
            "deliverable_id": answer.deliverable_id,
            "kind": declared[answer.deliverable_id].kind
            if answer.deliverable_id in declared
            else None,
            "description": declared[answer.deliverable_id].description
            if answer.deliverable_id in declared
            else None,
            "reference_count": len(answer.references),
        }
        for answer in goal.submission.deliverables
    ]


def _metadata(value: Goal, session_work: str | None) -> dict[str, object]:
    """The same owner facts in discovery rows and the selected question."""
    return {
        "goal_id": str(value.goal_id),
        "goal_hash": value.goal_hash,
        "title": value.declaration.title,
        "objective": value.declaration.objective,
        "session_work": session_work,
        "target_date": value.declaration.model_dump(mode="json", include={"target_date"}).get(
            "target_date"
        ),
        "kind": value.declaration.kind,
        "research_purpose": value.declaration.research.purpose
        if value.declaration.research
        else None,
        "state": value.state,
        "outcome": value.submission.outcome if value.submission else None,
        "revision": value.revision,
        "recorded_at": value.recorded_at.isoformat(),
        "reference_count": len(value.references),
        "statement_count": len(value.statements),
        "deliverables": _deliverables(value),
        "completion": None
        if value.completion is None
        else {"checked_at": value.completion.checked_at.isoformat()},
    }


RESUMES: Final = "resumes_first_use"
"""The entry of a first-use goal that names the ended one it resumes."""
ASKED: Final = "opening_asked"
"""The entry of a first-use goal whose opening questions were issued to be asked, by their ids."""


def first_use_review_road(entries: tuple[dict[str, object], ...]) -> str | None:
    """The review road the Host recorded for this first use at activation."""
    return next((str(e["review_road"]) for e in reversed(entries) if "review_road" in e), None)


def sessions_of(entries: Iterable[Mapping[str, object]]) -> list[dict[str, str]]:
    """The agent sessions a goal's record names, each once, by vendor and session.

    Args:
        entries: The goal's recorded requests and events.

    Returns:
        `{vendor, session_id}` in vendor and session order.
    """
    held = sorted(
        {
            (str(e["agent_vendor"]), str(e["agent_session"]))
            for e in entries
            if e.get("agent_vendor") and e.get("agent_session")
        }
    )
    return [{"vendor": vendor, "session_id": session} for vendor, session in held]


def _goal_item_refusal(goal_id: str, error: BaseException, *, item: str) -> dict[str, object]:
    """Name one unreadable goal record part with its typed recovery words."""
    code = public_failure(error, "goal.head_invalid")
    words = refusal_words(code)
    head = item == "HEAD"
    detail = words.get("detail") or (
        f"Goal {goal_id}'s current revision cannot be read."
        if head
        else f"Goal {goal_id}'s saved session attribution cannot be read."
    )
    way_on = (
        "Read workspace show and the kept backups; use schema show goal before deliberately "
        "authoring a new goal. No prior revision is inferred."
        if head
        else "Read workspace show and the kept backups; use goal list to find other readable "
        "records. No session association is inferred."
    )
    return {
        "status": "REFUSED",
        "goal_id": goal_id,
        "item": item,
        "failure_code": code,
        "detail": f"{detail} {way_on}",
        "next_requests": {
            "workspace": {"operation": "WORKSPACE_SHOW"},
            "backups": {"operation": "WORKSPACE_BACKUPS"},
            "goals": {"operation": "GOAL_LIST"},
            **({"schema": {"operation": "GOAL_SCHEMA"}} if head else {}),
        },
    }


_GOAL_LIST_REPRESENTATION = "goal-list-v1"


def _goal_page_start(
    token: str | None, scope: str, revision: str, rows: Sequence[Mapping[str, object]]
) -> int:
    if token is None:
        return 0
    if not isinstance(token, str) or len(token) > 256 or ":" in token:
        raise ValueError("goal.page_token_invalid")
    parts = token.replace("_", ":").split(".")
    if len(parts) != 4 or not parts[0] or not all(is_blake3(part) for part in parts[1:]):
        raise ValueError("goal.page_token_invalid")
    representation, token_scope, token_revision, after = parts
    if representation != _GOAL_LIST_REPRESENTATION or token_scope != scope:
        raise ValueError("goal.page_token_scope_mismatch")
    if token_revision != revision:
        raise ValueError("goal.page_token_stale")
    position = next((i for i, row in enumerate(rows, start=1) if row["goal_hash"] == after), None)
    if position is None or position == len(rows):
        raise ValueError("goal.page_token_invalid")
    return position


_GUIDES_EXAMPLE: Final = re.compile(r"Positions for \d{4}-\d{2}-\d{2}, reviewed\.")
"""The sentence the guides once showed. Agents sent it in place of the person's own, so a goal
that keeps it says nothing of the language they write."""

SCHEDULE = "daily-schedule"
"""The authority of a day the person's daily schedule ran. Its ledger is the Task's own, kept
under the Task's id beside the Goals' and never one of them."""


REVISION_BYTES: Final = 1 << 20
"""The most a revision holds. The largest of the workshop's kept stores has 10,392 bytes."""
REVISIONS_READ: BoundedMemo[str, Goal] = BoundedMemo(
    capacity=4_096,
    cache_id="product_host.goal_revisions",
    byte_capacity=33_554_432,
    retained_size_estimate=lambda _hash, goal: 4 * len(goal.model_dump_json()),
)
"""Each revision this process has read and whose hash it worked out again, by that hash."""


class _Held(Protocol):
    """Where a workspace's goals stand: on the log, or in the folder of an earlier release."""

    def goals(self) -> tuple[str, ...]: ...

    def head(self, goal_id: str) -> Revision | None: ...

    def revision(self, goal_hash: str) -> Revision | None: ...

    def entries(self, ledger: str) -> list[Any]: ...


class RuledDay(NamedTuple):
    """What the Host's rule recorded of one dated Task, as its delivery discloses it."""

    case_tokens: frozenset[str] = frozenset()
    audits: tuple[tuple[str, str], ...] = ()
    held: frozenset[str] = frozenset()
    kept: tuple[KeptListing, ...] = ()
    retained: tuple[KeptObservations, ...] = ()
    panel: tuple[KeptPanel, ...] = ()


def revision_attrs(goal: Goal) -> dict[str, object]:
    """What a revision's event says beside its bytes, as every reader finds it by."""
    said = {
        "goal_hash": goal.goal_hash,
        "parent_hash": goal.parent_hash,
        "revision": goal.revision,
        "state": goal.state,
        "kind": goal.declaration.kind,
        "title": goal.declaration.title,
    }
    return {name: value for name, value in said.items() if value is not None}


def found_by(entry: Mapping[str, Any]) -> dict[str, object]:
    """What an entry is found by beside its place: a committee's or a review's thread, and the
    number of its message there."""
    message = entry.get("committee_message")
    row = entry.get("committee_open") or message
    found = {} if row is None else {"thread": row["update_task_id"]}
    number = (message or {}).get("id")
    return found if number is None else found | {"message": number}


def verified(held: Revision) -> Goal:
    """A revision as its bytes say, whose hash is worked out again once a process."""
    known: Goal | None = REVISIONS_READ.get(held.goal_hash)
    if known is not None and not full_proof():
        return known
    try:
        goal: Goal = Goal.model_validate_json(held.text)
    except ValueError as error:
        raise ContentAddressedStoreError(f"goal.text_damaged:{held.goal_id}") from error
    if goal.goal_hash != held.goal_hash:
        raise ContentAddressedStoreError(f"goal.text_damaged:{held.goal_id}")
    REVISIONS_READ[held.goal_hash] = goal
    return goal


def _credential_at(value: object, place: str = "") -> str | None:
    """Where a value holds a credential, by the names that lead to it."""
    if isinstance(value, str):
        return place if text_secret(value) else None
    if isinstance(value, Mapping):
        inside: Iterable[tuple[object, object]] = value.items()
    elif isinstance(value, list | tuple):
        inside = enumerate(value)
    else:
        return None
    found = (_credential_at(item, f"{place}.{name}".lstrip(".")) for name, item in inside)
    return next((one for one in found if one is not None), None)


def _without_credentials(value: Any) -> Any:
    """An entry's value as the log may keep it: each credential in it taken out."""
    if isinstance(value, str):
        return without_secrets(value) if text_secret(value) else value
    if isinstance(value, Mapping):
        return {name: _without_credentials(item) for name, item in value.items()}
    if isinstance(value, list | tuple):
        return [_without_credentials(item) for item in value]
    return value


class GoalStore:
    """Goal revisions by their hash, each goal's head, its sessions and its record.

    The Host writes, alone; any other process reads. A workspace this release has not upgraded yet
    is read from the folder it still has.
    """

    def __init__(self, artifact_root: Path, workspace_id: str, root: str | None = None) -> None:
        """Open the workspace's goals; `root` names the data root its manifest records, for a read
        from outside its own Host."""
        self.workspace_id = workspace_id
        self.workspace = artifact_root.parent
        self.record = GoalRecord(workspace_id, None if root is None else Path(root))
        self._held: _Held = GoalFolder.standing(artifact_root, self.record.root) or self.record
        self.decisions = Decisions(self.workspace / DECISIONS_DATABASE, lambda: UUID(uuid7()))

    @contextmanager
    def deciding(self) -> Iterator[None]:
        """One decision on the goals: nothing is written to them between what it reads and what it
        writes, and all of that stands or none of it. It reads and writes the log alone."""
        with self.record.writing():
            yield

    def load(self, goal_hash: str) -> Goal:
        """One exact revision, verified by its content hash."""
        ContentAddressedStore.require_hash(goal_hash)
        held = self._held.revision(goal_hash)
        if held is None:
            raise ContentAddressedStoreError(f"content_store.artifact_missing:{goal_hash}")
        value = verified(held)
        if value.workspace_id != self.workspace_id:
            raise ValueError("goal.workspace_mismatch")
        resolved_input("goal_hash", goal_hash, value.goal_hash)
        resolved_input("goal_id", str(value.goal_id), str(value.goal_id))
        return value

    def declaration_of(self, goal_id: UUID | None) -> GoalDeclaration | None:
        """What a goal is declared to be by its last revision, whose words are the ones a person
        reads; nothing for no goal, for one this store does not hold, and for one whose record
        cannot be read: what it asked for then stands under the words the history holds."""
        try:
            goal = None if goal_id is None else self.head(goal_id)
        except (ValueError, OSError):
            return None
        return None if goal is None else goal.declaration

    def parent(self, revision: Goal) -> Goal | None:
        """Read the preceding sealed revision of this goal."""
        if revision.parent_hash is None:
            return None
        parent = self.load(revision.parent_hash)
        if parent.goal_id != revision.goal_id or parent.revision != revision.revision - 1:
            raise ValueError("goal.revision_chain_invalid")
        return parent

    def at(self, revision: Goal | None, at_us: int) -> Goal | None:
        """Read this goal's revision at the given instant, through the chain held by that head."""
        while revision is not None and round(revision.recorded_at.timestamp() * 1_000_000) > at_us:
            revision = self.parent(revision)
        return revision

    def head(self, goal_id: UUID) -> Goal | None:
        """A goal's current revision, or nothing when no such goal was opened."""
        held = self._held.head(str(goal_id))
        if held is None:
            return None
        value = verified(held)
        if value.goal_id != goal_id:
            raise ValueError("goal.head_invalid")
        return value

    def publish(
        self,
        value: Goal,
        expected: str | None,
        *,
        opening: Mapping[str, object] | None = None,
        declared: str | None = None,
        actor: tuple[str, str] = ("host", "host"),
    ) -> Goal:
        """Publish the next revision over its expected head, which is compared in the unit that
        writes it. A first one says the declaration and opener it was opened by (`declared`), and
        what is known of it only then (`opening`).

        Raises:
            ValueError: The head moved, the goal has ended, or the revision holds a credential or
                more than `REVISION_BYTES`. Nothing was written.
        """
        with self.record.writing() as writing:
            head = self.head(value.goal_id)
            if head is not None and head.goal_hash == value.goal_hash:
                return head
            ignored = {"goal_hash", "recorded_at", "intent_registered_at", "completion"}
            if head and head.model_dump(exclude=ignored) == value.model_dump(exclude=ignored):
                return head  # lost-response retry: first recorded revision wins
            if (head.goal_hash if head else None) != expected or value.parent_hash != expected:
                raise ValueError("goal.revision_conflict_read_latest")
            if value.workspace_id != self.workspace_id or value.revision != (
                1 if head is None else head.revision + 1
            ):
                raise ValueError("goal.revision_invalid")
            if head is not None and head.state != "OPEN":
                raise ValueError("goal.closed_open_a_follow_up")
            document = value.model_dump(mode="json")
            body = json.dumps(document, sort_keys=True, separators=(",", ":"))
            if (place := _credential_at(document)) is not None:
                raise ValueError(f"goal.credential_refused:{place}")
            if len(body.encode()) > REVISION_BYTES:
                raise ValueError("goal.revision_too_large")
            known = revision_attrs(value) | ({} if declared is None else {"declared": declared})
            writing.revise(str(value.goal_id), body, {**(opening or {}), **known}, actor)
        return value

    def bind(self, session: GoalSession, goal_id: UUID) -> None:
        """Bind an agent session to one goal, replacing any earlier binding."""
        with self.record.writing() as writing:
            if self.record.bound(session.vendor, session.session_id) != str(goal_id):
                key = session_key(session.vendor, session.session_id)
                writing.tell(BOUND, key, {"goal": str(goal_id)})

    def bound(self, session: GoalSession) -> Goal | None:
        """The open goal a session is bound to, if any; a closed goal binds no more work."""
        goal = self.named(session)
        return goal if goal is not None and goal.state == "OPEN" else None

    def named(self, session: GoalSession) -> Goal | None:
        """The goal a session's binding names, whatever its state, for a read of it alone."""
        goal_id = self.record.bound(session.vendor, session.session_id)
        return None if goal_id is None else self.head(UUID(goal_id))

    def declared(self, key: str) -> UUID | None:
        """The goal opened under this `declaration_hash`, if any: the hash covers the opener and
        its own encoding's version, so each is unique on all three."""
        found = self.record.declared(key)
        return None if found is None else UUID(found)

    def _receipt(self, key: str, decide: Callable[[], dict[str, object]]) -> dict[str, object]:
        """What was answered to the first receipt of this key: the first answer written stands."""
        if (held := self.record.receipt(key)) is not None:
            return held
        decided = decide()
        with self.record.writing() as writing:
            if (held := self.record.receipt(key)) is not None:
                return held
            writing.tell(FILED, key, decided)
        return decided

    def event_goal(self, key: str, decide: Callable[[], UUID | None]) -> UUID | None:
        """The goal an external event was filed under at its first receipt, or none.

        The event's row records this, and the activity history answers a replay of the same
        producer sequence only with the same content, so a replay reads the first receipt's
        answer rather than deciding again after its session took another goal.
        """

        def filed() -> dict[str, object]:
            goal = decide()
            return {"goal_id": None if goal is None else str(goal)}

        goal_id = self._receipt(key, filed)["goal_id"]
        return None if goal_id is None else UUID(str(goal_id))

    def reserve_relay(
        self,
        key: str,
        record: Mapping[str, object],
        *,
        operation: str,
        question: AnsweredQuestion | None = None,
    ) -> dict[str, object] | None:
        """Reserve a relay through the Door; with `question`, the same write admits and settles the
        catalog question it answers."""
        return self.decisions.hold_relay(
            key,
            operation,
            record,
            activation=operation.endswith(("_ACTIVATE", "_DEACTIVATE")),
            question=question,
        )

    def release_relay(self, key: str, question: AnsweredQuestion | None = None) -> None:
        """Give back a held yes whose decision was refused, and its question's settlement."""
        self.decisions.release_relay(key, question)

    def relay_nonce(self, nonce: str) -> dict[str, object] | None:
        """The used yes that issued this nonce."""
        return self.decisions.relay_nonce(nonce)

    def committee(self, task: str) -> dict[str, str] | None:
        """The goal whose record holds an update's committee or a review's thread, with its route
        where it has one, and the seed of its members' keys: none where the workspace was restored
        without it."""
        placed = self.record.committee(str(UUID(task)))
        if placed is None:
            return None
        seed = self.record.seed(str(UUID(task)))
        return {**placed, **({} if seed is None else {"seed": seed})}

    def place_committee(
        self, task: str, goal_id: UUID, *, route: str | None = None
    ) -> dict[str, str]:
        """Keep an update's committee or a review's thread under a goal unless it is kept already,
        with the `route` a review member's bundle was given (None: its answer file).

        Its seed is kept first and apart, so no read of the record returns it, and none is made
        for one the log knows already: that one's keys came from the seed it was placed with.
        """
        name = str(UUID(task))
        if self.record.committee(name) is None:
            self.record.keep_seed(name, token_hex(32))
            placed = {"goal_id": str(goal_id)} | ({} if route is None else {"route": route})
            with self.record.writing() as writing:
                if self.record.committee(name) is None:
                    writing.tell(PLACED, name, placed)
        held = self.committee(name)
        assert held is not None
        return held

    def committee_tasks(self) -> tuple[str, ...]:
        """The updates whose committee floor this store holds, by Task id."""
        return self.record.committees()

    def attribute(self, goal_id: UUID, entry: Mapping[str, object]) -> int:
        """Keep one request or event a goal's work made, or a Task's no goal owns.

        Returns its place in the record, the count of those before it. A committee's row is on the
        disk when this returns; it says its thread and its number there.
        """
        kept = _without_credentials(dict(entry))
        found = found_by(kept)
        with self.record.writing() as writing:
            return writing.enter(
                str(goal_id),
                Entry(json.dumps(kept, sort_keys=True), found),
                durable="thread" in found,
            )

    def accepted_answer_context(
        self, key: str, decide: Callable[[], GoalAcceptedAnswerContext]
    ) -> GoalAcceptedAnswerContext:
        """Freeze acceptance's Goal and prior exact packet in the existing event receipt.

        The scientific owner supplies this callback before optional observation. Existing
        Goal-only receipts stay readable with an unknown packet; a retry never backfills
        them from later assignments or a new Session binding.
        """
        filed = self._receipt(
            key, lambda: cast(dict[str, object], decide().model_dump(mode="json"))
        )
        try:
            validated: GoalAcceptedAnswerContext = GoalAcceptedAnswerContext.model_validate(filed)
        except ValueError as error:
            raise ValueError("goal.event_filing_invalid") from error
        return validated

    def goal_ids(self) -> tuple[UUID, ...]:
        """Every goal this workspace holds, by its ID."""
        return tuple(UUID(one) for one in self._held.goals())

    def updates_ruled(self) -> tuple[UUID, ...]:
        """The Tasks no goal owned whose rule choices this store keeps, by Task id."""
        return tuple(UUID(one) for one in self.record.updates())

    def tryout(self) -> Goal | None:
        """The workspace's one five-minute trial goal, if already opened."""
        heads = (self.head(goal_id) for goal_id in self.goal_ids())
        return next((goal for goal in heads if goal and goal.declaration.kind == "TRYOUT"), None)

    def first_use(self) -> Goal | None:
        """The workspace's first-use goal; past an abandoned one, the goal that resumed it."""
        found = None
        for goal_id in self.goal_ids():
            head = self.head(goal_id)
            if head is not None and is_first_use(head.declaration.kind):
                found = head
                if head.state != "ABANDONED":
                    break
        return found

    def first_use_attributed(self, goal_id: UUID) -> tuple[dict[str, object], ...]:
        """A first use's whole record: what the goals it resumed recorded, then its own."""
        own = self.attributed(goal_id)
        resumed = self._resumed(own)
        earlier = () if resumed is None else self.first_use_attributed(resumed)
        return (*earlier, *own)

    @staticmethod
    def _resumed(entries: Iterable[Mapping[str, object]]) -> UUID | None:
        """The ended first use these entries of a goal say it resumes."""
        named = (e[RESUMES] for e in entries if RESUMES in e)
        return next((UUID(str(value)) for value in named), None)

    def resume(self, goal_id: UUID, ended: UUID) -> None:
        """Record once the ended first use this goal resumes: the entry's one writer. A goal that
        names itself, or one already behind it, is refused, so the record read back always ends."""
        with self.deciding():
            if self._resumed(self.attributed(goal_id)) == ended:
                return  # a crash's retry
            earlier: UUID | None = ended
            while earlier is not None:
                if earlier == goal_id:
                    raise ValueError("goal.attribution_invalid")
                earlier = self._resumed(self.attributed(earlier))
            self.attribute(goal_id, {RESUMES: str(ended)})

    def issue_opening(self, goal_id: UUID, decisions: Sequence[str], at: str) -> bool:
        """Whether a first use's opening questions, queued under `decisions`, are issued now to be
        asked: once for the goal, after it admitted its preparation, and recorded by those ids."""
        with self.deciding():
            entries = self.attributed(goal_id)
            admitted = any(
                e.get("operation") == "WORKSPACE_PREPARE_CONFIRM" and e.get("task_id")
                for e in entries
            )
            if not admitted or any(ASKED in entry for entry in entries):
                return False
            self.attribute(goal_id, {ASKED: list(decisions), "recorded_at": at})
            return True

    def attributed(self, goal_id: UUID) -> tuple[dict[str, object], ...]:
        """Every request and event recorded under a goal, or under a Task no goal owns, oldest
        first, the caller's own to change."""
        try:
            entries = tuple(self._held.entries(str(goal_id)))
        except json.JSONDecodeError as error:
            raise ValueError("goal.attribution_invalid") from error
        if not all(isinstance(entry, dict) for entry in entries):
            raise ValueError("goal.attribution_invalid")
        return entries

    def session_work(
        self, goal: Goal, entries: Iterable[Mapping[str, object]] | None = None
    ) -> str | None:
        """The operation of the session's first request, where the Host opened the goal for it;
        None for a goal somebody declared, however its declaration reads. `entries` are its record
        where the caller holds it; one that cannot be read says nothing of its origin."""
        operation = session_work_operation(goal.declaration)
        if operation is None:
            return None
        if entries is None:
            try:
                entries = self.attributed(goal.goal_id)
            except (ValueError, OSError):
                return operation
        authored = any(AUTHORED.items() <= entry.items() for entry in entries)
        return None if authored else operation

    def question(self, goal: Goal, entries: tuple[dict[str, object], ...]) -> str | None:
        """Authored intent, never an automatic session label; old records remain unchanged."""
        if goal.revision == 1 and any(HOST_OPENED.items() <= e.items() for e in entries):
            return None
        if self.session_work(goal, entries) is not None:
            return None
        return goal.declaration.objective

    def persons_words(self, goal_id: UUID | None) -> str | None:
        """The person's own words that show the language they write in: the one reader of it.

        Their sentence in this goal, else in the workspace's first use, which a Daily's session
        goal, opened by the Host, goes by. Where the first use keeps the guides' example, an
        answer the agent relayed in Chinese; a bare yes shows no language.

        Args:
            goal_id: The goal the work belongs to, when it has one.

        Returns:
            The words, or None when nothing the person wrote is known.
        """
        goal = None if goal_id is None else self.head(goal_id)
        if goal is not None and goal.declaration.kind != "FIRST_USE":
            entries = self.attributed(goal.goal_id)
            host = any(HOST_OPENED.items() <= entry.items() for entry in entries)
            if not host and (said := self.question(goal, entries)) is not None:
                return said
            goal = None
        if (goal := goal or self.first_use()) is None:
            return None
        if not _GUIDES_EXAMPLE.fullmatch(goal.declaration.objective.strip()):
            return goal.declaration.objective
        relayed = (entry.get("relayed") for entry in self.first_use_attributed(goal.goal_id))
        words = (str(r.get("words") or "") for r in relayed if isinstance(r, Mapping))
        return next((said for said in words if language_of(said) == "zh"), None)

    def current_question(
        self,
        heads: list[tuple[Goal, dict[str, object]]],
        records: dict[str, tuple[dict[str, object], ...]],
        sessions: dict[str, list[dict[str, str]]],
        task_id: UUID | str | None = None,
        refused: list[dict[str, object]] | None = None,
    ) -> dict[str, object] | None:
        """The dated delivery's bound question, otherwise the newest authored Goal."""
        questions, dated = {}, []
        for goal, metadata in heads:
            key = str(goal.goal_id)
            try:
                if key not in records:
                    records[key] = self.attributed(goal.goal_id)
                entries = records[key]
                if key not in sessions:
                    sessions[key] = sessions_of(entries)
                question = self.question(goal, entries)
            except (ValueError, OSError) as error:
                if refused is not None:
                    refused.append(_goal_item_refusal(key, error, item="SESSION_ATTRIBUTION"))
                continue
            if question is None:
                continue
            questions[key] = {**metadata, "question": question}
            for entry in entries:
                floor = entry.get("committee_open")
                if isinstance(floor, dict) and (
                    date := (floor.get("schedule") or {}).get("entry_session")
                ):
                    dated.append((date, str(floor["update_task_id"]), key))
        if task_id:
            task = str(task_id)
            binding = self.committee(task)
            if binding:
                return questions.get(binding["goal_id"])
            admitted = {
                str(g.goal_id)
                for g, _metadata in heads
                if any(
                    e.get("task_id") == task and e.get("operation") == "RESEARCH_UPDATE_RUN"
                    for e in records.get(str(g.goal_id), ())
                )
            }
            return questions.get(next(iter(admitted))) if len(admitted) == 1 else None
        if dated:
            _date, _task, key = max(dated)
            return questions[key]
        return max(
            questions.values(),
            key=lambda row: (str(row["recorded_at"]), str(row["goal_id"])),
            default=None,
        )

    @staticmethod
    def scheduled(entries: Iterable[Mapping[str, object]]) -> str | None:
        """The strategy whose day the person's schedule ran, from its Task's ledger, if it did."""
        return next(
            (
                str(entry["strategy_package_id"])
                for entry in entries
                if entry.get("authority") == SCHEDULE
                and entry.get("operation") == "RESEARCH_UPDATE_RUN"
            ),
            None,
        )

    @staticmethod
    def schedule_admission(
        entries: Iterable[Mapping[str, object]], session: object
    ) -> Mapping[str, object] | None:
        """The schedule's first admission of one session of a Task; a stopped day it takes up
        again is the same day."""
        return next(
            (
                entry
                for entry in entries
                if entry.get("authority") == SCHEDULE and entry.get("session") == session
            ),
            None,
        )

    @staticmethod
    def schedule_notices(
        entries: Iterable[Mapping[str, object]], session: str
    ) -> dict[str, dict[str, object]]:
        """What the person's schedule says of itself in one day's report, by message.

        It is decided once, as the schedule first admits the day, and read from that entry alone;
        a Task the schedule did not run, or another session of its Task, says nothing.
        """
        admitted = GoalStore.schedule_admission(entries, session) or {}
        return cast(dict[str, dict[str, object]], admitted.get("notices") or {})

    @staticmethod
    def set_aside(entries: Iterable[Mapping[str, object]]) -> frozenset[str]:
        """The listings the rule's choices in these entries quarantined."""
        return frozenset(
            listing
            for entry in entries
            if entry.get("decided_by") == "RULE" and entry.get("option_id") == QUARANTINE
            for listing in cast(Sequence[str], entry["listing_ids"])
        )

    @staticmethod
    def _ruled(task: str | None, entry: Mapping[str, object]) -> bool:
        """A rule's entry for this dated Task (any, for None), plus its Goal's first-use scope."""
        return entry.get("decided_by") == "RULE" and (
            task in (None, entry.get("task_id"))
            or str(entry.get("delegation", "")).startswith("first-use-goal:")
        )

    @staticmethod
    def ruled(task: str, entries: Sequence[Mapping[str, object]]) -> RuledDay:
        """The rule's records of this dated Task, among its Goal's entries and its own ledger's."""
        return RuledDay(
            GoalStore.rule_cases(task, entries),
            GoalStore.rule_audits(task, entries),
            GoalStore.rule_held(task, entries),
            GoalStore.rule_kept(task, entries),
            GoalStore.rule_retained(task, entries),
            GoalStore.rule_panel(task, entries),
        )

    @staticmethod
    def rule_panel(
        task: str | None, entries: Iterable[Mapping[str, object]]
    ) -> tuple[KeptPanel, ...]:
        """Each listing's stored Feature values kept under the rule's agreement."""
        return kept_panel(entry for entry in entries if GoalStore._ruled(task, entry))

    @staticmethod
    def rule_cases(task: str, entries: Sequence[Mapping[str, object]]) -> frozenset[str]:
        """The cases the rule chose for this dated Task; its audits are read apart."""
        return frozenset(
            str(entry["case_token"])
            for entry in entries
            if GoalStore._ruled(task, entry) and entry.get("operation") == "DATA_ISSUE_CONFIRM"
        )

    @staticmethod
    def rule_held(task: str | None, entries: Iterable[Mapping[str, object]]) -> frozenset[str]:
        """The cases that held the rule's earlier decision on their anomaly, as the Goal says."""
        return frozenset(
            str(entry["case_token"])
            for entry in entries
            if GoalStore._ruled(task, entry)
            and entry.get("operation") == "DATA_ISSUE_CONFIRM"
            and entry.get("status") == "HELD_BY_RULE"
        )

    @staticmethod
    def rule_kept(
        task: str | None, entries: Iterable[Mapping[str, object]]
    ) -> tuple[KeptListing, ...]:
        """Each listing whose stored adjusted closes stood under the rule's precision."""
        ruled = (entry for entry in entries if GoalStore._ruled(task, entry))
        return tuple(sorted((key, *value) for key, value in kept_listings(ruled).items()))

    @staticmethod
    def rule_retained(
        task: str | None, entries: Iterable[Mapping[str, object]]
    ) -> tuple[KeptObservations, ...]:
        """Each update's observations kept as stored under the rule's rebase agreement."""
        return kept_observations(entry for entry in entries if GoalStore._ruled(task, entry))

    @staticmethod
    def rule_audits(
        task: str | None, entries: Iterable[Mapping[str, object]]
    ) -> tuple[tuple[str, str], ...]:
        """Each listing whose full-history audit the rule approved and its cycle admitted."""
        ruled = (entry for entry in entries if GoalStore._ruled(task, entry))
        return tuple(
            sorted(
                {
                    (str(listing), str(entry["rule_hash"]))
                    for entry in approved_audits(ruled)
                    for listing in cast(Sequence[str], entry["listing_ids"])
                }
            )
        )

    def listing(
        self,
        *,
        limit: int,
        cursor: str | None,
        agent_session: str | None = None,
        task_id: UUID | str | None = None,
        records: dict[str, tuple[dict[str, object], ...]] | None = None,
        page_size: int | None = None,
        page_token: str | None = None,
    ) -> dict[str, object]:
        """List scoped Goal metadata and share its verified records within this read."""
        token_paging = page_size is not None or page_token is not None
        # A page's token covers all that was read, so what moves meanwhile makes the next one stale.
        rows, sessions, current, refused = self._listing_view(agent_session, task_id, records)

        next_token = None
        next_cursor = None
        if token_paging:
            visible = [
                {**row, "sessions": sessions[str(row["goal_id"])]}
                for row in rows
                if str(row["goal_id"]) in sessions
            ]
            refused.sort(key=lambda item: (str(item["goal_id"]), str(item["item"])))
            scope = integrity_blake3_canonical(
                (
                    workspace_connection_key(self.workspace),
                    agent_session,
                    str(task_id) if task_id is not None else None,
                )
            )
            revision = integrity_blake3_canonical((visible, current, refused))
            start = _goal_page_start(page_token, scope, revision, visible)
            stop = start + (page_size if page_size is not None else limit)
            page = visible[start:stop]
            if stop < len(visible):
                # Encode the digests as token components so the reference ledger does not
                # mistake the scope and revision for issued Goal references.
                after = page[-1]["goal_hash"]
                next_token = f"{_GOAL_LIST_REPRESENTATION}.{scope}.{revision}.{after}".replace(
                    ":", "_"
                )
        else:
            if cursor:
                position = next((i for i, r in enumerate(rows) if r["goal_hash"] == cursor), None)
                if position is None:
                    raise ValueError("goal.cursor_moved_reload")
                rows = rows[position + 1 :]
            page_candidates = rows[:limit]
            # Legacy cursors walk heads, including a candidate whose attribution is refused.
            page = [
                {**row, "sessions": sessions[str(row["goal_id"])]}
                for row in page_candidates
                if str(row["goal_id"]) in sessions
            ]
            if page_candidates and len(rows) > limit:
                next_cursor = page_candidates[-1]["goal_hash"]
        answer: dict[str, object] = {
            "status": "AVAILABLE",
            "current_goal": current,
            "goals": page,
            "next_cursor": next_cursor,
            "claim": "METADATA_DISCOVERY_NOT_EVIDENCE_VERIFICATION",
        }
        if next_token is not None:
            answer["next_page_token"] = next_token
        if refused:
            answer["refused"] = refused
        return answer

    def _listing_view(
        self,
        agent_session: str | None,
        task_id: UUID | str | None,
        records: dict[str, tuple[dict[str, object], ...]] | None,
    ) -> tuple[
        list[dict[str, object]],
        dict[str, list[dict[str, str]]],
        dict[str, object] | None,
        list[dict[str, object]],
    ]:
        rows = []
        refused: list[dict[str, object]] = []
        sessions: dict[str, list[dict[str, str]]] = {}
        heads: list[tuple[Goal, dict[str, object]]] = []
        records = {} if records is None else records
        for goal_id in self.goal_ids():
            try:
                value = self.head(goal_id)
                if value is None:
                    raise ValueError("goal.head_invalid")
            except (ValueError, OSError) as error:
                if agent_session is not None:
                    # A damaged head is shown only when its still-readable record proves the
                    # requested session belongs to it.
                    try:
                        named = sessions_of(self.attributed(goal_id))
                    except (ValueError, OSError):
                        continue
                    if not any(item["session_id"] == agent_session for item in named):
                        continue
                    sessions[str(goal_id)] = named
                refused.append(_goal_item_refusal(str(goal_id), error, item="HEAD"))
                continue
            if agent_session is not None:
                # A session's goals: read once for every goal, kept for its row.
                try:
                    records[str(goal_id)] = self.attributed(goal_id)
                    named = sessions_of(records[str(goal_id)])
                except (ValueError, OSError):
                    # A scoped result can include only records whose session is established.
                    continue
                if not any(item["session_id"] == agent_session for item in named):
                    continue
                sessions[str(value.goal_id)] = named
            if str(goal_id) not in records:  # one that cannot be read is named by its question
                with suppress(ValueError, OSError):
                    records[str(goal_id)] = self.attributed(goal_id)
            work = self.session_work(value, records.get(str(goal_id), ()))
            metadata = _metadata(value, work)
            heads.append((value, metadata))
            rows.append(metadata)
        rows.sort(key=lambda r: (str(r["recorded_at"]), str(r["goal_id"])), reverse=True)
        current = self.current_question(heads, records, sessions, task_id, refused)
        return rows, sessions, current, refused
