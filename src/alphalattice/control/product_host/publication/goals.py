"""Revisioned goals and the sessions bound to them, on the content store and the Host's lease."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import nullcontext
from pathlib import Path
from secrets import token_hex
from threading import Lock, RLock
from typing import Final, NamedTuple, cast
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
from alphalattice.foundation.data_layer.project import uuid7
from alphalattice.foundation.data_layer.root import link_body
from alphalattice.interface.local_application.cli_contract import refusal_words
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.goals import (
    DECLARATION_ENCODING,
    Goal,
    GoalAcceptedAnswerContext,
    GoalDeclaration,
    GoalSession,
    declaration_hash,
    is_first_use,
)
from alphalattice.interface.local_application.message_catalog import language_of
from alphalattice.interface.local_application.operations import GRAMMAR
from alphalattice.interface.local_application.thin_cli import workspace_connection_key
from alphalattice.kernel.config import AGENT_HOSTS
from alphalattice.kernel.door import DECISIONS_DATABASE, AnsweredQuestion, Decisions
from alphalattice.kernel.execution import EVENTS
from alphalattice.kernel.identity import (
    blake3_filename,
    integrity_blake3_canonical,
    is_blake3,
    read_keyed_file,
)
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


def session_work_operation(declaration: GoalDeclaration) -> str | None:
    """The operation whose automatic declaration this exactly is, for its display; None for
    any other. The record keeps its declaration as written: a page says it in the operation's
    own words, never its command."""
    if (operation := session_work_named(declaration.title)) is None:
        return None
    for vendor in AGENT_HOSTS:
        automatic = session_work_declaration(operation, vendor)
        if declaration == GoalDeclaration.model_validate(automatic):
            return operation
    return None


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


def _metadata(value: Goal) -> dict[str, object]:
    """The same owner facts in discovery rows and the selected question."""
    return {
        "goal_id": str(value.goal_id),
        "goal_hash": value.goal_hash,
        "title": value.declaration.title,
        "objective": value.declaration.objective,
        "session_work": session_work_operation(value.declaration),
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
        "Read workspace show and the kept backups; use goal schema before deliberately authoring "
        "a new goal. No prior revision is inferred."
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

BODIES = "bodies"
"""Each small record body once, by its digest: every event receipt and session binding that
holds those bytes names it (`ContentAddressedStore.publish_named`)."""


SCHEDULE = "daily-schedule"
"""The authority of a day the person's daily schedule ran. Its ledger is the Task's own, kept
under the Task's id beside the Goals' and never one of them."""


_ENTRIES: BoundedMemo[Path, dict[tuple[str, int, int], bytes]] = BoundedMemo(
    capacity=1_024,
    cache_id="product_host.goal_entries",
    retained_size_estimate=lambda _folder, held: sum(200 + len(body) for body in held.values()),
    byte_capacity=33_554_432,
)
"""What each goal's record holds, by its folder: every entry's own words, by its name and when
and how large it was written. An entry is written once, so only one not held yet is opened."""
_ENTRIES_READING: Final = Lock()
"""One reader opens what is new while the others wait for it."""


class RuledDay(NamedTuple):
    """What the Host's rule recorded of one dated Task, as its delivery discloses it."""

    case_tokens: frozenset[str] = frozenset()
    audits: tuple[tuple[str, str], ...] = ()
    held: frozenset[str] = frozenset()
    kept: tuple[KeptListing, ...] = ()
    retained: tuple[KeptObservations, ...] = ()
    panel: tuple[KeptPanel, ...] = ()


def _entries_named(folder: Path) -> dict[tuple[str, int, int], str]:
    """The entries a goal's folder lists now, oldest first; none for a goal that recorded none."""
    try:
        with os.scandir(folder) as listing:
            found = [
                ((item.name, item.stat().st_mtime_ns, item.stat().st_size), item.path)
                for item in listing
                if item.name.endswith(".json")
            ]
    except (FileNotFoundError, NotADirectoryError):
        return {}
    return dict(sorted(found))


def _entry(path: str) -> bytes:
    """One entry's words as they stand alone, so that many are read as one list."""
    value = json.loads(Path(path).read_bytes())
    if not isinstance(value, dict):
        raise ValueError("goal.attribution_invalid")
    return json.dumps(value).encode()


