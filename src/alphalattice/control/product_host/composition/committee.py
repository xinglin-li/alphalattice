"""The investment committee on a date's published positions.

The lead agent is the PM; the Alpha, Risk and CRO specialists argue the Host's tension points
on one floor per update. The floor is the goal ledger's own entries: an open entry and one entry
per message, read back to derive its state, and each message the floor reveals is filed as a row
of the lead's goal conversation. Each member speaks and reads as itself by a key the Host mints:
a specialist's is in its bundle, the PM's goes to the session that opened the floor. Round one
is blind until all four stances are in or its time box ends; then challenges, replies and the
PM's rulings move by event, each specialist capped, until the PM's verdict or the floor's time
box closes it. The committee changes no number.
"""

from __future__ import annotations

import hmac
import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING, Any, Final, cast, get_args
from uuid import UUID

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.project_layout import bundle_route_command
from alphalattice.control.product_host.composition.committee_answer import (
    answer_replay,
    file_answer,
    file_intent,
)
from alphalattice.control.product_host.composition.committee_materials import (
    AGENDA_LIMIT as AGENDA_LIMIT,
)
from alphalattice.control.product_host.composition.committee_materials import (
    QUESTIONS,
    WHOLE_BOOK,
    agenda,
    below_findings,
    concentration,
    evidence_gap,
    facts,
    issue_lines,
    review_now,
    risk_view,
    status_word,
    tension_points,
)
from alphalattice.control.product_host.composition.committee_materials import (
    holdings as holdings,
)
from alphalattice.control.product_host.composition.committee_words import (
    ALIAS_RULE,
    BELOW_FINDING,
    BY_ITS_FILE,
    COMPLETE_CRITERIA,
    COMPLETE_DATE,
    COMPLETE_FIRST_USE,
    COMPLETE_HERE,
    COMPLETE_HOW,
    CONVENES,
    DAILY_OFF,
    DAILY_REPORT,
    DAILY_VIEW,
    DAILY_WORDS,
    GIVE_VERDICT,
    LEAD_PUBLISHED,
    LEAD_REVIEWED,
    MEMBER_COMMANDS,
    MESSAGE_TEMPLATE_RULES,
    NO_NUMBER,
    NO_PM_STANCE,
    NO_SUGGESTION,
    OPENER_WORDS,
    OTHER_CAUSE_WORDS,
    PASSED,
    PASSED_SILENT,
    RELAY_WORD,
    REPAIR_WORDS,
    ROUTE_END,
    ROUTE_SENT,
    ROUTE_STANCE,
    RULE_OWED,
    RULE_WORDS,
    SEND_STANCE,
    SUGGESTIONS,
    TAKE_LATE_TURN,
    TAKE_TURN,
    TURN_IN,
    UNRULED_ON,
    VERDICT_RULE,
    WAIT_REVEAL,
    WAIT_TURNS,
    floor_wait,
    member_start,
    opens_with,
)
from alphalattice.control.product_host.composition.goal_check import (
    COMPLETION_GUIDANCE,
    READING_GOAL_REFERENCE,
)
from alphalattice.control.product_host.composition.plain_refusals import explain
from alphalattice.control.product_host.publication.goals import GoalStore
from alphalattice.control.task_control.registry import TaskNotFoundError
from alphalattice.control.workspace_runtime.content_store import replace_shared_file
from alphalattice.foundation.data_layer.history_surfaces import held_adv20
from alphalattice.interface.local_application.activity import SUMMARY_MAXIMUM_CHARACTERS
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
    bundle_command,
    entry,
    join,
    schema_request,
    shell,
    tool_name,
    worded,
)
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.goals import is_first_use
from alphalattice.interface.local_application.labels import by_name
from alphalattice.interface.local_application.labels import label as installed_label
from alphalattice.interface.local_application.native_bridge import SUBJECT_VALUE_CHARACTERS
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.interface.local_application.questions import person_question
from alphalattice.interface.local_application.report_lines import (
    HELD_RISK_LINE,
    HELD_STANCE_LINES,
    RISK_LINE,
    STANCE_LINES,
    aliases_in,
    fields_ask,
    is_fields_ask,
    is_line_ask,
    line_ask,
    short_line,
    written_in,
)
from alphalattice.interface.local_application.request_offers import shells_own
from alphalattice.interface.local_application.review_page import Stance, Turn
from alphalattice.investment.portfolio_strategy_lab.application.advancement_task import (
    ADVANCEMENT_TASK_KIND,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.liquidity import liquidity_read
from alphalattice.kernel.execution import EVENTS, EventDeadline
from alphalattice.kernel.identity import blake3_digest, identity_blake3, integrity_hmac_sha256
from alphalattice.protocols.actor_execution.answers import answer_digest
from alphalattice.protocols.actor_execution.bundles import (
    COMMITTEE_MEMBER_AGENTS,
    AgentRole,
    BundleRoute,
    bundle_slot,
    moment_text,
)

if TYPE_CHECKING:
    from alphalattice.interface.local_application.goals import Goal
    from alphalattice.interface.local_application.portfolio_request_fields.goals import (
        CommitteeMessage,
    )


ROLES: Final = ("PM", "ALPHA", "RISK", "CRO")
CARDS: Final = {r: f"alphalattice_{r.lower()}" for r in ROLES[1:]} | {"PM": "research_lead"}
"""Each member's card, the Team page's participant name."""

REVIEWERS: Final = {"ANALYST": "alphalattice_evidence_analyst", "CRO": "alphalattice_cro"}
"""The review's members: each answers its own bundle on that bundle's thread."""
CHANNEL: Final = "PRODUCT_COMMITTEE"
"""The Host's own channel for floor rows; a client's event never takes it."""
REVIEW_CHANNEL: Final = "PRODUCT_REVIEW"
"""The Host's own channel for a review thread's rows, which Conversation shows."""
CHANNELS: Final = frozenset({CHANNEL, REVIEW_CHANNEL})
STANCE_MINUTES, FLOOR_MINUTES, MESSAGE_CAP = 10, 40, 3
DISCUSSION_MINUTES: Final = 5
"""The one discussion round after the reveal, a floor rule recorded on the floor: a specialist
silent past it has passed (silent), and an unruled challenge no longer holds the verdict."""
TURN: Final = frozenset({"CHALLENGE", "REPLY", "PASS"})
"""A specialist's discussion turn: spoken, or passed."""
RULES: Final[dict[str, tuple[tuple[str, ...], frozenset[str], str | None]]] = {
    "STANCE": (ROLES, frozenset({"STANCES"}), None),
    "CHALLENGE": (ROLES[1:], frozenset({"DEBATE"}), None),
    "REPLY": (ROLES, frozenset({"DEBATE"}), "ANY"),
    "PASS": (ROLES[1:], frozenset({"DEBATE"}), None),
    "RULING": (ROLES[:1], frozenset({"DEBATE"}), "CHALLENGE"),
    "VERDICT": (ROLES[:1], frozenset({"DEBATE"}), None),
    "PERSON_ANSWER": (ROLES[:1], frozenset({"DEBATE", "CLOSED"}), "FOR_THE_PERSON"),
}
"""The round state machine: each kind's senders, the stages it is sent in, and what it answers
(a challenge, any message, or an item the PM handed to the person)."""
OUTCOMES: Final = {
    "RULING": frozenset({"ADOPT", "REJECT", "FOR_THE_PERSON"}),
    "VERDICT": frozenset({"PROCEED", "PROCEED_WITH_NOTES", "DECLINE", "FOR_THE_PERSON"}),
}
"""Each kind's outcomes; a kind not named takes none (SHAPE, with what it answers)."""
_VIEWS: Final = frozenset({"STANCE", "CHALLENGE", "REPLY"})
"""The kinds that carry a member's own view; a ruling, the verdict and a relay do not."""
ALIAS: Final = re.compile(r"\b[CHMST][0-9]{1,4}\b", re.ASCII)
"""A floor alias: a component (C), a holding (H3), a message (M4), a fact (S) or a point (T2).
It stands whole beside Chinese words, which are written with no space around it."""


@dataclass(frozen=True)
class Floor:
    """One update's floor as its goal's ledger holds it."""

    goal_id: UUID
    seed: str | None = field(repr=False)
    """None in a workspace restored from a backup, which carries no member's key."""
    opened: dict[str, Any]
    messages: list[dict[str, Any]]
    filed: frozenset[str]
    author_session: str | None = field(default=None, compare=False)
    rules: tuple[dict[str, object], ...] = field(default=(), compare=False)
    route: str | None = field(default=None, compare=False)

    def key(self, role: str) -> str:
        """Derive the member's key on this floor from the seed the Host keeps outside records."""
        return member_key(self.seed, self.opened["update_task_id"], role)

    def admits(self, role: str, key: str | None) -> bool:
        """Whether the key is this member's own."""
        return key is not None and hmac.compare_digest(key.encode(), self.key(role).encode())

    @property
    def one_pass(self) -> bool:
        """Whether this floor was opened for a five-minute trial."""
        return self.opened.get("one_pass") is True

    def stage(self, now: datetime) -> str:
        """STANCES, DEBATE once the stances are revealed, CLOSED after the verdict or time box."""
        kinds = [m["kind"] for m in self.messages]
        if "VERDICT" in kinds or now >= datetime.fromisoformat(self.opened["closes_at"]):
            return "CLOSED"
        revealed = self.revealed_at()
        return "DEBATE" if revealed is not None and now >= revealed else "STANCES"

    def revealed_at(self) -> datetime | None:
        """When the stances are revealed.

        Once all four are in inside the stance window, at the last of them; else at the window's
        close or the PM's stance, whichever is later. Never without the PM's stance.

        Returns:
            The reveal's time, or None while the PM's stance is not in.
        """
        stances = {
            m["role"]: datetime.fromisoformat(m["at"])
            for m in self.messages
            if m["kind"] == "STANCE"
        }
        if "PM" not in stances:
            return None
        window = datetime.fromisoformat(self.opened["stances_close_at"])
        last = max(stances.values())
        return last if set(stances) >= set(ROLES) and last <= window else max(window, stances["PM"])

    def discussion_over(self, now: datetime) -> bool:
        """Whether this floor's recorded discussion window has passed since the reveal.

        Args:
            now: The time the floor is read at.

        Returns:
            True once the window has passed; False before it, or on a floor without the rule.
        """
        revealed, minutes = self.revealed_at(), self.opened.get("discussion_minutes")
        return (
            revealed is not None
            and minutes is not None
            and now >= revealed + timedelta(minutes=minutes)
        )

    def silent(self, now: datetime) -> list[str]:
        """The specialists the discussion window closed on without a turn of their own.

        A closed floor is read at its close (its verdict, else its time box), so its report
        never moves with the clock.

        Args:
            now: The time the floor is read at.

        Returns:
            Their roles, in the floor's order; none while the window is open.
        """
        spoke = {m["role"] for m in self.messages if m["kind"] in TURN}
        verdict = next((m["at"] for m in self.messages if m["kind"] == "VERDICT"), None)
        moment = min(now, datetime.fromisoformat(verdict or self.opened["closes_at"]))
        return [r for r in ROLES[1:] if r not in spoke] if self.discussion_over(moment) else []


def settled(floor: Floor, now: datetime) -> bool:
    """Whether the debate has settled, so the PM gives the verdict on an event.

    It has once every specialist used its turn (a CHALLENGE or REPLY) or passed it, and no
    challenge stands unruled; or once the discussion window has passed, whatever stands.
    """
    if floor.one_pass:
        return floor.stage(now) == "DEBATE"
    spoke = {m["role"] for m in floor.messages if m["kind"] in TURN}
    ruled = {m["reply_to"] for m in floor.messages if m["kind"] == "RULING"}
    open_ = [m for m in floor.messages if m["kind"] == "CHALLENGE" and m["id"] not in ruled]
    done = spoke >= set(ROLES[1:]) and not open_
    return floor.stage(now) == "DEBATE" and (done or floor.discussion_over(now))


def member_key(seed: str | None, thread: str, role: str) -> str:
    """A member's key on one thread: it admits that member's messages there and nowhere else.

    Raises:
        ValueError: The thread was restored without its seed, so nobody can speak on it again.
    """
    if seed is None:
        raise ValueError("committee.restored_without_keys")
    return integrity_hmac_sha256(bytes.fromhex(seed), f"{thread}:{role}".encode())[:32]


def addressed(read: Mapping[str, Any]) -> bool:
    """Whether a member's read holds what its wait is for: a refusal, what the floor addresses
    to it (`for_you` or its open turn), the settled debate or the close."""
    step = str(read.get("next_action") or "")
    return read.get("status") != "COMMITTEE_FLOOR" or bool(
        read.get("for_you")
        or (step and not step.startswith("WAIT_"))
        or read.get("settled")
        or read.get("stage") == "CLOSED"
    )


def read_addressed(
    store: GoalStore,
    task: str,
    read: Callable[[datetime], dict[str, object]],
    wait_seconds: float,
    clock: Callable[[], datetime],
) -> dict[str, object]:
    """A member's read once the floor addresses it, or after ``wait_seconds``.

    It reads again on each row filed under the floor's goal (a message, the open, a person's
    answer) and at the floor's next moment on the clock (the stance window's close, the
    discussion's, the time box's), and nothing is held between reads. Each read projects the
    floor at the instant it is handed, and the next moment is the first after that instant: one
    the clock passed since is read again at once.
    """
    found = floor_of(store, task)
    if found is None:
        return read(clock())
    deadline = monotonic() + wait_seconds
    with EVENTS.subscribed(("goal", str(found.goal_id))) as moved:
        projected = clock()
        heard, body = 0, read(projected)
        while not addressed(body) and (left := deadline - monotonic()) > 0:
            moments = (
                body.get(k) for k in ("stances_close_at", "discussion_closes_at", "closes_at")
            )
            now = clock()
            ahead = [
                (at - now).total_seconds()
                for at in (datetime.fromisoformat(str(m)) for m in moments if m)
                if at > projected
            ]
            if (wake := min([left, *ahead])) > 0:
                with suppress(EventDeadline):
                    heard = moved.wait(heard, timeout=wake, what=f"floor {task}")
            projected = clock()
            body = read(projected)
    return body


def floor_of(store: GoalStore, task: str) -> Floor | None:
    """The update's floor, from the goal whose ledger opened it; None when none was opened."""
    floor = thread_of(store, task)
    return floor if floor is not None and "selector" in floor.opened else None


def published_floor(store: GoalStore, task: str, publication_hash: str) -> Floor | None:
    """The update's floor when it was opened on exactly this publication of it."""
    floor = floor_of(store, task)
    opened = floor.opened["selector"] if floor is not None else {}
    exact = (opened.get("update_task_id"), opened.get("update_publication_hash"))
    return floor if exact == (task, publication_hash) else None


def delivery(floor: Floor) -> dict[str, Any]:
    """The floor's report: the date's delivery export under its review."""
    if floor.one_pass:
        return {"operation": "COMMITTEE_READ", "update_task_id": floor.opened["update_task_id"]}
    return {
        "operation": "EXPERIMENT_DELIVERY_EXPORT",
        **floor.opened["selector"],
        **floor.opened.get("review", {}),
    }


def research_update(registry: Any, task: str | None, *, task_required: bool = False) -> bool:
    """Whether the named Task is an update, requiring it for a committee bundle."""
    try:
        return bool(registry.task(UUID(task)).task_kind == ADVANCEMENT_TASK_KIND)
    except (LookupError, TypeError) as error:
        if task_required and isinstance(error, TaskNotFoundError):
            raise
        return False


def contextualize(body: dict[str, Any], floor: Floor | None, now: datetime) -> None:
    """Put a dated read's floor standing on it, in place of any it carried."""
    body.pop("committee_context", None)
    if floor is not None:
        body["committee_context"] = context(floor, now)


def offer(host: Any, review: dict[str, Any], book: Any, caller: str) -> dict[str, Any]:
    """Offer an agent's read of a research update's published review its committee.

    ``host`` is the Host's operations: its goals' store and clock and its Task registry. The
    floor is the one opened on the publication this review read, as it stands: opened (again,
    which gives its opener the PM's key and route) until it closes, then its report; the answer
    names that next action. The page's and the Host's own reads take none. A goal record the
    floor cannot be read from is named, and nothing is offered.
    """
    read = book.request_fields() if book is not None else {}
    task = read.get("update_task_id")
    registry = host.workspace_session.task_control_registry
    if caller == "HUMAN" or review.get("state") != "REVIEW_PUBLISHED":
        return review
    if not research_update(registry, task):
        return review
    now = host.goals.clock()
    try:
        floor = published_floor(host.goals.store, str(task), read["update_publication_hash"])
    except (ValueError, OSError) as error:
        review["committee_unreadable"] = public_failure(error, "committee.refused")
        return review
    if floor is not None and floor.stage(now) == "CLOSED":
        review["next_requests"]["committee_report"] = delivery(floor)
    else:
        # A floor on this publication convenes it; else the person's setting, read once; else the
        # first use's own date. The person's daily no offers no committee: an offer the lead
        # relays invites a yes to something else to convene it. It convenes when the person asks.
        setting = None if floor is not None else committee_daily(host.workspace_session.workspace)
        convenes = (
            floor is not None
            or bool(setting)
            or _first_use_update(host.goals, str(task)) is not None
        )
        declined = not convenes and setting is False
        if convenes:
            standing = "FLOOR" if floor is not None else "DAILY" if setting else "FIRST_USE"
            review["detail"] = f"{review.get('detail', '')} {CONVENES[standing]}".strip()
        if not declined:
            review["next_requests"]["committee"] = {
                "operation": "COMMITTEE_OPEN",
                "update_task_id": task,
            }
        if not convenes:  # the PM's view ends the date's road, beside the date's report
            said = [review.get("detail", ""), DAILY_VIEW[declined]]
            if held := review.get("review_publication_hash"):
                said.append(DAILY_REPORT)
                review["next_requests"]["report"] = {
                    "operation": "EXPERIMENT_DELIVERY_EXPORT",
                    **read,
                    "review_publication_hash": held,
                }
            review["detail"] = " ".join(said).strip()
            return _complete(
                _date_goal(host.goals),
                review,
                "COMPLETE_THE_GOAL",
                COMPLETE_DATE,
                partial(_completion, host.goals, caller),  # its completion, whole, offered here
            )
    return review


DAILY_PATH: Final = Path("runtime") / "committee-daily.json"
"""The person's daily committee setting, in the workspace's runtime folder; none means off."""


def committee_daily(workspace: Path) -> bool | None:
    """Whether each daily update convenes the committee; None when never answered (off).

    A record this owner did not write reads as off.
    """
    try:
        record = json.loads((workspace / DAILY_PATH).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return False
    return (
        isinstance(record, dict)
        and record.get("schema") == "committee-daily"
        and record.get("version") == 1
        and record.get("enabled") is True
    )


def daily_answer(workspace: Path) -> dict[str, object]:
    """The setting as `workspace show` and its set read it, with the request that turns it.

    Args:
        workspace: The workspace root.

    Returns:
        Its standing (ON, OFF or UNANSWERED), what that means and the opposite request.
    """
    enabled = committee_daily(workspace)
    standing = "UNANSWERED" if enabled is None else "ON" if enabled else "OFF"
    return {
        "status": "COMMITTEE_DAILY",
        "committee_daily": standing,
        **(
            {"message_id": DAILY_OFF, "detail": worded(DAILY_OFF)}
            if standing == "OFF"
            else {"detail": DAILY_WORDS[standing]}
        ),
        "next_requests": {
            "ask": {"operation": "COMMITTEE_DAILY_ASK"},
            "set": {"operation": "COMMITTEE_DAILY_SET", "committee_daily_enabled": not enabled},
        },
    }


def standing_daily(workspace: Path, *, enabled: bool | None) -> dict[str, object] | None:
    """The answer where the setting already is ``enabled``, from one read; None where it differs."""
    answer = daily_answer(workspace)
    if enabled is None or answer["committee_daily"] != ("ON" if enabled else "OFF"):
        return None
    answer.pop("message_id", None)  # it names the words the caller replaces
    return answer


def set_daily(workspace: Path, *, enabled: bool, relayed_by: str | None) -> dict[str, object]:
    """Atomically write the person's answer with the session that relayed it, then read it back.

    Args:
        workspace: The workspace root.
        enabled: Whether each daily update convenes the committee.
        relayed_by: The agent session that relayed the person's words, if one did.

    Returns:
        The setting's answer.
    """
    path = workspace / DAILY_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_suffix(".json.tmp")
    record = {"schema": "committee-daily", "version": 1, "enabled": enabled}
    staged.write_text(json.dumps(record | {"relayed_by": relayed_by}), "utf-8")
    replace_shared_file(staged, path)
    return daily_answer(workspace)


def _first_use_update(goals: Any, task: str) -> Any:
    """The workspace's first-use goal, when this update ran under it (its own date)."""
    first = goals.first_use()
    ran = first is not None and any(
        e.get("operation") == "RESEARCH_UPDATE_RUN" and e.get("task_id") == task
        for e in goals.store.attributed(first.goal_id)
    )
    return first if ran else None


def delivery_completed(
    goals: Any,
    task: str,
    answer: dict[str, object],
    caller: str,
) -> dict[str, object]:
    """Offer the current Goal's completion beside a dated delivery."""
    shown = partial(_completion, goals, caller)
    dated = _date_goal(goals)
    if dated is not None:
        return _complete(dated, answer, "COMPLETE_THE_GOAL", COMPLETE_DATE, shown)
    first = goals.first_use()
    if (
        first is None
        or first.state != "OPEN"
        or answer.get("status") == "REFUSED"
        or READING_GOAL_REFERENCE.get()
    ):
        return answer
    view = goals.completion_view(first, caller, delivery_task=task)
    if view is None:
        return answer
    return _complete(
        first, answer, "COMPLETE_THE_FIRST_USE_GOAL", COMPLETE_FIRST_USE, lambda _: view
    )


def _set_daily(
    request: PortfolioResearchOperationRequest,
    caller: str,
    workspace: Path,
    provenance: RequestProvenance | None,
) -> dict[str, object]:
    """The person's answer, relayed: an agent sets it only with their words (`PERSON_ONLY`)."""
    if caller != "HUMAN":
        code = "committee.daily_setting_human_only"
        return {"status": "REFUSED", "failure_code": code, "refused": code, **explain(code)}
    assert request.committee_daily_enabled is not None
    relayed = provenance is not None and provenance.relayed
    by = f"{provenance.vendor}:{provenance.session}" if relayed and provenance else None
    return set_daily(workspace, enabled=request.committee_daily_enabled, relayed_by=by)


def _complete(
    goal: Any,
    answer: dict[str, Any],
    action: str,
    words: str,
    shown: Callable[[Any], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """An open goal's completion, offered where its road ends, with the read that writes it;
    given the goal's own read (`shown`), the completion it offers, whole, and no read beside it."""
    if goal is None or goal.state != "OPEN" or answer.get("status") == "REFUSED":
        return answer
    read = {"operation": "GOAL_SHOW", "goal_id": str(goal.goal_id)}
    offered = {**answer.get("next_requests", {}), "goal": read}
    how = COMPLETE_HOW
    if (
        shown is not None
        and not READING_GOAL_REFERENCE.get()
        and (complete := shown(goal)["next_requests"].get("complete"))
    ):
        offered["complete"], how = complete, f"{COMPLETE_HERE} {worded(COMPLETION_GUIDANCE)}"
        del offered["goal"]  # the whole completion is the one way on: no goal read competes
    criteria = "; ".join(
        f"`{c.criterion_id}`: {c.text.rstrip('.')}" for c in goal.declaration.criteria
    )
    if criteria:
        how = f"{how} {COMPLETE_CRITERIA.format(criteria=criteria)}"
    return answer | {
        "next_action": action,
        "detail": f"{answer.get('detail', '')} {words} {how}".strip(),
        "next_requests": offered,
    }


def _completion(goals: Any, caller: str, goal: Any) -> dict[str, Any]:
    """The goal's own read for its caller, which offers its completion while it stands open."""
    show = PortfolioResearchOperationRequest(operation="GOAL_SHOW", goal_id=goal.goal_id)
    return cast(dict[str, Any], goals.operate(show, caller))


def _date_goal(goals: Any) -> Any:
    """The Session's Goal a date's road counts toward, except for the first use."""
    with suppress(ValueError):
        goal = goals.attributed_goal(REQUEST_PROVENANCE.get())
        return None if goal is None or is_first_use(goal.declaration.kind) else goal
    return None


SUPERSEDED: Final = frozenset(
    {"agent_bundle.preparation_stale", "REFUSED_EVIDENCE_SELECTION_AMBIGUOUS"}
)
"""Refusals meaning the lead prepared again after this bundle; a transient one keeps its words."""


def published(host: Any, standing: Any, book: Any, caller: str) -> dict[str, Any]:
    """The date's committee on its publication's review standing, as `offer` gives it.

    Only a standing that is REVIEWED is a published review; any other offers nothing.
    """
    if (standing or {}).get("status") != "REVIEWED":
        return {"next_requests": {}}
    held = {key: standing[key] for key in ("review_publication_hash",) if standing.get(key)}
    return offer(host, {"state": "REVIEW_PUBLISHED", "next_requests": {}, **held}, book, caller)


def _update_book(fields: Mapping[str, Any]) -> Any:
    """A research update's book by its selector's fields; another book's raise KeyError."""
    from alphalattice.oversight.chief_risk_officer.decision.book_evidence import BookSelector

    return BookSelector(
        update_task_id=UUID(str(fields["update_task_id"])),
        update_publication_hash=str(fields["update_publication_hash"]),
        position_basis=str(fields["position_basis"]),
    )


def lead_way(
    host: Any, book: Mapping[str, Any], lead: bool, caller: str, answered: dict[str, Any]
) -> dict[str, Any]:
    """A bundle's answer, and for the lead a superseded refusal's way on to the committee.

    The lead resends an earlier bundle after preparing again; refused as SUPERSEDED on a book
    whose date's review stands published, from that Task's own publication, it is offered that
    review's committee (`published`) in place of a member's words, its failure code kept. A
    member's answer, a transient refusal and an unreadable store's are returned as they are.
    """
    from alphalattice.control.product_host.composition.evidence_review_delivery import (
        EvidenceReviewDelivery,
    )

    if not lead or answered.get("failure_code") not in SUPERSEDED:
        return answered
    try:
        selector = _update_book(book)
        if not host.research_updates.produced(
            selector.update_task_id, selector.update_publication_hash
        ):
            return answered
        standing = EvidenceReviewDelivery(host.review).review_standing(selector)
    except Exception:  # another book or an unreadable store: the typed refusal stands
        return answered
    review = published(host, standing, selector, caller)
    if "state" not in review:  # no published review to go on from
        return answered
    # The committee is named only where the review offers it; the person's daily no gives the
    # PM's view in the review's own words, even with no request to attach.
    offered = {"committee", "committee_report"} & review["next_requests"].keys()
    said = LEAD_PUBLISHED if offered else f"{LEAD_REVIEWED} {review.get('detail', '')}".strip()
    words: dict[str, Any] = {key: said for key in ("message", "detail") if key in answered}
    return {
        **answered,
        **words,
        # The bundle is refused all the same: its way out is what the published review offers.
        "next_action": review.get("next_action")
        or ("SEND_THE_OFFERED_REQUEST" if review["next_requests"] else "GIVE_THE_PM_VIEW"),
        "next_requests": review["next_requests"],
    }


def update_offer(host: Any, body: dict[str, Any], caller: str) -> dict[str, Any]:
    """A research update's read, offering the date's committee once its review is published.

    A read of a previous publication, or one with its own way on (a stop), offers none.
    """
    selected = body.get("review_selector") or {}
    if not selected or body.get("publication_is_previous") or body.get("next_action"):
        return body
    book = _update_book(selected)
    review = published(host, body.get("review_standing"), book, caller)
    if review["next_requests"]:
        body["next_requests"] = {**(body.get("next_requests") or {}), **review["next_requests"]}
    return {
        **body,
        **{key: review[key] for key in ("next_action", "committee_unreadable") if key in review},
        **(
            {"detail": f"{body.get('detail') or ''} {review['detail']}".strip()}
            if "committee" in review["next_requests"] and "next_action" not in review
            else {}
        ),
    }


def _member_thread(request: Any, bundle_reference: str | None) -> tuple[str, tuple[str, ...]]:
    """The thread a member's own request speaks on and the roles its key may hold.

    A bundle prepare carries no key (it hands one over); any other request has no thread ("").
    """
    if request.operation == "AGENT_BUNDLE_PREPARE" and request.agent_role in ROLES[1:]:
        return str(request.task_id or ""), ()
    if request.operation == "COMMITTEE_SUBMIT" and request.committee_role in ROLES[1:]:
        return str(request.update_task_id or ""), (request.committee_role,)
    if request.operation == "AGENT_ANSWER_SUBMIT" and request.bundle_directory:
        return thread_id(bundle_reference or bundle_slot(request.bundle_directory)), tuple(
            REVIEWERS
        )
    return "", ()


def member_goal(
    store: GoalStore,
    request: Any,
    held: Any,
    provenance: Any,
    now: datetime,
    *,
    bundle_reference: str | None = None,
) -> tuple[bool, Any]:
    """Whether a request is a member's own on an open thread, and the goal it counts toward.

    A member's message or review answer whose key its thread admits, and its keyless bundle
    prepare on a floor not yet closed while its Session holds no goal, carry the thread's context
    as a span carries its parent's trace (OpenTelemetry context propagation): they count toward
    the thread's goal. A request is a member's only while that goal is open and the caller named
    none; otherwise it keeps `held`, the goal it named or its Session holds. A key is checked
    against the thread's seed alone, so no ledger is read twice for it.
    """
    thread, roles = _member_thread(request, bundle_reference)
    kept = store.committee(thread) if thread else None
    goal = None if kept is None else store.head(UUID(kept["goal_id"]))
    if kept is None or goal is None or goal.state != "OPEN" or getattr(provenance, "goal_id", None):
        return False, held
    if not roles:  # the bundle prepare that hands a member its key
        floor = floor_of(store, thread) if held is None else None
        opened = floor is not None and floor.stage(now) != "CLOSED"
        return opened, goal if opened else held
    seed = kept.get("seed")  # none on a restored thread, whose own answer says so
    keys = [member_key(seed, thread, role).encode() for role in roles if seed is not None]
    key = request.committee_key
    admitted = key is not None and any(hmac.compare_digest(key.encode(), k) for k in keys)
    return True, goal if admitted else held


def thread_of(store: GoalStore, thread: str) -> Floor | None:
    """One thread as its goal's ledger holds it: a committee's floor or a review bundle's."""
    held = store.committee(thread)
    if held is None:
        return None
    entries = store.attributed(UUID(held["goal_id"]))
    found = [
        dict(value)
        for e in entries
        for k in ("committee_open", "committee_message")
        if isinstance(value := e.get(k), Mapping) and value.get("update_task_id") == thread
    ]
    if not found or not {"selector", "bundle_reference"} & found[0].keys():
        return None
    channel = REVIEW_CHANNEL if "bundle_reference" in found[0] else CHANNEL
    rows = {
        str(e.get("message_id"))
        for e in entries
        if e.get("input_channel") == channel and e.get("reference") == thread
    }
    return Floor(
        UUID(held["goal_id"]),
        held.get("seed"),
        found[0],
        found[1:],
        frozenset(rows),
        rules=tuple(e for e in entries if e.get("decided_by") == "RULE"),
        route=held.get("route"),
    )


def _trial_materials(
    readback: Mapping[str, Any],
    evidence: Mapping[str, Any],
    goal_id: UUID,
) -> dict[str, Any]:
    """Project the verified trial's holdings and Analyst findings into a floor."""
    if readback["goal_id"] != str(goal_id):
        raise ValueError("tryout.ranking_unreadable")
    held = [
        {
            "alias": f"H{index}",
            "listing_id": row["listing_id"],
            "name": row["label"],
            "weight": row["weight"],
            "change": 0.0,
            "scores": {},
        }
        for index, row in enumerate(readback["holdings"], 1)
    ]
    source = evidence["analysis_publication_hash"]
    spoken = [
        ("CRO.coverage", evidence["coverage"]),
        *(
            ("CRO.evidence", f"{', '.join(row['affected_entities'])}: {row['summary']}")
            for row in evidence["findings"]
        ),
    ]
    return {
        "strategy_package_id": None,
        "schedule": {"formation_session": readback["formation_date"]},
        "holdings": held,
        "tension_points": [],
        "trial_coverage": evidence["coverage"],
        "trial_read": evidence["read"],
        "trial_analysis": source,
        "facts": [
            {"alias": f"S{index}", "question": question, "text": said, "source": source}
            for index, (question, said) in enumerate(spoken, 1)
        ],
    }


def open_floor(
    store: GoalStore,
    goal_id: UUID,
    readback: Mapping[str, Any],
    evidence: Mapping[str, Any],
    *,
    session: tuple[str, str],
    now: datetime,
    agenda_limit: int = AGENDA_LIMIT,
    one_pass: bool = False,
) -> Floor:
    """Open the update's floor in the lead's goal, or read the one already open.

    The floor is built before the store keeps its seed, so a floor that cannot be built leaves
    nothing behind.
    """
    task = str(readback["task_id"])
    opened = {
        "update_task_id": task,
        "selector": dict(readback["review_selector"]),
        "member_sessions": True,
        "stances_close_at": (now + timedelta(minutes=STANCE_MINUTES)).isoformat(),
        **({"one_pass": True} if one_pass else {"discussion_minutes": DISCUSSION_MINUTES}),
        "closes_at": (now + timedelta(minutes=FLOOR_MINUTES)).isoformat(),
        "session": list(session),
    }
    if one_pass:
        opened.update(_trial_materials(readback, evidence, goal_id))
    else:
        held = holdings(readback)
        if (capital := readback.get("declared_capital_usd")) is not None:
            formation = date.fromisoformat(readback["schedule"]["formation_session"])
            volume_session, volumes = held_adv20(
                formation, [row["listing_id"] for row in held if row["weight"] > 0]
            )
            readback = {
                **readback,
                "liquidity": liquidity_read(capital, volume_session, volumes, held),
            }
        label = installed_label(str(readback.get("strategy_package_id") or ""))
        proposal = readback["publication"].get("pending_proposal") or {}
        standing = readback.get("review_standing") or {}
        points = tension_points(held, evidence, readback.get("date_risk"), readback)
        opened.update(
            review={"review_publication_hash": standing.get("review_publication_hash")}
            if standing.get("status") == "REVIEWED"
            else {},
            strategy_package_id=readback.get("strategy_package_id"),
            labels=readback.get("labels") or (asdict(label) if label else {}),
            schedule=proposal.get("schedule"),
            holdings=held,
            date_risk=readback.get("date_risk"),
            tension_points=points,
            facts=facts(readback, evidence, held),
        )
        shown = agenda(points, held, agenda_limit)
        opened.update(shown)
        if below := (shown.get("agenda") or {}).get("below"):
            opened["below_findings"] = below_findings(points, below, evidence, held)
    if one_pass and (floor := _trial_floor(store, goal_id)) is not None:
        return floor
    kept = store.place_committee(task, goal_id)
    with store.deciding():
        if one_pass and (floor := _trial_floor(store, goal_id)) is not None:
            return floor
        if floor_of(store, task) is None:
            store.attribute(UUID(kept["goal_id"]), {"committee_open": opened})
        floor = floor_of(store, task)
    assert floor is not None
    return floor


def _trial_floor(store: GoalStore, goal_id: UUID) -> Floor | None:
    """The one floor a five-minute trial has, once it is open."""
    for kept in store.attributed(goal_id):
        existing = kept.get("committee_open")
        if isinstance(existing, Mapping) and existing.get("one_pass") is True:
            floor = floor_of(store, str(existing["update_task_id"]))
            if floor is None:
                raise ValueError("committee.not_open")
            return floor
    return None


def operate(
    store: GoalStore,
    request: PortfolioResearchOperationRequest,
    now: datetime,
    *,
    provenance: RequestProvenance | None,
    dated: Callable[[], tuple[dict[str, Any], dict[str, Any]] | None],
    file_floor: Callable[[], None],
    agenda_limit: int = AGENDA_LIMIT,
    caller: str = "HUMAN",
    workspace: Path | None = None,
    first_use_ready: Callable[[], Goal | None] | None = None,
    one_pass: bool = False,
) -> dict[str, object]:
    """Open, speak on or read an update's floor (`committee`), as the CLI answers it.

    A member speaks and reads with its own key. The PM's key goes to the session that opened
    the floor, at the open and again on its later open, so a lead whose context was cut keeps
    the floor. A row `file_floor` cannot file now is filed at the next read.
    """
    if request.operation == "COMMITTEE_DAILY_ASK":
        assert workspace is not None
        return {**daily_answer(workspace), "person_questions": [person_question("committee.daily")]}
    if request.operation == "COMMITTEE_DAILY_SET":
        assert workspace is not None
        answer = _set_daily(request, caller, workspace, provenance)
        if first_use_ready is not None and answer.get("status") != "REFUSED":
            return _complete(
                first_use_ready(), answer, "COMPLETE_THE_FIRST_USE_GOAL", COMPLETE_FIRST_USE
            )
        return answer
    task, role = str(request.update_task_id), request.committee_role
    found = None
    try:
        if request.operation == "COMMITTEE_SUBMIT":
            assert role is not None and request.committee_message is not None
            number = submit(
                store,
                task,
                (role, request.committee_key),
                request.committee_message,
                now,
                provenance=provenance,
            )
            accepted: dict[str, object] = {"status": "COMMITTEE_MESSAGE_ACCEPTED"}
            accepted |= {"message_id": number}
            if role != "PM":
                with suppress(ValueError, OSError):
                    file_floor()
                if request.committee_message.kind == "PASS":
                    accepted |= {"next_action": "YOUR_TURN_IS_IN", "detail": TURN_IN}
                return accepted
            # The PM's next move is its keyed read's step, which files the floor once: its
            # wait, a ruling, the verdict or, once closed, the report, with what the floor
            # addresses to it and the cursor past those messages, so no read follows its own.
            read = operate(
                store,
                replace(request, operation="COMMITTEE_READ", committee_message=None),
                now,
                provenance=provenance,
                dated=dated,
                file_floor=file_floor,
            )
            moves = ("next_action", "detail", "waiting_on", "next_requests", "for_you", "seen")
            accepted |= {key: read[key] for key in moves if read.get(key) is not None}
            if addressed := cast(list[str], read.get("for_you")):
                messages = cast(list[dict[str, Any]], read["messages"])
                accepted["messages"] = [m for m in messages if m["id"] in addressed]
            return accepted
        if request.operation == "COMMITTEE_OPEN":
            publication = dated()
            if publication is None:
                raise ValueError("committee.publication_required")
            if provenance is None or provenance.goal_id is None or provenance.session is None:
                raise ValueError("committee.session_required")
            session = (str(provenance.vendor), provenance.session)
            floor = open_floor(
                store,
                UUID(provenance.goal_id),
                *publication,
                session=session,
                now=now,
                agenda_limit=agenda_limit,
                one_pass=one_pass,
            )
            said = store.persons_words(floor.goal_id)
            return _opened(floor, session, str(floor.opened["update_task_id"]), now, said)
        found = floor_of(store, task)
        if found is None:
            raise ValueError("committee.not_open")
        if role is not None and not found.admits(role, request.committee_key):
            raise ValueError("committee.message_refused:KEY")
    except ValueError as error:
        code = public_failure(error, "committee.refused")
        refused = {"status": "REFUSED", "failure_code": code, "refused": code, **explain(code)}
        if code == "committee.not_open":
            return refused | _elsewhere(store, request, now)
        judged = error.floor if isinstance(error, _FloorRefused) else found
        return _by_its_file(
            role, refused | _corrected(judged, request, code.rpartition(":")[2], now)
        )
    with suppress(ValueError, OSError):  # a time box's reveal reaches the Team page on read
        file_floor()
    read = state(found, role, request.committee_seen or 0, now)
    offered = (
        {"report": read["delivery"]}
        if read["stage"] == "CLOSED" and (not found.one_pass or role is not None)
        else {}
    )
    member = {"committee_role": role, "committee_key": request.committee_key}
    if read["stage"] == "STANCES" and role is not None:
        step = _stance_step(found, member, now)
        offered |= step.pop("next_requests", {})
        read |= step
    elif read["stage"] == "DEBATE" and _turn_open(found, role, now):
        # The member's one turn is its next step, so a member that follows only its route
        # speaks or passes rather than ending at the reveal.
        read["next_action"] = "TAKE_YOUR_DISCUSSION_TURN"
        words = TAKE_TURN if _stance_in(found, role) else TAKE_LATE_TURN
        read["detail"] = words.format(at=floor_status(found, now)["discussion_closes_at"])
        offered |= _turn_offers(found, request, task)
    elif read["stage"] == "DEBATE" and role == "PM":
        step = _pm_debate_step(found, member, now)
        offered |= step.pop("next_requests", {})
        read |= step
    elif read["stage"] == "DEBATE" and _passed_turn(found, role):
        read |= {"next_action": "YOUR_TURN_IS_IN", "detail": TURN_IN}
    answer = {"status": "COMMITTEE_FLOOR", **floor_status(found, now), **read}
    return _by_its_file(role, answer | {"next_requests": offered})


def _by_its_file(role: str | None, answer: dict[str, Any]) -> dict[str, Any]:
    """The CRO's card runs its route's own commands alone (`MEMBER_COMMANDS`), and the command of a
    message offered whole is another one, which its app would refuse. So its words hold it."""
    offers = answer.get("next_requests") or {}
    whole = {
        name: {field: said for field, said in message.items() if said not in (None, [], {})}
        for name, offer in offers.items()
        if role == "CRO"
        and (message := offer.get("committee_message") or {}).get("text")
        and None not in (message.get("lines") or {}).values()
    }
    if not whole:
        return answer
    words = [
        BY_ITS_FILE.format(name=name, message=json.dumps(message, ensure_ascii=False))
        for name, message in whole.items()
    ]
    left = {name: offer for name, offer in offers.items() if name not in whole}
    return answer | {"detail": " ".join([answer["detail"], *words]), "next_requests": left}


def _turn_offers(
    floor: Floor, request: PortfolioResearchOperationRequest, task: str
) -> dict[str, dict[str, Any]]:
    """A member's turn as offers alike: its challenge on what it objects to, its words to
    write, beside its pass ready to send; never the pass alone."""
    role = request.committee_role
    member = {k: getattr(request, k) for k in ("committee_role", "committee_key")}
    sent = {"operation": "COMMITTEE_SUBMIT", **member, "update_task_id": task}
    mine = [m for m in floor.messages if m["role"] == role]
    objects = [p for m in mine for p, said in m["positions"].items() if said == "OBJECT"]
    offers = {
        "challenge": sent
        | {"committee_message": {"kind": "CHALLENGE", "text": None, "targets": objects}},
    }
    # A PASS needs the member's stance (`_turn_refused`), so a member without one is offered none.
    if _stance_in(floor, role):
        offers["pass"] = sent | {"committee_message": {"kind": "PASS", "text": "Nothing to add."}}
    return offers


def _stance_step(floor: Floor, member: dict[str, Any], now: datetime) -> dict[str, Any]:
    """A member's step while the round is blind: its own stance, offered while `_late` still
    admits it; else the wait for the reveal, naming whose stances it waits on."""
    owed = _stances_owed(floor, now)
    if member["committee_role"] in owed:
        sent = member | {"update_task_id": floor.opened["update_task_id"]}
        stance = sent | {"committee_message": {"kind": "STANCE", "text": None}}
        return {
            "next_action": "SEND_YOUR_STANCE",
            "detail": SEND_STANCE.format(roles=_named(owed)),
            "next_requests": {"stance": {"operation": "COMMITTEE_SUBMIT", **stance}},
        }
    return {"next_action": "WAIT_FOR_THE_REVEAL", "detail": WAIT_REVEAL.format(roles=_named(owed))}


def _stances_owed(floor: Floor, now: datetime) -> list[str]:
    """The stances the blind round still waits on, specialists first: each one not in that its
    sender may still send. Past the stance window a specialist's is LATE (`_late`), so only the
    PM's, which the reveal always needs, is still owed."""
    closed = not _stance_window_open(floor, now)
    return [r for r in (*ROLES[1:], "PM") if not _stance_in(floor, r) and (r == "PM" or not closed)]


def _stance_window_open(floor: Floor, now: datetime) -> bool:
    """Whether a specialist's stance is still admitted: before `stances_close_at` (`_late`)."""
    return now < datetime.fromisoformat(floor.opened["stances_close_at"])


def _stance_in(floor: Floor, role: str | None) -> bool:
    """Whether this role's stance is on the floor."""
    return any(m["role"] == role and m["kind"] == "STANCE" for m in floor.messages)


def _named(roles: Sequence[str]) -> str:
    """Roles in words: `PM`, `RISK and PM`, `ALPHA, RISK and PM`."""
    return " and ".join([", ".join(roles[:-1]), roles[-1]] if len(roles) > 1 else roles)


def _passed_turn(floor: Floor, role: str | None) -> bool:
    """Whether this specialist passed its one turn: it has nothing to add, and its part ends."""
    return role in ROLES[1:] and any(
        m["role"] == role and m["kind"] == "PASS" for m in floor.messages
    )


def _pm_debate_step(floor: Floor, member: dict[str, Any], now: datetime) -> dict[str, Any]:
    """The PM's step on a debating floor: its owed ruling or verdict, else its wait on the
    specialists whose turns are the floor's next step."""
    return _pm_step(floor, member, now) or {
        "next_action": "WAIT_FOR_THE_TURNS",
        "detail": WAIT_TURNS.format(roles=_named(floor_status(floor, now)["waiting_on"])),
    }


def _pm_step(floor: Floor, member: dict[str, Any], now: datetime) -> dict[str, Any]:
    """The PM's step on a debating floor, so its read names the floor's next mover: each ruling
    it owes while the floor debates, beside the verdict once the debate has settled (past the
    discussion window an unruled challenge no longer holds it); nothing while a specialist's turn
    is the step, when its wait waits."""
    sent = member | {"update_task_id": floor.opened["update_task_id"]}
    owed = sorted(_owed_challenges(floor, "PM"), key=lambda alias: int(alias[1:]))
    offers = _rulings(owed, sent)
    verdict = settled(floor, now)
    if verdict:
        offers |= {
            f"verdict:{outcome}": {
                "operation": "COMMITTEE_SUBMIT",
                **sent,
                "committee_message": {"kind": "VERDICT", "text": None, "outcome": outcome},
            }
            for outcome in sorted(OUTCOMES["VERDICT"])
        }
    elif not owed:
        return {}
    step = ("RULE_THE_CHALLENGES", RULE_OWED) if owed else ("GIVE_THE_VERDICT", GIVE_VERDICT)
    detail = f"{step[1]} {MESSAGE_TEMPLATE_RULES}" if verdict else step[1]
    return {"next_action": step[0], "detail": detail, "next_requests": offers}


def _rulings(owed: Sequence[str], member: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Each owed ruling as a template: once per challenge and outcome, its words left to the
    PM."""
    return {
        f"rule:{challenge}:{outcome}": {
            "operation": "COMMITTEE_SUBMIT",
            **member,
            "committee_message": {"kind": "RULING", "text": None, "reply_to": challenge}
            | {"outcome": outcome, "targets": [], "positions": {}},
        }
        for challenge in owed
        for outcome in sorted(OUTCOMES["RULING"])
    }


def _opened(
    floor: Floor, session: tuple[str, str], task: str, now: datetime, said: str | None
) -> dict[str, Any]:
    """The open's answer, with the PM's key and route for the session that opened the floor.

    Another session is told whose they are and offered the floor's read.
    """
    mine = floor.opened["session"] == list(session)
    # Each specialist reads its bundle by `alphalattice bundle prepare`, its key in it.
    bundles = {
        f"bundle:{member}": {
            "operation": "AGENT_BUNDLE_PREPARE",
            "agent_role": member,
            "task_id": task,
            "bundle_directory": None,
        }
        for member in COMMITTEE_MEMBER_AGENTS
    }
    read = {"read": {"operation": "COMMITTEE_READ", "update_task_id": task}}
    step: dict[str, Any] = {"detail": OPENER_WORDS, "next_requests": read}
    if mine:
        # The opener's next steps: the members, then its own stance before any wait.
        pm = {"committee_role": "PM", "committee_key": floor.key("PM")}
        # A reopen after lost context resumes the PM's step at the floor's stage; a closed
        # floor's is its read, which offers the report.
        stage = floor.stage(now)
        step = (
            _stance_step(floor, pm, now)
            if stage == "STANCES"
            else _pm_debate_step(floor, pm, now)
            if stage == "DEBATE"
            else {"next_requests": read}
        )
        # Past the stance window no member's stance can arrive, so the PM's stance is alone.
        if step.get("next_action") == "SEND_YOUR_STANCE" and _stance_window_open(floor, now):
            step |= {"next_action": "START_THE_MEMBERS_THEN_SEND_YOUR_STANCE"}
            step |= {"detail": opens_with(session[0])}
    members_may_send = floor.stage(now) == "STANCES" and _stance_window_open(floor, now)
    return {
        "status": "COMMITTEE_OPEN",
        "stage": floor.stage(now),
        **(
            {
                "pm_key": floor.key("PM"),
                **({} if floor.one_pass else {"pm_route": pm_route(floor, said)}),
                **pm_citations(floor),
            }
            if mine
            else {}
        ),
        **{k: v for k, v in step.items() if k != "next_requests"},
        # Once no member's stance can arrive, the PM's own step is its next move, without them.
        "next_requests": {
            **step.get("next_requests", {}),
            **(bundles if not mine or members_may_send else {}),
        },
    }


def _turn_open(floor: Floor, role: str | None, now: datetime) -> bool:
    """Whether this specialist may still take its turn: its turn not yet taken, and the
    discussion window, past which `_late` refuses it, still open. A specialist whose stance
    missed its window may still challenge or reply, and `settled` waits on its turn."""
    if floor.one_pass:
        return False
    kinds = {m["kind"] for m in floor.messages if m["role"] == role}
    open_ = role in ROLES[1:] and not kinds & TURN
    return open_ and not floor.discussion_over(now)


class _FloorRefused(ValueError):
    """A rule refusal holds the floor snapshot the submission inspected."""

    def __init__(self, rule: str, floor: Floor) -> None:
        super().__init__(f"committee.message_refused:{rule}")
        self.floor = floor


def submit(
    store: GoalStore,
    task: str,
    member: tuple[str, str | None],
    message: CommitteeMessage,
    now: datetime,
    *,
    provenance: RequestProvenance | None = None,
) -> str:
    """Take a keyed message by the round rules; an identical keyed replay keeps its author."""
    with store.deciding():
        floor = floor_of(store, task)
        if floor is None:
            raise ValueError("committee.not_open")
        (role, key), (senders, stages, answers) = member, RULES[message.kind]
        # A member's message resent as it stands answers with its first admission, spending nothing.
        same = _same(floor, role, message)
        floor = _admit_member(floor, role, key, provenance, same=same)
        if same is not None:
            return str(same["id"])
        if floor.one_pass and message.kind not in {"STANCE", "VERDICT"}:
            raise ValueError("committee.message_refused:ONE_PASS")
        stage, mine = floor.stage(now), [m for m in floor.messages if m["role"] == role]
        known = _known(floor)
        target = next((m for m in floor.messages if m["id"] == message.reply_to), None)
        fits = target is not None and answers in {"ANY", target["kind"], target.get("outcome")}
        ruled = _ruled(floor, message)
        spoken = sum(m["kind"] not in {"STANCE", "PASS"} for m in mine)
        named = _aliases_named(message)
        for rule, broken in (
            ("ROLE", role not in senders),
            (stage, stage not in stages),
            ("STANCE_IN", message.kind == "STANCE" and any(m["kind"] == "STANCE" for m in mine)),
            ("LATE", _late(floor, role, message, now)),
            ("TURN", _turn_refused(mine, message)),
            (
                "CAP",
                message.kind not in {"STANCE", "PASS"} and role != "PM" and spoken >= MESSAGE_CAP,
            ),
            ("TARGET", any(t not in known for t in named)),
            ("SHAPE", misshapen(message)),
            ("REPLY_TO", answers is not None and (not fits or ruled is not None)),
        ):
            if broken:
                raise _FloorRefused(rule, floor)
        if content := _content_rule(floor, role, message, now, named):
            raise _FloorRefused(content, floor)
        number = f"M{len(floor.messages) + 1}"
        entry = {
            "update_task_id": task,
            "id": number,
            "role": role,
            "at": now.isoformat(),
            "author_session": floor.author_session,
        }
        store.attribute(
            floor.goal_id, {"committee_message": {**entry, **message.model_dump(mode="json")}}
        )
        return number


def _content_rule(
    floor: Floor, role: str, message: CommitteeMessage, now: datetime, named: Sequence[str]
) -> str | None:
    """The checks after shape and reply-to, also required of a whole repair."""
    if _holds_verdict(floor, message, now):
        return "UNRULED"
    if message.kind not in {"PERSON_ANSWER", "STANCE", "REPLY"} and _holds_figure(
        ALIAS.sub("", message.text)
    ):
        return "NUMBER"
    if _unsourced(floor, role, message):
        return "FACTS"
    if _off_agenda(message, named, _agenda_points(floor, role, message)):
        return "AGENDA"
    if _unexplained(floor, role, message):
        return "LINES"
    return None


def _turn_refused(mine: Sequence[dict[str, Any]], message: CommitteeMessage) -> bool:
    """A member that passed sends nothing more; a PASS needs its stance, no spoken turn and no
    target or position."""
    kinds = {m["kind"] for m in mine}
    return "PASS" in kinds or (
        message.kind == "PASS"
        and (
            "STANCE" not in kinds
            or bool(kinds & TURN)
            or bool(message.targets or message.positions)
        )
    )


def _aliases_named(message: CommitteeMessage) -> tuple[str, ...]:
    """Every alias a message names: its targets, its positions' keys and its text's."""
    return (*message.targets, *message.positions, *ALIAS.findall(message.text))


def _off_agenda(
    message: CommitteeMessage, named: Sequence[str], points: set[str] | None
) -> list[str]:
    """The points a message names off the agenda, in alias order: no message names an unraised
    point, and a stance judges only agenda or raised points, beside any holding it objects to or
    supports by its own alias (a suggestion's source)."""
    if points is None:
        return []
    judged = {a for a in message.positions if not a.startswith("H")}
    off = {a for a in named if a.startswith("T") and a not in points}
    off |= judged - points if message.kind == "STANCE" else set()
    return sorted(off, key=lambda a: (a[0], int(a[1:] or 0) if a[1:].isdigit() else 0, a))


def _agenda_points(floor: Floor, role: str | None, message: CommitteeMessage) -> set[str] | None:
    """The agenda and raised points, plus one point explicitly raised by this PM reply."""
    bounded = agenda_view(floor).get("agenda")
    if bounded is None:
        return None
    allowed = set(bounded["aliases"]) | set(bounded["raised"])
    if role == "PM" and message.kind == "REPLY":
        allowed.update(next(((a,) for a in bounded["below"] if a in message.positions), ()))
    return allowed


def _member_fact_aliases(floor: Floor, role: str | None) -> list[str]:
    """The fact and named absence aliases beside this member's questions."""
    questions = QUESTIONS.get(role, {}) if role is not None else {}
    return [f["alias"] for f in floor.opened.get("facts", ()) if f["question"] in questions]


def _unsourced(floor: Floor, role: str, message: CommitteeMessage) -> bool:
    """A RESERVE that cites none of the floor's facts while the member's questions hold some."""
    if "RESERVE" not in message.positions.values() or not _member_fact_aliases(floor, role):
        return False
    return not {f["alias"] for f in floor.opened.get("facts", ())}.intersection(
        ALIAS.findall(message.text)
    )


def _unexplained(floor: Floor, role: str | None, message: CommitteeMessage) -> dict[str, str]:
    """The holdings the Review would show this message against without its reason, each with why:
    the aliases its reason names, or nothing where neither it nor its member's stance wrote one.
    The trial asks for none."""
    if floor.one_pass or role not in ROLES:
        return {}
    sent = {"id": "", "role": role, **message.model_dump(mode="json")}
    heard, known = replace(floor, messages=[*floor.messages, sent]), _known(floor)

    against = (
        (alias, _line_on(heard, sent, alias))
        for alias, by in _held_positions(heard).items()
        if by.get(role, ("", None)) in {("OBJECT", ""), ("CHALLENGE", "")}
    )
    judged = {alias: (line, ", ".join(aliases_in(line, known))) for alias, line in against}
    return {alias: named for alias, (line, named) in judged.items() if named or not line}


def _after_window_rows(
    floor: Floor, now: datetime, named: Mapping[str, str]
) -> list[tuple[str, dict[str, str], str, dict[str, Any]]]:
    """The report's rows for silent turns and challenges that stood unruled, by name."""
    Row = tuple[str, dict[str, str], str, dict[str, Any]]
    silent: list[Row] = [
        (PASSED_SILENT, {"member": member}, PASSED_SILENT.format(member=member), {})
        for member in floor.silent(now)
    ]
    unruled: list[Row] = [
        (
            UNRULED_ON if named[challenge] else "Challenge stood unruled",
            {"message": challenge, "targets": named[challenge]},
            next(m["text"] for m in floor.messages if m["id"] == challenge),
            {},
        )
        for challenge in sorted(_owed_challenges(floor, "PM"), key=lambda alias: int(alias[1:]))
    ]
    return [*silent, *unruled]


def _for_you(
    visible: Sequence[Mapping[str, Any]],
    role: str | None,
    seen: int,
    addressed: Callable[[Mapping[str, Any]], bool],
    owed: set[str],
) -> list[str]:
    """What the floor addresses to this member past what it has seen, and what it still owes."""
    return [
        m["id"]
        for m in visible
        if role is not None
        and m["role"] != role
        and ((int(m["id"][1:]) > seen and addressed(m)) or m["id"] in owed)
    ]


def floor_status(floor: Floor, now: datetime) -> dict[str, Any]:
    """Where the floor stands and whom it waits on, the line a wait leads with.

    Args:
        floor: The floor.
        now: The Host's clock.

    Returns:
        `floor_status` (STANCES, OPEN, SETTLED, WINDOW_PASSED or CLOSED) and `waiting_on`, the
        roles the floor waits for, specialists first.
    """
    stage, revealed = floor.stage(now), floor.revealed_at()
    minutes = floor.opened.get("discussion_minutes")
    closes = revealed + timedelta(minutes=minutes) if revealed and minutes else None
    window = {"discussion_closes_at": closes.isoformat() if closes else None}
    return window | _standing(floor, stage, now)


def _standing(floor: Floor, stage: str, now: datetime) -> dict[str, Any]:
    """`floor_status` and `waiting_on` for `floor_status`."""
    if stage != "DEBATE":
        waiting = _stances_owed(floor, now) if stage == "STANCES" else []
        return {"floor_status": stage, "waiting_on": waiting}
    if floor.discussion_over(now) or settled(floor, now):
        status = "WINDOW_PASSED" if floor.discussion_over(now) else "SETTLED"
        return {"floor_status": status, "waiting_on": ["PM"]}
    turns = [r for r in ROLES[1:] if _turn_open(floor, r, now)]
    owed = ["PM"] if _owed_challenges(floor, "PM") else []
    return {"floor_status": "OPEN", "waiting_on": turns + owed}


def _owed_challenges(floor: Floor, role: str | None) -> set[str]:
    """A challenge stays the PM's until ruled, whatever its wait has seen."""
    if role != "PM":
        return set()
    ruled = {m["reply_to"] for m in floor.messages if m["kind"] == "RULING"}
    return {m["id"] for m in floor.messages if m["kind"] == "CHALLENGE"} - ruled


def _late(floor: Floor, role: str, message: CommitteeMessage, now: datetime) -> bool:
    """A specialist's stance after its window, or its turn after the discussion window."""
    if role == "PM":
        return False
    if message.kind == "STANCE":
        return now >= datetime.fromisoformat(floor.opened["stances_close_at"])
    return message.kind in TURN and floor.discussion_over(now)


def _holds_verdict(floor: Floor, message: CommitteeMessage, now: datetime) -> bool:
    """An unruled challenge holds a VERDICT inside the discussion window, never past it."""
    return bool(_unruled(floor, message)) and not floor.discussion_over(now)


def _unruled(floor: Floor, message: CommitteeMessage) -> list[str]:
    """The challenges no ruling answers yet, which a VERDICT waits for; none for another kind."""
    if message.kind != "VERDICT":
        return []
    ruled = {m["reply_to"] for m in floor.messages if m["kind"] == "RULING"}
    return [m["id"] for m in floor.messages if m["kind"] == "CHALLENGE" and m["id"] not in ruled]


def _owed(
    floor: Floor | None,
    request: PortfolioResearchOperationRequest,
    member: dict[str, Any],
    rule: str,
    now: datetime,
) -> dict[str, Any]:
    """For a verdict refused UNRULED, each ruling it owes as a template: once per unruled
    challenge and outcome, its words left to the PM. For a NUMBER refusal whose every typed
    figure is a name the floor holds under an alias, the same message with those aliases. For an
    objection without a reason the person can read, the same message with each line it owes left
    to its author and every other line kept."""
    message = request.committee_message
    if rule == "CLOSED" and floor is not None:
        return {"report": delivery(floor)}
    if rule == "AGENDA":
        assert floor is not None
        assert message is not None
        return _within_agenda(floor, request, message, member)
    if rule == "TARGET" and floor is not None and message is not None:
        return _aliased(floor, message, member)
    if rule == "LINES" and floor is not None and message is not None:
        blank = dict.fromkeys(_unexplained(floor, request.committee_role, message))
        sent = message.model_dump(mode="json") | {"lines": {**message.lines, **blank}}
        return {"corrected": {"operation": "COMMITTEE_SUBMIT", **member, "committee_message": sent}}
    renamed = _typed(floor, message)[1] if rule == "NUMBER" else None
    if message is not None and renamed and not _holds_figure(ALIAS.sub("", renamed)):
        sent = message.model_dump(mode="json") | {"text": renamed}
        return {"corrected": {"operation": "COMMITTEE_SUBMIT", **member, "committee_message": sent}}
    owed = [] if floor is None or message is None or rule != "UNRULED" else _unruled(floor, message)
    return _rulings(owed, member)


def _within_agenda(
    floor: Floor,
    request: PortfolioResearchOperationRequest,
    message: CommitteeMessage,
    member: dict[str, Any],
) -> dict[str, Any]:
    """An AGENDA refusal's way back: the same message without its unraised below-line points,
    or only the schema when its text names one."""
    aliases = _agenda_points(floor, request.committee_role, message)
    assert aliases is not None
    blocked = set(floor.opened["agenda"]["below"]) - aliases
    offered = {"schema": schema_request("COMMITTEE_SUBMIT")}
    if blocked & set(ALIAS.findall(message.text)):
        return offered
    sent = message.model_dump(mode="json") | {
        "positions": {
            a: p
            for a, p in message.positions.items()
            if a in aliases or a.startswith("H") or (message.kind != "STANCE" and a not in blocked)
        },
        "targets": [a for a in message.targets if a not in blocked],
    }
    return offered | {
        "corrected": {"operation": "COMMITTEE_SUBMIT", **member, "committee_message": sent},
    }


def _aliased(floor: Floor, message: CommitteeMessage, member: dict[str, Any]) -> dict[str, Any]:
    """A message whose only unknown names are points typed by their kind, holdings by their
    name or members by their role, offered with their aliases: a kind names each of its
    points, and a role, never a target, leaves it."""
    names: dict[str, list[str]] = {h["name"]: [h["alias"]] for h in floor.opened["holdings"]}
    names |= {role: [] for role in ROLES}
    for point in floor.opened["tension_points"]:
        names.setdefault(point["kind"], []).append(point["alias"])
    known = _known(floor)
    named = [*message.targets, *message.positions]
    if any(n not in known and n not in names for n in named) or any(
        a not in known for a in ALIAS.findall(message.text)
    ):
        return {}

    def alias(name: str) -> list[str]:
        return [name] if name in known else names[name]

    sent = message.model_dump(mode="json") | {
        "positions": {a: p for n, p in message.positions.items() for a in alias(n)},
        "targets": list(dict.fromkeys(a for n in message.targets for a in alias(n))),
    }
    return {"corrected": {"operation": "COMMITTEE_SUBMIT", **member, "committee_message": sent}}


def _known(floor: Floor) -> set[str]:
    """Every alias the floor shows its members: points, holdings, components and messages."""
    known = {p["alias"] for p in floor.opened["tension_points"]} | {m["id"] for m in floor.messages}
    known |= {f["alias"] for f in floor.opened.get("facts", ())}
    return known | {a for h in floor.opened["holdings"] for a in (h["alias"], *h.get("scores", {}))}


_BETWEEN_WORDS: Final = re.compile(r"[\s\u3000-\u303f\u4e00-\u9fff\uff00-\uff0f\uff1a-\uff20]+")
"""What stands between two typed words: space, or Chinese, which is written with none."""


def _holds_figure(text: str) -> bool:
    """Whether a text types a figure. A Chinese numeral is a word, as "one" is: 一 stands in
    一致 and 进一步, which count nothing."""
    return any(c.isnumeric() and not c.isalpha() for c in text)


def _typed(floor: Floor | None, message: CommitteeMessage | None) -> tuple[list[str], str]:
    """The figures a message types outside an alias, and its text with each that is a
    holding's name on the floor replaced by the holding's alias."""
    text = "" if message is None else message.text
    names = {} if floor is None else {h["name"]: h["alias"] for h in floor.opened["holdings"]}
    words = (word.strip(".,;:!?()") for word in _BETWEEN_WORDS.split(ALIAS.sub("", text)))
    typed = [word for word in words if _holds_figure(word)]
    for word in typed:
        whole = re.compile(rf"(?<!\w){re.escape(word)}(?!\w)", re.ASCII)
        text = whole.sub(names.get(word, word), text)
    return typed, text


def _same(floor: Floor, role: str, message: CommitteeMessage) -> Mapping[str, Any] | None:
    """This member's message already on the floor exactly as sent, if any; its optional short
    lines are no part of what it says, so those first admitted stay."""
    sent = message.model_dump(mode="json", exclude={"lines"})
    mine = (m for m in floor.messages if m["role"] == role)
    return next((m for m in mine if all(m.get(k) == v for k, v in sent.items())), None)


def _ruled(floor: Floor | None, message: CommitteeMessage | None) -> dict[str, Any] | None:
    """The ruling already on the floor for the challenge a RULING answers; None otherwise."""
    if floor is None or message is None or message.kind != "RULING":
        return None
    rulings = (m for m in floor.messages if m["kind"] == "RULING")
    return next((m for m in rulings if m["reply_to"] == message.reply_to), None)


def _elsewhere(
    store: GoalStore, request: PortfolioResearchOperationRequest, now: datetime
) -> dict[str, Any]:
    """Where a request naming no open committee goes: the one open floor its member's key
    admits, the same request filled with that update; else each open floor's read."""
    floors = [floor_of(store, task) for task in store.committee_tasks()]
    open_ = [f for f in floors if f is not None and f.seed and f.stage(now) != "CLOSED"]
    role, key, message = request.committee_role, request.committee_key, request.committee_message
    admitting = [f for f in open_ if role is not None and f.admits(role, key)]
    tasks = [str(f.opened["update_task_id"]) for f in open_]
    if len(admitting) != 1:
        reads = {
            f"floor:{task}": {"operation": "COMMITTEE_READ", "update_task_id": task}
            for task in tasks
        }
        return {"open_committees": tasks, "next_requests": reads}
    given = {
        "committee_role": role,
        "committee_key": key,
        "committee_message": message.model_dump(mode="json") if message else None,
        "committee_seen": request.committee_seen,
    }
    same = {"operation": request.operation, "update_task_id": admitting[0].opened["update_task_id"]}
    same |= {name: value for name, value in given.items() if value is not None}
    return {
        "open_committees": tasks,
        "next_action": "SEND_THE_CORRECTED_MESSAGE",
        "next_requests": {"corrected": same},
    }


def _read_fields(request: PortfolioResearchOperationRequest, rule: str) -> dict[str, Any]:
    """The member's own fields for its floor read; a key not the member's reads as anyone."""
    given = {"committee_role": request.committee_role, "committee_key": request.committee_key}
    member = {"update_task_id": str(request.update_task_id)}
    return (
        member
        if rule in {"ROLE", "KEY", "MEMBER"}
        else member | {k: v for k, v in given.items() if v}
    )


def misshapen(message: CommitteeMessage) -> bool:
    """Whether a message takes an outcome or reply its kind does not, or lacks one it must."""
    answers = RULES[message.kind][2] is not None
    return (
        message.outcome not in OUTCOMES.get(message.kind, {None})
        or (message.reply_to is None) == answers
    )


def _rule_words(
    floor: Floor | None,
    message: CommitteeMessage | None,
    rule: str,
    corrected: bool,
    role: str | None = None,
) -> dict[str, Any]:
    """The rule's words name its figures, the points named off the agenda and any text the
    author must revise; a rule that refuses for two causes says the one it met, or both."""
    size = len(getattr(floor, "opened", {}).get("agenda", {}).get("aliases", ()))
    off = (
        _off_agenda(message, _aliases_named(message), _agenda_points(floor, role, message))
        if rule == "AGENDA" and floor is not None and message is not None
        else []
    )
    other = [alias for alias in off if not alias.startswith("T")]  # a stance's key, no point
    first = [alias for alias in off if alias not in other]
    if rule == "LINES" and floor is not None and message is not None:
        why = _unexplained(floor, role, message)
        off, first = list(why), [alias for alias, named in why.items() if not named]
        other = [f"{alias} ({named})" for alias, named in why.items() if named]
    facts = _member_fact_aliases(floor, role) if rule == "FACTS" and floor is not None else []
    causes = [(RULE_WORDS[rule], first or facts or _typed(floor, message)[0])]
    if other:
        causes = [*(causes if first else ()), (OTHER_CAUSE_WORDS[rule], other)]
    detail = " ".join(words.replace("{subject}", ", ".join(named)) for words, named in causes)
    words: dict[str, Any] = {"detail": detail, "rule": rule}
    if rule == "FACTS":
        words |= {"fact_aliases": facts, "author_revision_fields": ["committee_message.text"]}
    if rule == "AGENDA":
        bounded = agenda_view(floor)["agenda"] if floor else {"aliases": [], "raised": []}
        points = [*bounded["aliases"], *bounded["raised"]]  # named in the words: no floor read
        words |= {"agenda_size": size, "agenda_points": points}
        words["detail"] = words["detail"].replace("{points}", ", ".join(points))
        words["off_agenda"] = off
        if not corrected:
            words["author_revision_fields"] = ["committee_message.text"]
    if rule == "LINES":
        words["author_revision_fields"] = [f"committee_message.lines.{alias}" for alias in off]
    if rule in {"NUMBER", "TARGET"} and floor is not None:  # what may be named, by alias
        words["aliases"] = sorted(_known(floor), key=lambda a: (a[0], int(a[1:] or 0)))
    return words


def _may_send(floor: Floor | None, rule: str, role: str | None, now: datetime) -> dict[str, Any]:
    """A ROLE refusal names what this sender may send at the floor's stage."""
    if rule != "ROLE" or floor is None:
        return {}
    stage = floor.stage(now)
    sends = [
        k
        for k, (who, at, _) in RULES.items()
        if role in who and stage in at and (not floor.one_pass or k in {"STANCE", "VERDICT"})
    ]
    return {"may_send": sends, "detail": RULE_WORDS["ROLE"].replace("{subject}", ", ".join(sends))}


def _corrected(
    floor: Floor | None, request: PortfolioResearchOperationRequest, rule: str, now: datetime
) -> dict[str, Any]:
    """Answer the refusal from the same floor that judged it."""
    if rule not in RULE_WORDS:
        return {}
    member = _read_fields(request, rule)
    message = request.committee_message
    owed = _owed(floor, request, member, rule, now)
    words = _rule_words(floor, message, rule, "corrected" in owed, request.committee_role)
    words |= _may_send(floor, rule, request.committee_role, now)
    if rule in {"SHAPE", "REPLY_TO"} and message is not None and floor is not None:
        return (
            words
            | {"next_action": "REVISE_THE_MESSAGE"}
            | _shape_repair(floor, message, member, rule, now)
        )
    if rule == "FACTS" and message is not None:
        return words | {
            "next_action": "REVISE_THE_MESSAGE",
            "next_templates": {
                "stance": {
                    "operation": "COMMITTEE_SUBMIT",
                    **member,
                    "committee_message": message.model_dump(mode="json"),
                },
            },
        }
    lead = {"MEMBER": "START_THE_MEMBER", "CLOSED": "EXPORT_THE_REPORT"}.get(
        rule, "SEND_THE_CORRECTED_MESSAGE" if "corrected" in owed else "READ_THE_FLOOR"
    )
    return words | {
        "next_action": lead,
        "next_requests": {"floor": {"operation": "COMMITTEE_READ", **member}, **owed},
    }


def _shape_repair(
    floor: Floor, message: CommitteeMessage, member: dict[str, Any], rule: str, now: datetime
) -> dict[str, Any]:
    """The one whole message the floor and the author's words determine, else what is still the
    author's: the message it answers, its outcome, or another rule its text breaks."""

    def ends(repair: str, subject: str = "") -> dict[str, Any]:
        ending = REPAIR_WORDS[repair].replace("{subject}", subject)
        return {"detail": RULE_WORDS[rule].replace("{subject}", ending)}

    if (ruling := _ruled(floor, message)) is not None:  # it stands, and no correction changes it
        return ends("none") | {"ruled_by": ruling["id"]}
    answers, outcomes = RULES[message.kind][2], OUTCOMES.get(message.kind)
    ruled = {m["reply_to"] for m in floor.messages if m["kind"] == "RULING"}
    eligible = [
        m["id"]
        for m in floor.messages
        if answers in {"ANY", m["kind"], m.get("outcome")}
        and not (message.kind == "RULING" and m["id"] in ruled)
    ]
    if answers is not None and not eligible:
        return ends("none")
    sent = message.model_dump(mode="json")
    if answers is None:
        sent["reply_to"] = None
    elif message.reply_to not in eligible:
        sent["reply_to"] = eligible[0] if len(eligible) == 1 else None
    if outcomes is None:
        sent["outcome"] = None
    outcome_needed = (
        f"outcome: {', '.join(sorted(outcomes))}"
        if outcomes is not None and message.outcome not in outcomes
        else ""
    )
    missing = []
    if answers is not None and (
        sent["reply_to"] is None or (outcome_needed and message.reply_to not in eligible)
    ):
        missing.append(f"reply_to: {', '.join(eligible)}")
    if outcome_needed:
        missing.append(outcome_needed)
    if missing:
        return ends("choose", " / ".join(missing))
    role = member["committee_role"]
    if broken := _content_rule(floor, role, message, now, _aliases_named(message)):
        return ends("revise", broken)
    return ends("send") | {
        "next_action": "SEND_THE_CORRECTED_MESSAGE",
        "next_templates": {
            "corrected": {"operation": "COMMITTEE_SUBMIT", **member, "committee_message": sent}
        },
    }


def bundle_agent_type(role: str) -> str:
    """The native subagent name for a committee bundle's recorded role."""
    if role not in COMMITTEE_MEMBER_AGENTS:
        raise ValueError(f"agent_bundle.role_unknown:{role}")
    return COMMITTEE_MEMBER_AGENTS[role]


def reader_of(role: str) -> str:
    """The native subagent that reads a bundle prepared for this role on no committee's floor."""
    return REVIEWERS.get(role) or f"alphalattice_{role.lower()}"


def reads_bundles(agent: str) -> bool:
    """Whether bundles are prepared for this native subagent, so that each work it took part in
    names it."""
    readers = {reader_of(role) for role in get_args(AgentRole.__value__)}
    return agent in readers | {*COMMITTEE_MEMBER_AGENTS.values()}


def context(floor: Floor, now: datetime) -> dict[str, Any]:
    """The exact publication's committee session and standing, without member credentials."""
    return {
        "goal_id": str(floor.goal_id),
        "update_task_id": floor.opened["update_task_id"],
        "review_selector": dict(floor.opened["selector"]),
        "native_host": floor.opened["session"][0],
        "native_session_id": floor.opened["session"][1],
        "stage": floor.stage(now),
        "verdict": verdict(floor, now),
        "specialists": list(COMMITTEE_MEMBER_AGENTS.values()),
    }


def state(floor: Floor, role: str | None, seen: int, now: datetime) -> dict[str, Any]:
    """The floor as a member, or the person's page, reads it after `seen` messages.

    A stance is withheld until the reveal, but a member reads its own. `for_you` names what is
    addressed to the reader: the revealed stances, a challenge for the PM, a reply or ruling on
    its message, or the close.
    """
    summary, known = context(floor, now) | agenda_view(floor), _known(floor)
    stage, held = summary["stage"], floor.opened["holdings"]
    authors = {m["id"]: m["role"] for m in floor.messages}
    visible = [m for m in floor.messages if stage != "STANCES" or m["role"] == role]

    def addressed(m: Mapping[str, Any]) -> bool:
        aimed = {authors.get(str(m.get("reply_to"))), *map(authors.get, m["targets"])} - {None}
        pm = role == "PM" and m["kind"] == "CHALLENGE"
        return stage == "CLOSED" or m["kind"] == "STANCE" or pm or role in aimed

    answers = {m["reply_to"]: m for m in floor.messages if m["kind"] == "PERSON_ANSWER"}
    items = [m for m in floor.messages if m.get("outcome") == "FOR_THE_PERSON"]
    return {
        **summary,
        **({} if floor.one_pass else {"strategy_package_id": floor.opened["strategy_package_id"]}),
        "schedule": floor.opened["schedule"],
        **{k: floor.opened[k] for k in ("stances_close_at", "closes_at", "holdings")},
        "stances_close_at_reading": moment_text(floor.opened["stances_close_at"]),
        "closes_at_reading": moment_text(floor.opened["closes_at"]),
        "session": floor.opened["session"],
        "labels": floor.opened.get("labels") or {},
        "holdings_count": sum(1 for h in held if h["weight"] > 0),
        "stances_in": sum(1 for m in floor.messages if m["kind"] == "STANCE"),
        "settled": settled(floor, now),
        "member_count": len(ROLES),
        "members": {r: _member(floor, r, stage) for r in ROLES},
        "member_cards": dict(CARDS),
        "member_agents": {r: member_agent(floor, r) for r in ROLES},
        "tension_points": _points(floor, stage, summary.get("agenda", {})),
        "questions": QUESTIONS,
        "facts": floor.opened.get("facts", []),
        "messages": [
            {
                **m,
                "text": render(m["text"], held, floor.opened.get("facts", ())),
                "target_text": render(", ".join(m["targets"]), held),
                "row": floor_row(floor, m),
                **(
                    {"lines": {a: short_line(t, known) for a, t in m["lines"].items()}}
                    if m.get("lines")
                    else {}
                ),
            }
            for m in visible
        ],
        "message_count": len(visible),
        "first_message_at": visible[0]["at"] if visible else None,
        "last_message_at": visible[-1]["at"] if visible else None,
        "standing_dissents": [m["id"] for m in standing_dissents(floor)],
        "for_you": _for_you(visible, role, seen, addressed, _owed_challenges(floor, role)),
        "person_items": [
            {
                "id": m["id"],
                "question": render(m["text"], held),
                "asked_at": m["at"],
                "answer": answers.get(m["id"], {}).get("text"),
                "answer_at": answers.get(m["id"], {}).get("at"),
                "relay_word": RELAY_WORD,
            }
            for m in items
        ],
        # Only others' messages advance it: a member's own may outnumber a stance still withheld.
        "seen": max([seen, *(int(m["id"][1:]) for m in visible if m["role"] != role)]),
        "delivery": delivery(floor),
        **(
            {
                "coverage": floor.opened["trial_coverage"],
                "tryout_review": {
                    "analysis_publication_hash": floor.opened["trial_analysis"],
                    "holdings": len(held),
                    "units": 1,
                    "analyst_bundles": 1,
                    "floor_passes": int(any(m["kind"] == "VERDICT" for m in visible)),
                    # A floor opened before the report said it has none.
                    **({"read": said} if (said := floor.opened.get("trial_read")) else {}),
                },
            }
            if floor.one_pass
            else {}
        ),
    }


def verdict(floor: Floor, now: datetime) -> dict[str, Any] | None:
    """The PM's verdict; the person decides when the floor closed without one."""
    given = next((m for m in floor.messages if m["kind"] == "VERDICT"), None)
    if given is not None:
        return {"outcome": given["outcome"], "text": given["text"], "at": given["at"]}
    if floor.stage(now) == "CLOSED":
        words = "The PM gave no verdict." if floor.revealed_at() is not None else NO_PM_STANCE
        return {"outcome": "FOR_THE_PERSON", "text": words, "at": None, "text_word": words}
    return None


def member_agent(floor: Floor, role: str) -> str:
    """The member's native identity under the session that opened its thread, with its unit."""
    for message in reversed(floor.messages):
        if message["role"] == role and message.get("author_session"):
            return str(message["author_session"])
    session, unit = floor.opened["session"][1], floor.opened.get("unit")
    if role in {"PM", "HOST"}:
        return str(session) if role == "PM" else "alphalattice-host"
    if floor.opened.get("member_sessions"):
        return ""  # Not observed yet; never invent a child identity for a new floor.
    return f"{session}:{_card(floor, role)}" + (f":{unit}" if unit else "")


_PROOFS: dict[str, dict[str, str] | None] = {}
"""Each session file's verdict by its claims' digest: keys and floors never change, so a file is
verified again only when its claims do, never on each usage read."""


def member_of(store: GoalStore, claims: Sequence[Mapping[str, Any]]) -> dict[str, str] | None:
    """The member a Claude session file shows by the keys it ran with, which this owner issued.

    A Claude Code subagent declares only its lead's session, so the Host cannot tell it from the
    lead by its requests; its own file can. Each claim (`native_usage.member_claims`) names a
    thread or a review bundle and the BLAKE3 digest of a key: a member key of that thread is this
    member's card, and the messages its accepted submits made (``spoke``) are its own.

    Returns:
        The one card the file's keys prove and, when it spoke on exactly one thread, that thread
        and its messages (``reference``); None for no proof, or for keys of more than one card.
    """
    seen = [[c.get(k) for k in ("key", "thread", "reference", "role", "spoke")] for c in claims]
    digest = canonical_hash([str(store.workspace), seen])
    if digest not in _PROOFS:
        if len(_PROOFS) > 1024:
            _PROOFS.clear()
        _PROOFS[digest] = _proof(store, claims)
    return _PROOFS[digest]


def _proof(store: GoalStore, claims: Sequence[Mapping[str, Any]]) -> dict[str, str] | None:
    cards: set[str] = set()
    spoke: dict[str, set[str]] = {}
    floors: dict[str, Floor | None] = {}
    for claim in claims:
        thread = claim.get("thread") or thread_id(str(claim.get("reference")))
        if thread not in floors:
            floors[thread] = thread_of(store, thread)
        floor = floors[thread]
        role = claim.get("role") or (floor.opened.get("role") if floor is not None else None)
        if floor is None or floor.seed is None or role not in {*ROLES[1:], *REVIEWERS}:
            continue
        own = blake3_digest(floor.key(str(role)).encode())
        if hmac.compare_digest(own, str(claim.get("key"))):
            cards.add(_card(floor, str(role)))
            if claim.get("spoke"):
                spoke.setdefault(thread, set()).update(map(str, claim["spoke"]))
    if len(cards) != 1:
        return None
    if len(spoke) != 1:
        return {"role": cards.pop()}
    ((thread, said),) = spoke.items()
    named = [thread]  # messages past the subject's bound stay as filed
    for one in sorted(said):
        if len(" ".join([*named, one])) <= SUBJECT_VALUE_CHARACTERS:
            named.append(one)
    return {"role": cards.pop(), "reference": " ".join(named)}


def _card(floor: Floor, role: str) -> str:
    """The card a thread's member speaks as: a seat's on the floor, a reviewer's on its bundle."""
    review = REVIEWERS if "bundle_reference" in floor.opened else {}
    return {**CARDS, **review, "HOST": "alphalattice_host"}[role]


def floor_row(floor: Floor, message: Mapping[str, Any]) -> dict[str, Any]:
    """A revealed Team row, with the recorded speaker and recipient under the lead's session."""
    vendor, session = floor.opened["session"]
    answered = next((m for m in floor.messages if m["id"] == message.get("reply_to")), None)
    # The protocol names the recipient: an answer goes to the PM, a reply to the role it answers.
    to = {"role": "PM"} if message["kind"] == "ANSWER" else answered or {}
    reply = (
        {
            "reply_to": _qualified(floor, answered["id"]),
            "recipient_id": _speaker(floor, to),
            "recipient_role": _card(floor, to["role"]),
        }
        if answered
        else {}
    )
    if message["kind"] == "ISSUE":  # from the lead to the member the bundle is for
        reply = {
            "recipient_id": member_agent(floor, floor.opened["role"]),
            "recipient_role": _card(floor, floor.opened["role"]),
        }
    task = floor.opened["update_task_id"]
    return {
        "event_kind": "NATIVE_COORDINATION_MESSAGE",
        "producer_id": "alphalattice-committee",
        "producer_session": task.replace("-", ""),
        "producer_sequence": int(message["id"][1:]),
        "occurred_at": message["at"],
        "summary": _fitted(floor, message),
        "subject": {
            "native_host": vendor,
            "native_session_id": session,
            "native_agent_id": _speaker(floor, message),
            "role": _card(floor, message["role"]),
            "message_kind": str(message["kind"]).lower(),
            "message_id": _qualified(floor, message["id"]),
            "reference": task,
            "input_channel": REVIEW_CHANNEL if "bundle_reference" in floor.opened else CHANNEL,
            "authorship_basis": "HOST_ACCEPTED",
            **({"relay_word": RELAY_WORD} if message["kind"] == "PERSON_ANSWER" else {}),
            **reply,
            **_references(floor, message),
        },
    }


def _speaker(floor: Floor, message: Mapping[str, Any]) -> str:
    """Own session joins usage; the card fallback reads legacy records only, until they retire."""
    if sender := message.get("author_session"):
        return str(sender)
    return str(member_agent(replace(floor, messages=[]), message["role"]))


def _qualified(floor: Floor, number: str) -> str:
    """A message's id as the Session reads it: a review thread's prefixed by its thread, so the
    M1 of each bundle's thread names its own message."""
    thread = floor.opened["update_task_id"]
    return f"{thread[:8]}-{number}" if "bundle_reference" in floor.opened else number


def _references(floor: Floor, message: Mapping[str, Any]) -> dict[str, str]:
    """A review row's bundle and, on its acceptance, the answer it accepted: what Outputs opens."""
    if "bundle_reference" not in floor.opened:
        return {}
    found = {"bundle_reference": floor.opened["bundle_reference"]}
    found["answer_reference"] = message.get("answer_reference")
    return {k: str(v) for k, v in found.items() if v}


def _fitted(floor: Floor, message: Mapping[str, Any]) -> str:
    """A message's rendered text within a conversation row's bound. A cut is named, and points to
    the whole message on the floor, so filing and the report never refuse a long message."""

    text = render(message["text"], floor.opened.get("holdings", ()))
    if len(text) <= SUMMARY_MAXIMUM_CHARACTERS:
        return text
    note = (
        f" … [cut at {SUMMARY_MAXIMUM_CHARACTERS} characters; the whole message is "
        f"{_qualified(floor, message['id'])} on the floor: alphalattice committee show "
        f"--update {floor.opened['update_task_id']}]"
    )
    return text[: SUMMARY_MAXIMUM_CHARACTERS - len(note)].rstrip() + note


def unfiled(floor: Floor, now: datetime) -> list[dict[str, Any]]:
    """The revealed messages not yet filed, as their goal conversation rows; none while blind."""
    if "selector" in floor.opened and floor.stage(now) == "STANCES":
        return []
    return [
        floor_row(floor, m)
        for m in floor.messages
        if m["id"] not in floor.filed
        and (m["kind"] != "ISSUE" or member_agent(floor, floor.opened["role"]))
    ]


def ruled_messages(floor: Floor) -> dict[str, str]:
    """Each ruled challenge's outcome: a ruling belongs to the one message it answers."""
    return {m["reply_to"]: m["outcome"] for m in floor.messages if m["kind"] == "RULING"}


def _positions_taken(floor: Floor) -> list[tuple[str, str, str, str | None]]:
    """Each member's last position on a point: the message that took it, the point, the position,
    and the challenge whose ruling adopted the point or handed it to the person; None while the
    position stands, since a rejected challenge settles nothing."""
    ruled = ruled_messages(floor)
    settled = {
        t: m["id"]
        for m in floor.messages
        if m["kind"] == "CHALLENGE" and ruled.get(m["id"], "REJECT") != "REJECT"
        for t in m["targets"]
    }
    since: dict[tuple[str, str], tuple[str, str]] = {}
    for m in floor.messages:
        for point, position in m["positions"].items():
            if since.get((m["role"], point), ("", ""))[1] != position:
                since[(m["role"], point)] = (m["id"], position)
    return [
        (message, point, position, settled.get(point))
        for (_role, point), (message, position) in since.items()
    ]


def standing_messages(floor: Floor) -> dict[str, dict[str, str]]:
    """What each member still holds, keyed by the message that holds it."""
    # A challenge stands while a ruling rejects it or none answers it; a position stands until
    # its member changes it on that point or a ruling adopts or hands the point to the person.
    ruled = ruled_messages(floor)
    held = {
        m["id"]: dict[str, str]()
        for m in floor.messages
        if m["kind"] == "CHALLENGE" and ruled.get(m["id"], "REJECT") == "REJECT"
    }
    for message, point, position, settled in _positions_taken(floor):
        if settled is None:
            held.setdefault(message, {})[point] = position
    return {m["id"]: held[m["id"]] for m in floor.messages if m["id"] in held}


def _suggested_objections(floor: Floor) -> dict[str, dict[str, str]]:
    """What the floor still holds or adopted, by the message that says it: `_suggestions` words
    each."""
    # An adopted challenge is the floor's objection to its targets: kept, never erased.
    adopted = {m["reply_to"] for m in floor.messages if m.get("outcome") == "ADOPT"}
    return standing_messages(floor) | {
        m["id"]: dict.fromkeys(m["targets"], "OBJECT") for m in floor.messages if m["id"] in adopted
    }


def _unsuggested_objections(
    floor: Floor,
) -> list[tuple[str, str, list[str], dict[str, str]]]:
    """The objections `_suggestions` words none of: the message, whether it is a challenge or a
    position, its holdings and the challenge that settled its point (`other_objections`)."""
    said, ruled = {m["id"]: m for m in floor.messages}, ruled_messages(floor)
    settled: dict[tuple[str, str], dict[str, str]] = {}
    for message, point, position, by in _positions_taken(floor):
        if by and said[by]["role"] != said[message]["role"]:
            settled.setdefault((message, by), {})[point] = position
    found: list[tuple[str, str, list[str], dict[str, str]]] = [
        (
            m["id"],
            "CHALLENGE",
            _suggested(floor, m["id"], dict.fromkeys(m["targets"], "OBJECT"), "OBJECT"),
            {},
        )
        for m in floor.messages
        if m["kind"] == "CHALLENGE" and ruled.get(m["id"]) != "ADOPT"
    ]
    return found + [
        (message, "OBJECT", _suggested(floor, message, on, "OBJECT"), {"settled_by": by})
        for (message, by), on in settled.items()
    ]


def other_objections(floor: Floor) -> list[dict[str, Any]]:
    """The objections `_suggestions` words none of, in its items' shape, with what became of each.

    They are each challenge not adopted, and each objection on a point another member's challenge
    settled. Such an objection names that challenge (`settled_by`): its point was adopted or handed
    to the person, and its own member was not answered.
    """
    said, held = {m["id"]: m for m in floor.messages}, floor.opened["holdings"]
    return [
        {
            "position": position,
            "text": render(said[message]["text"], held, floor.opened.get("facts", ())),
            "attribution_words": {
                "holdings": render(", ".join(aliases), held),
                "member": said[message]["role"],
                "message": message,
            },
            **_lines_on(floor, said[message], aliases),
            **settlement,
        }
        for message, position, aliases, settlement in _unsuggested_objections(floor)
        if aliases
    ]


_WEIGHT: Final = ("SUPPORT", "RESERVE", "OBJECT", "CHALLENGE")
"""What a member can hold of a holding, the mildest first."""


def _held_positions(floor: Floor) -> dict[str, dict[str, tuple[str, str]]]:
    """What each member holds of each holding, by alias and role, and the message that says so: its
    objection as the filed record has it, else its last position on a point that asks about the
    holding, neither on a holding those words set apart. Where it holds two, the stricter. What the
    Review shows and which objection must give its reason are both read here."""
    said = {m["id"]: m for m in floor.messages}
    adopted = {m["reply_to"] for m in floor.messages if m.get("outcome") == "ADOPT"}
    taken = [
        (alias, position, message)
        for message, point, position, _settled in _positions_taken(floor)
        if position != "OBJECT"
        for alias in _suggested(floor, message, {point: position}, position)
    ]
    taken += [
        (alias, "CHALLENGE" if message in adopted else "OBJECT", message)
        for message, on in _suggested_objections(floor).items()
        for alias in _suggested(floor, message, on, "OBJECT")
    ]
    taken += [
        (alias, position, message)
        for message, position, aliases, _settlement in _unsuggested_objections(floor)
        for alias in aliases
    ]
    held: dict[str, dict[str, tuple[str, str]]] = {}
    for alias, position, message in taken:
        mine = held.setdefault(alias, {})
        role = said[message]["role"]
        if role not in mine or _WEIGHT.index(position) > _WEIGHT.index(mine[role][0]):
            mine[role] = (position, message)
    return held


def stances_on_holdings(floor: Floor) -> dict[str, list[Stance]]:
    """What each member holds of each holding, by its ticker and in the members' order, with the
    short line of the message that says so, how that message was ruled on, and the kind of the
    point it was taken on, none where the message names the holding itself."""
    said, held = {m["id"]: m for m in floor.messages}, _held_positions(floor)
    ruled, points = ruled_messages(floor), {p["alias"]: p for p in floor.opened["tension_points"]}

    def asked(message: Mapping[str, Any], position: str, alias: str) -> str:
        on = [t for t, taken in message["positions"].items() if taken == position]
        named = (points[t] for t in on or message["targets"] if t in points)
        return next((str(p["kind"]) for p in named if alias in p["targets"]), "")

    order = (*ROLES[1:], ROLES[0])  # the specialists, then the manager who weighs them
    names = {h["alias"]: h["name"] for h in floor.opened["holdings"]}
    return {
        names[alias]: [
            Stance(
                role,
                position,
                " ".join(_line_on(floor, said[message], alias).split()),
                ruled.get(message, ""),
                asked(said[message], position, alias),
            )
            for role in order
            if role in by
            for position, message in (by[role],)
        ]
        for alias, by in held.items()
        if alias in names
    }


def turns_on_holdings(floor: Floor) -> dict[str, list[Turn]]:
    """What was said of each holding a member took a position on, by its ticker and in the order
    it was said: each stance, each challenge under the message it presses, each reply and ruling
    under the one it answers, and the verdict last."""
    names = {h["alias"]: h["name"] for h in floor.opened["holdings"]}
    return {
        names[alias]: turns
        for alias in _held_positions(floor)
        if alias in names and (turns := _turns_on(floor, alias))
    }


def said_on(floor: Floor) -> list[dict[str, Any]]:
    """Everything said on the floor in the order it was said: its `id`, who said it, what the
    message was or ruled, the message it answers or presses (`of`), when, the whole of it in a
    person's words with a number where it names a fact, and the facts so numbered."""
    said = {m["id"] for m in floor.messages}

    lines = []
    for m in floor.messages:
        words, facts = _with_its_facts(floor, m["text"])
        kind = (m.get("outcome") if m["kind"] == "RULING" else None) or m["kind"]
        pressed = (one for one in (m.get("reply_to"), *m["targets"]) if one in said)
        line = {"id": m["id"], "member": m["role"], "kind": kind, "of": next(pressed, None)}
        lines.append({**line, "at": m["at"], "words": words, "facts": facts})
    return lines


_FACTS_ALONE: Final = re.compile(r"\((S[0-9]{1,4}(?:(?:[ ,;]| and )+S[0-9]{1,4})*)\)", re.ASCII)
"""A parenthesis that holds nothing but facts: what the words before it rest on."""
_FACT_AT: Final = re.compile("\x01([0-9]+)\x01")


def _with_its_facts(floor: Floor, text: str) -> tuple[list[str | int], list[str]]:
    """A message in a person's words with a number in the place of each fact it names, and what
    those facts say."""
    facts: list[dict[str, Any]] = floor.opened.get("facts", [])
    at = {f["alias"]: f"\x01{place}\x01" for place, f in enumerate(facts)}
    marked = ALIAS.sub(lambda one: at.get(one[0], one[0]), _FACTS_ALONE.sub(r"\1", text))
    parts = _FACT_AT.split(_for_a_person(floor, marked))
    named = list(dict.fromkeys(parts[1::2]))
    names = {h["alias"]: h["name"] for h in floor.opened["holdings"]}
    return (
        [named.index(part) + 1 if n % 2 else part for n, part in enumerate(parts) if part],
        [
            by_name(ALIAS.sub(lambda one: names.get(one[0], one[0]), facts[int(place)]["text"]))
            for place in named
        ],
    )


def _turns_on(floor: Floor, alias: str) -> list[Turn]:
    known, found = _known(floor), dict[str, Turn]()
    when = {m["id"]: datetime.fromisoformat(m["at"]) for m in floor.messages}
    for m in floor.messages:
        asked = [m["reply_to"]] if m.get("reply_to") else [t for t in m["targets"] if t in when]
        under = next((one for one in asked if one in found), None)
        sides = [
            side
            for point, side in m["positions"].items()
            if alias in _suggested(floor, m["id"], {point: side}, side)
        ]
        names = alias in _holdings(floor, m["targets"])
        if not (sides or names or m["kind"] == "VERDICT" or (m["kind"] == "RULING" and under)):
            continue
        line = _line_on(floor, m, alias)
        found[m["id"]] = Turn(
            id=m["id"],
            member=m["role"],
            kind=m["kind"],
            at=m["at"],
            under=under,
            seconds=round((when[m["id"]] - when[under]).total_seconds()) if under else None,
            position=max(sides, key=_WEIGHT.index, default=None),
            outcome=m.get("outcome"),
            words=short_line(line, known)["text"] if line else _about(floor, m["text"], alias),
            whole=_for_a_person(floor, m["text"]),
        )
    return list(found.values())


_CITED: Final = re.compile(r"\s*\((?=[^()]*\b[MST][0-9])[^()]*\)", re.ASCII)
"""A parenthesis that names a fact, a point or a message: its place on the floor, not its words."""
_SENTENCE: Final = re.compile(r"(?<=[.;!?])\s+(?=[A-Z])|\n+")


def _about(floor: Floor, text: str, alias: str) -> str:
    """The sentences of a message that name the holding, or a point about it alone."""
    points = {p["alias"] for p in floor.opened["tension_points"] if p["targets"] == [alias]}
    mine = {alias, *points}
    said = (one for one in _SENTENCE.split(text) if mine & set(ALIAS.findall(one)))
    return " ".join(_for_a_person(floor, one) for one in said)


_FACTS: Final = (
    r"\bS[0-9]{1,4}\b(?:(?:\s*[,;\u3001\uff0c]\s*|\s*(?:and|\u548c|\u4e0e)\s*)+\bS[0-9]{1,4}\b)*"
)
"""A fact, or several in a row, inside a sentence, which stands on them as on a noun."""
_HAN: Final = re.compile("[\u4e00-\u9fff]")


def _facts_named(text: str) -> str:
    """A message whose sentences keep a word where they name a fact, so that none loses its
    subject: the record, in the message's own language."""
    if _HAN.search(text):
        return re.sub(rf"[ \t]*{_FACTS}[ \t]*", "\u8d44\u6599", text, flags=re.ASCII)

    def record(found: re.Match[str]) -> str:
        before = text[: found.start()].rstrip()
        opens = not before or before[-1] in ".!?:"
        return ("The" if opens else "the") + " record" + "s" * (len(ALIAS.findall(found[0])) > 1)

    return re.sub(_FACTS, record, text, flags=re.ASCII)


def _for_a_person(floor: Floor, text: str) -> str:
    """A message without the floor's own references: a holding, a strategy and whatever else is
    installed by its name, a message by its author, a point by the holdings it is about, and a
    fact as the record, without its number."""
    names = {h["alias"]: h["name"] for h in floor.opened["holdings"]}
    points = floor.opened["tension_points"]
    called = names | {p["alias"]: ", ".join(names.get(t, "") for t in p["targets"]) for p in points}
    called |= {m["id"]: m["role"] for m in floor.messages}
    named = _facts_named(_CITED.sub("", text))
    plain = ALIAS.sub(lambda found: called.get(found.group(0), ""), named)
    return by_name(re.sub(r"[ \t]+([.,;:])", r"\1", re.sub(r"[ \t]{2,}", " ", plain)).strip())


def standing_dissents(floor: Floor) -> list[dict[str, Any]]:
    """The CRO's standing challenges, and its messages that hold an objection to a point."""
    held = standing_messages(floor)
    return [
        m
        for m in floor.messages
        if m["role"] == "CRO"
        and m["id"] in held
        and (m["kind"] == "CHALLENGE" or "OBJECT" in held[m["id"]].values())
    ]


def commentary(floor: Floor, now: datetime) -> list[dict[str, Any]] | None:
    """The closed floor as the delivery's commentary; None while it is open.

    The members' suggestions on holdings first (`_suggestions`), then the verdict, each standing
    CRO dissent in the CRO's own words, each member's
    final view and every earlier message of it that still holds a position
    (`standing_messages`), what was handed to the person with their relayed answer, and each
    ruling.
    """
    closed = verdict(floor, now)
    if closed is None:
        return None
    answers = {m["reply_to"]: m["text"] for m in floor.messages if m["kind"] == "PERSON_ANSWER"}
    refs = {p["alias"]: [p["alias"], *p["targets"]] for p in floor.opened["tension_points"]}
    refs |= {
        m["id"]: [*m["targets"], *([m["reply_to"]] if m["reply_to"] else [])]
        for m in floor.messages
    }

    def targets(*aliases: str) -> str:
        pending, named = list(aliases), dict[str, None]()
        for alias in pending:
            if alias not in named:
                named[alias] = None
                pending.extend(refs.get(alias, ()))
        return render(
            ", ".join(a for a in named if not a.startswith("M")), floor.opened["holdings"]
        )

    named = {m["id"]: targets(m["id"]) for m in floor.messages}
    items: list[tuple[str, dict[str, str], str, dict[str, Any]]] = [
        *_suggestions(floor),
        (
            "Committee verdict: {outcome}",
            {"outcome": closed["outcome"]},
            closed["text"],
            {"text_word": closed.get("text_word")},
        ),
        *(
            (
                "CRO dissent stands on {targets}" if named[m["id"]] else "CRO dissent stands",
                {"message": m["id"], "targets": named[m["id"]]},
                m["text"],
                {},
            )
            for m in standing_dissents(floor)
        ),
        *_views(floor, targets),
        *(
            (
                "Handed to the person: {targets}" if named[m["id"]] else "Handed to the person",
                {"message": m["id"], "targets": named[m["id"]]},
                f"{m['text']} {RELAY_WORD}: " + answers.get(m["id"], "not yet given."),
                {
                    "relay_word": RELAY_WORD,
                    "question": render(m["text"], floor.opened["holdings"]),
                    "answer": answers.get(m["id"]),
                    "answer_present": m["id"] in answers,
                },
            )
            for m in floor.messages
            if m.get("outcome") == "FOR_THE_PERSON"
        ),
        *_after_window_rows(floor, now, named),
        *(
            (
                "PM ruling on {targets}: {outcome}" if named[m["id"]] else "PM ruling: {outcome}",
                {"message": m["reply_to"], "targets": named[m["id"]], "outcome": m["outcome"]},
                m["text"],
                {},
            )
            for m in floor.messages
            if m["kind"] == "RULING"
        ),
    ]
    if disclosed := agenda_view(floor).get("agenda"):
        items.append(
            (
                "Committee agenda",
                {},
                f"Agenda: {len(disclosed['aliases'])}; below the agenda line: "
                f"{disclosed['below_count']}. {disclosed['ranking']}",
                {"agenda": disclosed},
            )
        )
        items.extend(
            (
                "Raised by PM"
                if p["alias"] in disclosed["raised"]
                else "Agenda point"
                if p["alias"] in disclosed["aliases"]
                else "Below the agenda line, no stance required",
                {},
                f"{p['alias']}: {p['text']}",
                {"point": p["alias"]},
            )
            for p in floor.opened["tension_points"]
        )
        items.extend(_appendix(floor))
    items.append(("The person decides", {}, NO_NUMBER, {"text_word": NO_NUMBER}))
    held = floor.opened["holdings"]
    return [
        {
            "attribution": word.format(**words),
            "text": render(text, held, floor.opened.get("facts", ())),
            "attribution_word": word,
            "attribution_words": words,
            **details,
        }
        for word, words, text, details in items
    ]


def set_apart(text: str, positions: Mapping[str, str]) -> dict[Any, str]:
    """The holdings a member gives a position of their own, by (point, holding) or holding.

    A holding keyed in the message's positions holds its own; in the message's words, a
    sentence naming holdings and exactly one position word gives them that position on the
    point it names, or on the last point named before it.

    Args:
        text: The message as typed, by alias.
        positions: Its positions.

    Returns:
        Each such holding's own position: a suggestion on its point leaves a holding set apart.
    """
    apart: dict[Any, str] = {h: p for h, p in positions.items() if h.startswith("H")}
    point = ""
    for sentence in re.split(r"[.;!?\u3002\uff1b\uff01\uff1f]", text):
        named = ALIAS.findall(sentence)
        point = [point, *(alias for alias in named if alias[0] == "T")][-1]
        said = set(re.findall(r"\b(?:SUPPORT|OBJECT|RESERVE)\b", sentence, re.ASCII))
        for holding in (a for a in named if a[0] == "H") if len(said) == 1 else ():
            apart[(point, holding)] = next(iter(said))
    return apart


def _appendix(floor: Floor) -> list[tuple[Any, ...]]:
    """The report's appendix: each HIGH Evidence negative below the agenda line, in its words."""
    held = floor.opened["holdings"]
    return [
        (
            BELOW_FINDING,
            {"holdings": render(", ".join(f["holdings"]), held)},
            f"{f['handle']}: {f['text']}",
            {"finding_holdings": f["holdings"]},
        )
        for f in floor.opened.get("below_findings") or ()
    ]


def _holdings(floor: Floor, targets: Iterable[str]) -> list[str]:
    """The holdings some targets name: a point's own, or the holding itself, each once."""
    points = {p["alias"]: p["targets"] for p in floor.opened["tension_points"]}
    named = (h for t in targets for h in points.get(t, [t] if t.startswith("H") else []))
    return list(dict.fromkeys(named))


def _suggested(floor: Floor, message: str, on: Mapping[str, str], position: str) -> list[str]:
    """The holdings a message suggests a position for: those a point it holds it on is about, and
    each its words give that position on a point, whatever that point is about or its side there.
    One the message sets apart keeps its own; to keep or add reaches by a point only one held."""
    said = next(m for m in floor.messages if m["id"] == message)
    apart = set_apart(said["text"], said["positions"])
    whole = {p["alias"] for p in floor.opened["tension_points"] if p["kind"] in WHOLE_BOOK}
    left = {h["alias"] for h in floor.opened["holdings"] if h["weight"] <= 0}
    named: dict[str, None] = {}
    for point, side in on.items():
        about = _holdings(floor, [point] if side == position and point not in whole else [])
        for h in about:
            own = apart.get((point, h), apart.get(h))
            if own == position or (own is None and (position != "SUPPORT" or h not in left)):
                named[h] = None
        named |= {key[1]: None for key, p in apart.items() if key[0] == point and p == position}
    return list(named)


def _stance_line(floor: Floor, role: str | None, alias: str) -> str:
    """The line a member's stance has on a holding it objects to there."""
    return next(
        (
            str((m.get("lines") or {}).get(alias, ""))
            for m in floor.messages
            if (m["role"], m["kind"]) == (role, "STANCE")
            and alias in _suggested(floor, m["id"], m["positions"], "OBJECT")
        ),
        "",
    )


def _line_on(floor: Floor, message: Mapping[str, Any], alias: str) -> str:
    """The message's own line on a holding; one that presses its author's objection without a
    line has the stance's."""
    own = str((message.get("lines") or {}).get(alias, ""))
    if own:
        return own
    presses = message["kind"] == "CHALLENGE" or alias in _suggested(
        floor, message["id"], message["positions"], "OBJECT"
    )
    return _stance_line(floor, message["role"], alias) if presses else ""


def _lines_on(floor: Floor, message: Mapping[str, Any], aliases: Sequence[str]) -> dict[str, Any]:
    """The short lines a message's author wrote on these holdings, as the report shows them."""
    known = _known(floor)
    written = {alias: _line_on(floor, message, alias) for alias in aliases}
    lines = {a: short_line(line, known)["text"] for a, line in written.items() if line}
    return {"lines": lines} if lines else {}


def _suggestions(floor: Floor) -> list[tuple[Any, ...]]:
    """Each member's standing OBJECT, then SUPPORT, on holdings, as a suggestion: the holdings
    its point is about, or it names, that the member did not set apart (`_suggested`), who holds
    it and the message that says why."""
    said, held = {m["id"]: m for m in floor.messages}, _suggested_objections(floor)
    items: list[tuple[Any, ...]] = []
    for position in SUGGESTIONS:
        for message, positions in held.items():
            aliases = _suggested(floor, message, positions, position)
            if aliases:
                shown = render(", ".join(aliases), floor.opened["holdings"])
                words = {"holdings": shown, "member": said[message]["role"], "message": message}
                details = {"position": position, "holding_aliases": aliases}
                details |= _lines_on(floor, said[message], aliases)
                items.append((SUGGESTIONS[position], words, said[message]["text"], details))
    return items or [(NO_SUGGESTION, {}, NO_SUGGESTION + ".", {"text_word": NO_SUGGESTION + "."})]


def _passed(floor: Floor, role: str) -> list[tuple[Any, ...]]:
    """A member's yielded turns, each read in its words."""
    return [
        (PASSED, {"member": role, "message": m["id"]}, m["text"], {})
        for m in floor.messages
        if m["role"] == role and m["kind"] == "PASS"
    ]


def _views(floor: Floor, targets: Callable[..., str]) -> list[tuple[Any, ...]]:
    """Each member's final view first, then each earlier message of it that still holds a
    position or a challenge (`standing_messages`), each verbatim with its id, the points it
    holds and its positions; a CRO dissent is shown as one already."""
    last = {m["role"]: m for m in floor.messages if m["kind"] in _VIEWS}
    rulings = [m for m in floor.messages if m["role"] == "PM" and m["kind"] == "RULING"]
    if rulings:
        last["PM"] = rulings[-1]
    held, shown = standing_messages(floor), {m["id"] for m in standing_dissents(floor)}
    items: list[tuple[Any, ...]] = []
    for r in ROLES:
        items += _passed(floor, r)
        final = last.get(r)
        if final is None:
            silent = {"text_word": "Not addressed."}
            items.append(("{member}, final view", {"member": r}, "Not addressed.", silent))
        earlier = [
            m
            for m in floor.messages
            if m["role"] == r and m["id"] in held and m is not final and m["id"] not in shown
        ]
        for m in ([final] if final else []) + earlier:
            on = targets(*(held.get(m["id"]) or [m["id"]]))
            word = "{member} still holds on {targets}" if on else "{member} still holds"
            words = {"member": r, "message": m["id"], "targets": on}
            items.append(
                (
                    "{member}, final view" if m is final else word,
                    words,
                    m["text"],
                    {"positions": held.get(m["id"], {})},
                )
            )
    return items


def role_lines(
    role: str,
    readback: Mapping[str, Any],
    evidence: Mapping[str, Any],
    floor: Floor | None,
    now: datetime,
) -> list[str] | None:
    """One role's view of a date's positions for its bundle (`alphalattice bundle prepare --role`).

    While a committee floor is open on them, it adds the floor's points and how the role
    speaks there. None for a role with no view of a date's positions; the CRO's is its
    committee bundle, so it has one, and a key, only while a floor is open.
    """
    if floor is not None and floor.stage(now) == "CLOSED":
        floor = None
    if role not in {"ALPHA", "RISK", "DATA"} and (role != "CRO" or floor is None):
        return None
    if floor is not None and floor.one_pass:
        return [
            "Five-minute trial: illustrative ranking and one Evidence unit.",
            floor.opened["trial_coverage"],
            *(
                f"{row['alias']} {row['name']}: ranking weight {row['weight']:.2%}."
                for row in floor.opened["holdings"]
            ),
            *_asked(role, floor),
        ]
    held = floor.opened["holdings"] if floor else holdings(readback)
    publication = readback["publication"]
    table = [
        f"{h['alias']} {h['name']}: weight {h['weight']:.2%}, change {h['change']:+.2%}"
        for h in held
    ]
    if role == "ALPHA":
        view = [
            f"{h['alias']} {h['name']}: weight {h['weight']:.2%}; component scores at formation "
            "(higher ranks better): "
            + (", ".join(f"{k} {v:.2f}" for k, v in sorted(h["scores"].items())) or "none")
            for h in held
        ]
    elif role == "RISK":
        risk = floor.opened.get("date_risk") if floor else readback.get("date_risk")
        linked = status_word(publication.get("risk_status"))
        linked = f"Historical linked Risk study for this proposal: {linked}. "
        view = [risk_view(risk, held) + linked + concentration(held), *table]
    elif role == "CRO":
        gap = evidence_gap(evidence)
        view = [
            review_now(readback),
            *(
                [f"No Evidence stands ({gap}): {evidence.get('explanation') or ''}"]
                if gap
                else issue_lines(evidence, held)
            ),
        ]
    else:
        view = [
            f"Observed through {publication.get('observed_through')}; the update's target "
            f"session {(readback.get('update') or {}).get('target_session')}.",
            *table,
        ]
    schedule = (publication.get("pending_proposal") or {}).get("schedule") or {}
    head = (
        f"Strategy {readback.get('strategy_package_id')}: positions entered "
        f"{schedule.get('entry_session')}, decided at the {schedule.get('formation_session')} "
        "close; research positions, never orders or advice."
    )
    if floor is None or role == "DATA":
        return [head, *view]
    return [
        head,
        f"Stances close: {moment_text(floor.opened['stances_close_at'])}. "
        f"Discussion closes: {moment_text(floor.opened['closes_at'])}.",
        *_asked(role, floor),
        *view,
    ]


def _asked(role: str, floor: Floor) -> list[str]:
    """A role's questions, each with the floor's facts that answer it."""
    said = floor.opened.get("facts", ())
    below = (agenda_view(floor).get("agenda") or {}).get("below", ())
    bounded = floor.opened.get("agenda")
    points = [
        *(
            [
                f"Agenda: {', '.join(bounded['aliases'])}. {bounded['ranking']} "
                f"Below the agenda line: {len(below)} points, no stance required."
            ]
            if bounded
            else []
        ),
        *(
            f"{p['alias']}: {p['text']}"
            + (" Below the agenda line, no stance required." if p["alias"] in below else "")
            for p in floor.opened["tension_points"]
        ),
    ]
    return points + [
        f"{q} {words} " + " ".join(f"{f['alias']}: {f['text']}" for f in said if f["question"] == q)
        for q, words in QUESTIONS.get(role, {}).items()
    ]


def bundle_parts(
    role: str,
    dated: tuple[dict[str, Any], dict[str, Any]] | None,
    store: GoalStore,
    now: datetime,
    directory: str | None = None,
    *,
    workspace: Path,
    held: bool = False,
) -> tuple[list[str] | None, tuple[str | BundleRoute, ...] | None]:
    """A role's view and route, with the earlier spelling for a held bundle."""
    previous: dict[str, str] = {}
    quoting = shell() if held else None

    def render(parts: list[str]) -> str:
        current = bundle_command(parts)
        if quoting is not None:
            # Reconstruct the previous index for a held bundle's byte check.
            if parts[-1] in {"<message.yaml>", "<seen>"}:
                old = f"{shells_own(parts[:-1], quoting)} {parts[-1]}"
            else:
                old = shells_own(parts, quoting)
            if old != current:
                previous[f"`{current}"] = f"`{old}"
        return current

    if dated is None:
        view = None
        named = getattr(REQUEST_PROVENANCE.get(), "goal_id", None)
        goal_id = None if named is None else UUID(named)
        said = store.persons_words(goal_id)
        lines = review_route(store, role, directory, workspace=workspace, render=render, said=said)
    else:
        floor = floor_of(store, str(dated[0]["task_id"]))
        view = role_lines(role, *dated, floor, now)
        said = None if floor is None else store.persons_words(floor.goal_id)
        lines = route(role, floor, now, directory, workspace=workspace, render=render, said=said)
    if lines is None:
        return view, None
    head = written_in(said)
    if not held:
        return view, (BundleRoute(lines, head=head),)
    # A bundle held from before an ask is read as it was written: before the rules its role's
    # card gave until 0.3.4, a trial's ask for lines among them; before the ask by field and with
    # a member's earlier ask for lines; then before both and the language at the head.
    trial = dated is not None and floor is not None and floor.one_pass
    before = tuple(
        line
        for line in lines
        if line not in ROUTE_SENT.values() and not (trial and is_line_ask(line))
    )
    now_held = {STANCE_LINES: HELD_STANCE_LINES, RISK_LINE: HELD_RISK_LINE}
    asks = {line_ask(ask, said): line_ask(old, said) for ask, old in now_held.items()}
    unasked = tuple(asks.get(line, line) for line in before if not is_fields_ask(line))
    earlier = [line for line in unasked if not is_line_ask(line)]
    for current, old in previous.items():
        earlier = [line.replace(current, old) for line in earlier]
    held_from = [unasked] if before == lines else [before, unasked]
    spelled = [(BundleRoute(one, head=head),) for one in held_from]
    return view, (BundleRoute(lines, (*spelled, tuple(earlier)), head),)


def route(
    role: str,
    floor: Floor | None,
    now: datetime,
    directory: str | None = None,
    *,
    workspace: Path,
    render: Callable[[list[str]], str] = bundle_command,
    said: str | None = None,
) -> tuple[str, ...] | None:
    """The member's keyed route on an open floor, with the bundle path as supplied."""
    if floor is None or role not in ROLES[1:] or floor.stage(now) == "CLOSED":
        return None
    task, key = floor.opened["update_task_id"], floor.key(role)
    args = ("--update", task, "--role", role, "--key", key)
    options = ("--goal", str(floor.goal_id))
    submit = [*entry(workspace, options, action=tuple(MEMBER_COMMANDS[0].split())), *args, "--file"]
    message = (Path(directory) / "message.yaml").as_posix() if directory else "<message.yaml>"
    send = render([*submit, message])
    if floor.one_pass:
        return (
            ROUTE_STANCE.format(
                role=role, point="agenda" if "agenda" in floor.opened else "tension"
            ),
            f"Send your one STANCE with `{send}`. The trial's floor settles after the stances. "
            "Return to your lead when the Host accepts your stance.",
            line_ask(STANCE_LINES, said),
            ROUTE_SENT[role],
        )
    wait = render(
        [
            *entry(workspace, options, action=tuple(MEMBER_COMMANDS[1].split())),
            *args,
            "--seen",
            "<seen>",
        ],
    )
    point = "agenda" if "agenda" in floor.opened else "tension"
    return (
        ROUTE_STANCE.format(role=role, point=point),
        "Once the stances are revealed, take your one discussion turn: a CHALLENGE or REPLY, or, "
        "before any challenge or reply, a PASS (kind PASS, a line saying you have nothing to add, "
        "no targets or positions) that yields it and ends your turn; the floor settles when every "
        "member has spoken or passed. "
        f"You may send up to {MESSAGE_CAP} CHALLENGE or REPLY in all. {ALIAS_RULE} "
        f"The PM's verdict is the committee's discussion record: {VERDICT_RULE} "
        "Write each message as a YAML file in this bundle directory "
        "(kind, text, positions, targets, reply_to), send it "
        f"with `{send}` and follow what is addressed to you with "
        f"`{wait}`. Run these from your own session; the key is yours alone. "
        "A refused message names its rule; where only "
        "its shape is wrong, send the corrected message the refusal offers.",
        line_ask(STANCE_LINES, said),
        ROUTE_SENT[role],
        ROUTE_END,
    )


ANSWER_TOOL: Final = f"{tool_name('bundle submit')}("
"""The server's tool that takes a review answer, as a bundle's route writes its call."""

BY_TOOL: Final = "TOOL"
"""The route of a member that hands its answer to that tool, as the Host records it."""


def pm_citations(floor: Floor) -> dict[str, list[dict[str, str]]]:
    """What the PM's own messages cite, by alias: each fact's words, and each point's with the
    holdings it targets, written with their names and weights (`render`), so its stance needs
    no member's bundle."""
    held = floor.opened["holdings"]
    return {
        "facts": [
            {"alias": f["alias"], "text": render(f["text"], held)}
            for f in floor.opened.get("facts", ())
        ],
        "points": [
            {
                "alias": p["alias"],
                "text": render(p["text"], held),
                "target_text": render(", ".join(p["targets"]), held),
            }
            for p in floor.opened["tension_points"]
        ],
    }


def pm_route(floor: Floor, said: str | None = None) -> tuple[str, ...]:
    """The PM's own keyed route, returned with its key: nothing is read from source. The language
    it writes the person's lines in leads, then the ask for the short ones, where a PM that reads
    only the route's start still meets them."""
    task, key = floor.opened["update_task_id"], floor.key("PM")
    launch = bundle_route_command()
    quoting = shell()
    host = floor.opened["session"][0]
    seconds, waits = floor_wait(host)
    args = ("--update", task, "--role", "PM", "--key", key)
    send = join([*launch, "committee", "submit", *args, "--file", "<message.yaml>"], quoting)
    wait = join(
        [*launch, "committee", "wait", *args, "--seen", "<seen>", "--max-wait", seconds],
        quoting,
    )
    return (
        *filter(None, (written_in(said),)),
        line_ask(STANCE_LINES, said),
        member_start(host),
        "Right after starting them, before any wait and before you answer the person, send your "
        "own STANCE with its reason: the round is blind and never reveals without it, so the "
        "members wait on yours. Then send a RULING on each CHALLENGE addressed to "
        "you (ADOPT, REJECT or FOR_THE_PERSON); you take no discussion turn of your own, your "
        "rulings and verdict are the PM's word. Your wait returns `settled` once "
        "every member has spoken or passed its turn and no challenge stands unruled, or once the "
        "discussion window has passed: give the VERDICT then, your discussion record: "
        f"{VERDICT_RULE} End your reply to the person with the report's last line: {NO_NUMBER}",
        "Write each message as a YAML file from the template your last answer offers (kind, "
        f"text, positions, targets, reply_to) and send it with `{send}`; its answer names your "
        f"next step. {ALIAS_RULE} Follow what is addressed to you with one bounded wait in the "
        f"foreground, `{wait}`: it prints what is addressed to you with your next step, "
        f"so no schema or whole-floor read is needed.{waits}",
        "The whole of a committee, from its members to its report, stands on one page: "
        "`search_docs` with `convene-the-committee`, or "
        "`alphalattice search docs convene-the-committee`.",
    )


def thread_id(reference: str) -> str:
    """The thread a review bundle opens, named by the bundle's own record."""
    return str(UUID(bytes=identity_blake3(reference.encode()).digest()[:16]))


def review_route(
    store: GoalStore,
    role: str,
    directory: str | None,
    *,
    workspace: Path,
    render: Callable[[list[str]], str] = bundle_command,
    said: str | None = None,
) -> tuple[str, ...] | None:
    """A review bundle's submit, with its member's key when the bundle is issued on a goal."""
    goal = getattr(REQUEST_PROVENANCE.get(), "goal_id", None)
    if role not in REVIEWERS or directory is None:
        return None
    options = ("--goal", goal) if goal is not None else ()
    folder = Path(directory)
    submit = [
        *entry(workspace, options, action=("bundle", "submit")),
        "--dir",
        folder.as_posix(),
        "--file",
        (folder / "answer.json").as_posix(),
    ]
    reminder = ""
    if goal is not None:
        thread = thread_id(bundle_slot(directory))
        # A reader whose session may only read can write no answer file. A bundle already routed
        # keeps the way it gives.
        reads_only = getattr(REQUEST_PROVENANCE.get(), "reads_only", False)
        held = store.place_committee(thread, UUID(goal), route=BY_TOOL if reads_only else None)
        key = member_key(held.get("seed"), thread, role)
        if held.get("route") == BY_TOOL:
            return _tool_route(role, folder, key, said)
        submit += ["--key", key]
        reminder = (
            " The key is yours alone and admits only this bundle's answer; run no other command."
        )
    return (
        "## Your route",
        f"You submit your own answer: `{render(submit)}`.{reminder}",
        *((line_ask(RISK_LINE, said),) if role == "CRO" else ()),
        *filter(None, (fields_ask(role, said),)),
        "Its answer is the Host's verdict. CORRECT names the items to fix: fix or remove only "
        "those in the same answer file and run the same command again. ACCEPTED or DONE ends "
        "your work whatever the command's exit code, which follows the review's Task: return its "
        "receipt to your lead in one line.",
    )


def _tool_route(role: str, folder: Path, key: str, said: str | None) -> tuple[str, ...]:
    """The route of a reader whose session may only read: the Host writes the answer it sends."""
    given = json.dumps({"bundle_directory": folder.as_posix(), "committee_key": key})
    return (
        "## Your route",
        "This session may only read, so this replaces the answer file and the submit command your "
        "card names: write no file and run no command. Hand your whole JSON answer to the "
        "`alphalattice` server's own tool, and the Host writes the file: "
        f'`{ANSWER_TOOL}{given[:-1]}, "agent_answer": <your answer>}})`. The key is '
        "yours alone and admits only this bundle's answer.",
        *((line_ask(RISK_LINE, said),) if role == "CRO" else ()),
        "Its answer is the Host's verdict. CORRECT names the items to fix: fix or remove only "
        "those and call the tool again with the whole answer. ACCEPTED or DONE ends your work: "
        "return its receipt to your lead in one line.",
    )


def issued(store: GoalStore, body: dict[str, Any], now: datetime, file: Any) -> dict[str, Any]:
    """A prepared review bundle's thread opened with its ISSUE, from the lead to its member."""
    role, reference = body.get("agent_role"), body.get("bundle_reference")
    provenance = REQUEST_PROVENANCE.get()
    if role not in REVIEWERS or not isinstance(reference, str) or provenance is None:
        return body
    thread = thread_id(reference)
    with store.deciding():
        held = store.committee(thread)
        if held is None or thread_of(store, thread) is not None:
            return body
        unit = body.get("task_id")
        opened = {
            "update_task_id": thread,
            "bundle_reference": reference,
            "unit": unit,
            "member_sessions": True,
        }
        opened |= {"role": role, "session": [provenance.vendor, provenance.session]}
        store.attribute(UUID(held["goal_id"]), {"committee_open": opened})
        floor = Floor(UUID(held["goal_id"]), held.get("seed"), opened, [], frozenset())
        text = f"{'Analyst' if role == 'ANALYST' else role} bundle issued."  # its Task: the thread
        _append(store, floor, now, role="PM", kind="ISSUE", text=text, references=[reference])
    with suppress(ValueError, OSError):
        file(thread, now)  # filed as it is written, never with the first answer
    return body


def _append(store: GoalStore, floor: Floor, now: datetime, **message: Any) -> str:
    """One message appended to a thread already read, numbered after those it holds."""
    number, thread = f"M{len(floor.messages) + 1}", floor.opened["update_task_id"]
    entry: dict[str, Any] = {"update_task_id": thread, "id": number, "at": now.isoformat()}
    entry |= {"targets": [], "positions": {}, "reply_to": None, **message}
    store.attribute(floor.goal_id, {"committee_message": entry})
    floor.messages.append(entry)
    return number


def _admit_member(
    floor: Floor,
    role: str,
    key: str | None,
    provenance: RequestProvenance | None,
    *,
    same: Mapping[str, Any] | None = None,
    ended: bool = False,
    review_receipt: bool = False,
) -> Floor:
    """One capability and sender rule; receipt reads keep their author.

    Sessions are client-declared and may be shared; the member key remains the capability.
    """
    sender = getattr(provenance, "session", None)
    rule = "KEY" if key is not None and not floor.admits(role, key) else None
    if rule is None and same is not None and (key is not None or review_receipt):
        if same.get("author_session") and sender not in {
            same["author_session"],
            floor.opened["session"][1],
        }:
            raise _FloorRefused("MEMBER", floor)
        return replace(floor, author_session=same.get("author_session"))
    if rule is None and ended:
        rule = "ENDED"
    parent = floor.opened["session"][1]
    if rule is None and (key is None or not sender or (role == "PM" and sender != parent)):
        rule = "MEMBER"
    if rule is not None:
        raise _FloorRefused(rule, floor)
    return replace(floor, author_session=sender)


def admit(
    store: GoalStore, member: tuple[str, str, Any], key: str | None
) -> Floor | dict[str, Any] | None:
    """Admit a review answer by key; only its accepted answer permits a keyless receipt read."""
    role, reference, answer = member
    floor = thread_of(store, thread_id(reference)) if role in REVIEWERS else None
    if floor is None:
        return None
    accepted, digest = _accepted(floor), answer_digest(answer)
    same = next((m for m in floor.messages if accepted == digest == m.get("answer_digest")), None)
    # A keyed correction can be replayed even if a later answer closed the thread.
    if key is not None and answer_replay(floor, member) is not None:
        same = next((m for m in floor.messages if m.get("answer_digest") == digest), same)
    try:
        return _admit_member(
            floor,
            role,
            key,
            REQUEST_PROVENANCE.get(),
            same=same,
            ended=accepted is not None,
            review_receipt=True,
        )
    except ValueError as error:
        rule = str(error).rpartition(":")[2]
    lead = "RETURN_THE_RECEIPT_TO_YOUR_LEAD" if rule == "ENDED" else "START_THE_MEMBER"
    code = f"committee.message_refused:{rule}"
    words = {"detail": RULE_WORDS[rule], "rule": rule, "next_action": lead}
    return {
        "status": "REFUSED",
        "failure_code": code,
        **words,
        "next_requests": {"schema": schema_request("AGENT_ANSWER_SUBMIT")},
    }


def threaded(store: GoalStore, bundle: Any) -> bool:
    """Whether a bundle's answers are a review member's own, filed on its thread, never relayed."""
    reference = getattr(bundle, "record_hash", None)
    if getattr(bundle, "role", None) not in REVIEWERS or not isinstance(reference, str):
        return False
    return store.committee(thread_id(reference)) is not None


def accepted_digest(store: GoalStore, bundle: Any) -> str | None:
    """The digest of the answer a review member's thread accepted, which ended its key; None
    while the thread is open, and for a bundle with no thread."""
    reference = getattr(bundle, "record_hash", None)
    if getattr(bundle, "role", None) not in REVIEWERS or not isinstance(reference, str):
        return None
    floor = thread_of(store, thread_id(reference))
    return None if floor is None else _accepted(floor)


def accepted_task(store: GoalStore, thread: str) -> str | None:
    """The Task a review thread's acceptance admitted its answer into; None while it is open."""
    floor = thread_of(store, thread)
    taken = [m for m in (floor.messages if floor else []) if m["kind"] == "ACCEPTANCE"]
    references = taken[0].get("references") or [] if taken else []
    return str(references[-1]) if len(references) > 1 else None


def _accepted(floor: Floor) -> str | None:
    """The digest of the answer the thread's acceptance took; None while it is open."""
    said = {m["id"]: m for m in floor.messages}
    taken = next((m for m in floor.messages if m["kind"] == "ACCEPTANCE"), None)
    return None if taken is None else said[taken["reply_to"]].get("answer_digest")


def answered(
    store: GoalStore,
    floor: Any,
    member: Any,
    body: Any,
    now: datetime,
    file: Any,
    *,
    correction_reference: str | None = None,
) -> None:
    """File the member's answer and the Host verdict on its own thread."""
    file_answer(
        store,
        floor,
        member,
        body,
        now,
        file,
        correction_reference=correction_reference,
        floor_type=Floor,
        speaker=_speaker,
        accepted=_accepted,
        append=_append,
    )


def answer_intent(
    store: GoalStore, floor: Floor, member: Any, reference: str, now: datetime
) -> None:
    """Name the record a member's correction will be, on its own thread, before it is filed."""
    file_intent(store, floor, member, reference, now, append=_append)


def render(
    text: str, held: Sequence[Mapping[str, Any]], said: Sequence[Mapping[str, Any]] = ()
) -> str:
    """Each holding alias with its name and weight, and each fact alias with its words."""
    named = {h["alias"]: f"{h['alias']} ({h['name']}, {h['weight']:.2%})" for h in held}
    named |= {f["alias"]: f"{f['alias']} ({f['text']})" for f in said}
    return ALIAS.sub(lambda m: named.get(m.group(0), m.group(0)), text)


def _points(floor: Floor, stage: str, bounded: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Each tension point with its last ruling's state.

    A CRO challenge on it that is rejected or never ruled leaves its dissent standing
    (`dissents`, the challenges' ids).
    """
    rulings = {m["reply_to"]: m for m in floor.messages if m["kind"] == "RULING"}
    standing = {m["id"] for m in standing_dissents(floor)}
    states = {"ADOPT": "ADOPTED", "REJECT": "REJECTED", "FOR_THE_PERSON": "FOR_THE_PERSON"}
    out = []
    order = {
        a: n
        for n, a in enumerate(
            (*bounded.get("aliases", ()), *bounded.get("raised", ()), *bounded.get("below", ()))
        )
    }
    points = floor.opened["tension_points"]
    for point in sorted(points, key=lambda p: order.get(p["alias"], 0)):
        aimed = [
            m for m in floor.messages if m["kind"] == "CHALLENGE" and point["alias"] in m["targets"]
        ]
        ruled = [rulings[c["id"]] for c in aimed if c["id"] in rulings]
        dissents = [c["id"] for c in aimed if c["id"] in standing]
        last = ruled[-1] if ruled else {}
        out.append(
            {
                **point,
                "target_text": render(", ".join(point["targets"]), floor.opened["holdings"]),
                "words": {
                    k: render(v, floor.opened["holdings"]) if isinstance(v, str) else v
                    for k, v in point.get("words", {}).items()
                },
                "state": states.get(
                    last.get("outcome", ""), "NOT_ADDRESSED" if stage == "CLOSED" else "OPEN"
                )
                if point["alias"] not in bounded.get("below", ())
                else "BELOW_AGENDA",
                "ruling_id": last.get("id"),
                "dissent_stands": bool(dissents),
                "dissents": dissents,
            }
        )
    return out


def agenda_view(floor: Floor) -> dict[str, Any]:
    """Disclose the seeded agenda and points the PM brought into debate, from the same ledger."""
    bounded = floor.opened.get("agenda")
    if bounded is None:
        return {}
    raised = {
        a
        for m in floor.messages
        if m["role"] == "PM" and m["kind"] == "REPLY"
        for a in m["positions"]
        if a in bounded["below"]
    }
    below = [a for a in bounded["below"] if a not in raised]
    return {
        "agenda": {
            **bounded,
            "raised": [a for a in bounded["below"] if a in raised],
            "below": below,
            "below_count": len(below),
        }
    }


def _member(floor: Floor, role: str, stage: str) -> str:
    """A member's state in the round: IN, NOT_YET (its stance), TURN_OPEN (its turn untaken).

    NOT_ADDRESSED in the discussion for a member with no stance on the floor.

    At the close, a member that spoke at all is IN.
    """
    said = {m["kind"] for m in floor.messages if m["role"] == role}
    if stage == "CLOSED":
        return "IN" if said else "NOT_ADDRESSED"
    if stage == "STANCES":
        return "IN" if "STANCE" in said else "NOT_YET"
    if "STANCE" not in said:
        return "NOT_ADDRESSED"
    # The PM has no discussion turn: it rules and gives the verdict.
    return "IN" if floor.one_pass or said - {"STANCE"} or role == "PM" else "TURN_OPEN"