class GoalStore:
    """Goal revisions by content, each goal's head, its sessions and its record."""

    def __init__(self, artifact_root: Path, workspace_id: str) -> None:
        """Open the workspace's goal store under its artifacts."""
        self.content = ContentAddressedStore(
            artifact_root / "product-host" / "goals",
            uri_prefix="playpen://product-host/goals",
            link=link_body,
        )
        self.workspace_id = workspace_id
        self.workspace = artifact_root.parent
        self.decisions = Decisions(self.workspace / DECISIONS_DATABASE, lambda: UUID(uuid7()))
        # HTTP handlers share this one store under the existing process writer lease.
        self.lock = RLock()

    def load(self, goal_hash: str) -> Goal:
        """One exact revision, verified by its content hash."""
        value = self.content.load_model(
            category="revisions",
            content_hash=goal_hash,
            model=Goal,
            identity_field="goal_hash",
            record_seal=True,
        )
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
        path = self.content.root / "heads" / f"{goal_id}.json"
        if not path.is_file():
            return None
        try:
            pointer = json.loads(path.read_bytes())
            value = self.load(pointer["goal_hash"])
            if value.goal_id != goal_id:
                raise ValueError
            return value
        except ContentAddressedStoreError:
            # The pointer is valid; its sealed revision keeps absence, corruption or hash refusal.
            raise
        except (KeyError, TypeError, ValueError, OSError) as error:
            raise ValueError("goal.head_invalid") from error

    def publish(
        self,
        value: Goal,
        expected: str | None,
        *,
        before_head: Callable[[], None] | None = None,
    ) -> Goal:
        """Publish the next revision over its expected head, preparing a winning revision first."""
        with self.lock:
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
            # An interrupted content-first write may leave small unreferenced metadata,
            # never a head naming absent bytes. Old revisions are not overwritten.
            self.content.publish_model(
                category="revisions", value=value, identity_field="goal_hash", record_seal=True
            )
            if before_head is not None:
                before_head()
            self.content.atomic_write(
                self.content.root / "heads" / f"{value.goal_id}.json",
                json.dumps({"goal_hash": value.goal_hash}, sort_keys=True).encode(),
            )
        EVENTS.publish(("goal", str(value.goal_id)))
        return value

    def _session_path(self, session: GoalSession) -> Path:
        return self.content.root / "sessions" / session.vendor / f"{session.session_id}.json"

    def bind(self, session: GoalSession, goal_id: UUID) -> None:
        """Bind an agent session to one goal, replacing any earlier binding."""
        with self.lock:
            self.content.publish_named(
                self._session_path(session),
                json.dumps({"goal_id": str(goal_id)}, sort_keys=True).encode(),
                category=BODIES,
            )

    def bound(self, session: GoalSession) -> Goal | None:
        """The open goal a session is bound to, if any; a closed goal binds no more work."""
        goal = self.named(session)
        return goal if goal is not None and goal.state == "OPEN" else None

    def named(self, session: GoalSession) -> Goal | None:
        """The goal a session's binding names, whatever its state, for a read of it alone."""
        path = self._session_path(session)
        if not path.is_file():
            return None
        try:
            goal_id = UUID(json.loads(path.read_bytes())["goal_id"])
        except (KeyError, ValueError, OSError) as error:
            raise ValueError("goal.session_binding_invalid") from error
        return self.head(goal_id)

    def _declarations(self) -> Path:
        return self.content.root / "declarations" / f"v{DECLARATION_ENCODING}"

    def declared(self, key: str) -> UUID | None:
        """The goal opened under this `declaration_hash`, if any: one file per (encoding
        version, hash), and the hash covers the opener, so each is unique on all three."""
        path = self._declarations() / f"{blake3_filename(key)}.json"
        if not path.is_file():
            return None
        try:
            entry = read_keyed_file(path, json.loads)
            if entry is None:
                raise ValueError("goal.declaration_index_invalid")
            return UUID(entry["goal_id"])
        except (KeyError, TypeError, ValueError, OSError) as error:
            raise ValueError("goal.declaration_index_invalid") from error

    def declare(self, key: str, opener: object, goal_id: UUID) -> UUID:
        """Index a new goal by its `declaration_hash` before its first revision is published, so
        a retry after a crash between them opens the same id; the first goal indexed keeps it."""
        with self.lock:
            held = self.declared(key)
            if held is not None:
                return held
            entry = {"goal_id": str(goal_id), "opener": opener, "encoding": DECLARATION_ENCODING}
            path = self._declarations() / f"{blake3_filename(key)}.json"
            body = json.dumps(entry, sort_keys=True).encode()
            self.content.publish_keyed_file(path, body)
            return goal_id

    def declare_opened(self, opened_id: Callable[[GoalDeclaration, object], UUID]) -> int:
        """The upgrade step, once per store: index each goal opened before the index by its
        first declaration and its opener. The opener is the one candidate (its submitter, or a
        session its record or a binding names) whose `opened_id` is the goal's id; a goal whose
        id no candidate makes (a supplied id) stays unindexed. Returns how many it indexed."""
        done = self._declarations() / "upgraded.json"
        with self.lock:
            if done.is_file():
                return 0
            indexed = 0
            for goal_id in self.goal_ids():
                first = self.head(goal_id)
                while first is not None and first.parent_hash is not None:
                    first = self.load(first.parent_hash)
                if first is None:
                    continue
                for opener in self._openers(first):
                    if opened_id(first.declaration, opener) == first.goal_id:
                        key = declaration_hash(first.declaration, opener)
                        indexed += self.declare(key, opener, first.goal_id) == first.goal_id
                        break
            self.content.atomic_write(done, json.dumps({"indexed": indexed}).encode())
            return indexed

    def _openers(self, first: Goal) -> list[object]:
        """Who may have opened a goal: its submitter, then each agent session named by its
        record or bound to it, as `GoalSession` dumps them."""
        named = [
            (entry.get("agent_vendor"), entry.get("agent_session"))
            for entry in self.attributed(first.goal_id)
        ]
        sessions = self.content.root / "sessions"
        try:  # an unreadable binding is refused, never read as no binding
            with os.scandir(sessions) if sessions.is_dir() else nullcontext(()) as vendors:
                for folder in vendors:
                    with os.scandir(folder.path) as bindings:
                        for binding in bindings:
                            bound = json.loads(Path(binding.path).read_bytes()).get("goal_id")
                            if bound == str(first.goal_id):
                                named.append((folder.name, Path(binding.name).stem))
        except (OSError, ValueError) as error:
            raise ValueError("goal.declaration_index_invalid") from error
        found: list[object] = [first.submitted_by]
        for vendor, session_id in named:
            if vendor in AGENT_HOSTS and isinstance(session_id, str):
                session = {"vendor": vendor, "session_id": session_id}
                found.append(GoalSession.model_validate(session).model_dump(mode="json"))
        return found

    def event_goal(self, key: str, decide: Callable[[], UUID | None]) -> UUID | None:
        """The goal an external event was filed under at its first receipt, or none.

        The event's row records this, and the activity history answers a replay of the same
        producer sequence only with the same content, so a replay reads the first receipt's
        answer rather than deciding again after its session took another goal.
        """
        path = self.content.artifact_path(category="events", content_hash=key)
        decided = None if path.is_file() else decide()
        with self.lock:
            if not path.is_file():
                value = None if decided is None else str(decided)
                body = json.dumps({"goal_id": value}).encode()
                self.content.publish_named(path, body, category=BODIES)
                return decided
            try:
                recorded = json.loads(path.read_bytes())["goal_id"]
                return None if recorded is None else UUID(recorded)
            except (KeyError, TypeError, ValueError, OSError) as error:
                raise ValueError("goal.event_filing_invalid") from error

    def reserve_relay(
        self,
        key: str,
        record: Mapping[str, object],
        *,
        operation: str,
        question: AnsweredQuestion | None = None,
    ) -> dict[str, object] | None:
        """Read legacy reservations and reserve new relays through the Door; with `question`,
        the same write admits and settles the catalog question it answers."""
        path = self.content.artifact_path(category="relays", content_hash=key)
        if path.is_file():  # contract: retained relays still refuse reuse after upgrade
            held: dict[str, object] = json.loads(path.read_bytes())
            return held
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
        """The used yes that issued this nonce, including retained pre-Door answers."""
        if (held := self.decisions.relay_nonce(nonce)) is not None:
            return held
        folder = self.content.root / "relays"
        for path in sorted(folder.glob("*.json")) if folder.is_dir() else ():
            record: dict[str, object] = json.loads(path.read_bytes())
            if record.get("nonce") == nonce:
                return record
        return None

    def committee(
        self, task: str, goal_id: UUID | None = None, *, route: str | None = None
    ) -> dict[str, str] | None:
        """The goal whose ledger holds an update's committee floor, and the floor's key seed.

        Given `goal_id`, it is kept for the update unless one already is, with the `route` a
        review member's bundle was given (None: its answer file). The seed stays here, outside
        every goal record, so no read returns it.
        """
        path = self.content.root / "committees" / f"{UUID(task)}.json"
        if goal_id is not None:
            with self.lock:
                if not path.is_file():
                    record = {"goal_id": str(goal_id), "seed": token_hex(32)}
                    record |= {} if route is None else {"route": route}
                    self.content.atomic_write(path, json.dumps(record, sort_keys=True).encode())
        if not path.is_file():
            return None
        held: dict[str, str] = json.loads(path.read_bytes())
        return held

    def committee_tasks(self) -> tuple[str, ...]:
        """The updates whose committee floor this store holds, by Task id."""
        folder = self.content.root / "committees"
        return tuple(sorted(path.stem for path in folder.glob("*.json")))

    def attribute(self, goal_id: UUID, entry: Mapping[str, object]) -> int:
        """Keep one request or event a goal's work made: one immutable file each.

        Each file is named by its place in the record, so the record reads back in the order
        it was kept. Returns that place, the count of those before it.
        """
        folder = self.content.root / "attribution" / str(goal_id)
        with self.lock:
            place = len(list(folder.glob("*.json"))) if folder.is_dir() else 0
            self.content.atomic_write(
                folder / f"{place:08d}.json", json.dumps(dict(entry), sort_keys=True).encode()
            )
        EVENTS.publish(("goal", str(goal_id)))
        return place

    def accepted_answer_context(
        self, key: str, decide: Callable[[], GoalAcceptedAnswerContext]
    ) -> GoalAcceptedAnswerContext:
        """Freeze acceptance's Goal and prior exact packet in the existing event receipt.

        The scientific owner supplies this callback before optional observation. Existing
        Goal-only receipts stay readable with an unknown packet; a retry never backfills
        them from later assignments or a new Session binding.
        """
        path = self.content.artifact_path(category="events", content_hash=key)
        with self.lock:
            if not path.is_file():
                context = decide()
                body = json.dumps(context.model_dump(mode="json"), sort_keys=True).encode()
                self.content.publish_named(path, body, category=BODIES)
                return context
            try:
                validated = GoalAcceptedAnswerContext.model_validate_json(path.read_bytes())
                if not isinstance(validated, GoalAcceptedAnswerContext):
                    raise ValueError("goal.event_filing_invalid")
                return validated
            except (TypeError, ValueError, OSError) as error:
                raise ValueError("goal.event_filing_invalid") from error

    def goal_ids(self) -> tuple[UUID, ...]:
        """Every goal this workspace holds, by its ID."""
        heads = self.content.root / "heads"
        return (
            tuple(sorted(UUID(path.stem) for path in heads.glob("*.json")))
            if heads.is_dir()
            else ()
        )

    def updates_ruled(self) -> tuple[UUID, ...]:
        """The Tasks no goal owned whose rule choices this store keeps, by Task id."""
        records = self.content.root / "attribution"
        kept = {UUID(path.name) for path in records.iterdir()} if records.is_dir() else set()
        return tuple(sorted(kept - set(self.goal_ids())))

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
        with self.lock:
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
        with self.lock:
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
        """Every request and event recorded under a goal, oldest first, the caller's own to change.

        The folder is listed at each ask and only an entry it has not held yet is opened, so one
        recorded since is in the answer, one that is gone is not, and one a backup restored, which
        carries another time or size, is read again.
        """
        folder = self.content.root / "attribution" / str(goal_id)
        try:
            named = _entries_named(folder)
            held = _ENTRIES.get(folder, {})
            if held.keys() != named.keys():
                with _ENTRIES_READING:
                    held = _ENTRIES.get(folder, {})
                    if held.keys() != named.keys():
                        held = {row: held.get(row) or _entry(path) for row, path in named.items()}
                        _ENTRIES[folder] = held
            entries: list[dict[str, object]] = json.loads(b"[%b]" % b",".join(held.values()))
            return tuple(entries)
        except (TypeError, ValueError, OSError) as error:
            raise ValueError("goal.attribution_invalid") from error

    def question(self, goal: Goal, entries: tuple[dict[str, object], ...]) -> str | None:
        """Authored intent, never an automatic session label; old records remain unchanged."""
        if goal.revision == 1 and any(e.get("goal_origin") == "SESSION_WORK" for e in entries):
            return None
        first = next((e for e in entries if e.get("operation")), {})
        operation, vendor = first.get("operation"), first.get("agent_vendor")
        if (
            isinstance(operation, str)
            and operation in GRAMMAR
            and vendor in AGENT_HOSTS
            and goal.declaration
            == (
                GoalDeclaration.model_validate(
                    session_work_declaration(str(operation), str(vendor))
                )
            )
        ):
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
            host = any(entry.get("goal_origin") == "SESSION_WORK" for entry in entries)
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
        # Keep the new page's head and attribution read in one view under the Host writer lease.
        with self.lock if token_paging else nullcontext():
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
        for path in (self.content.root / "heads").glob("*.json"):
            try:
                goal_id = UUID(path.stem)
            except ValueError as error:
                # A session-scoped listing cannot safely associate an invalid identifier with
                # the requested session, so it omits that refusal rather than disclose it.
                if agent_session is None:
                    refused.append(_goal_item_refusal(path.stem, error, item="HEAD"))
                continue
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
            metadata = _metadata(value)
            heads.append((value, metadata))
            rows.append(metadata)
        rows.sort(key=lambda r: (str(r["recorded_at"]), str(r["goal_id"])), reverse=True)
        current = self.current_question(heads, records, sessions, task_id, refused)
        return rows, sessions, current, refused
