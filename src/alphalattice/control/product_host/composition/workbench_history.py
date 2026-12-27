"""What the days a page names came to: what each changed, how its review came out and what its
holdings earned."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Final, cast
from uuid import UUID

from alphalattice.control.product_host.composition import committee
from alphalattice.control.product_host.composition.day_facts import book_cost, file_cost
from alphalattice.control.product_host.composition.research_history import strategy_key
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.person_report import day_counts, moved
from alphalattice.interface.local_application.review_page import review_verdict, review_watch
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    HELD_WEIGHT_EPSILON,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    portfolio_update_positions,
)

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        PortfolioResearchOperations,
    )
    from alphalattice.control.product_host.composition.research_history import ResearchHistory
    from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
        PortfolioUpdatePublication,
    )

_DIGITS: Final = 6
NAMED: Final = 50
"""How many days one read may name: a page of the record."""
_UNREADABLE: Final = "research_history.entry_unreadable"


def read_workbench_history(
    operations: PortfolioResearchOperations, query: Mapping[str, list[str]]
) -> dict[str, object]:
    """What the days of the named updates came to, `NAMED` of them at most."""
    if set(query) != {"day"}:
        raise LocalWebError("workbench.query_field_unknown")
    try:
        updates = list(dict.fromkeys(str(UUID(one)) for one in query["day"]))
    except ValueError as error:
        raise LocalWebError("local_web.query_parameter_invalid:day") from error
    if len(updates) > NAMED:
        raise LocalWebError("local_web.query_parameter_invalid:day")
    return named_days(operations, updates)


def named_days(
    operations: PortfolioResearchOperations, updates: Sequence[str]
) -> dict[str, object]:
    """What the day of each named update came to (`_Days.day`), by the update's own id, with the
    review published last of it."""
    with operations.dispatcher.serving_request():
        page = _Days(operations)
        listed = page.history.listing(kind="CRO_REVIEW", limit=None)["entries"]
        reviews: dict[str, str] = {}
        for entry in cast(list[dict[str, Any]], listed):  # the newest first
            if entry["book"]:
                of = str(entry["book"]["update_task_id"])
                reviews.setdefault(of, str(entry["review_publication_hash"]))
        days = {update: page.day(update, reviews.get(update)) for update in updates}
        page.settle()
        return {"status": "DAYS", "days": days}


class _Days:
    """The days of one read: each day's own publication, opened once, and what a later one settled
    of it. Each is read as it was saved, checked against its own digest."""

    def __init__(self, operations: PortfolioResearchOperations) -> None:
        self.operations = operations
        self.history: ResearchHistory = operations._research_history()
        self.opened: list[tuple[dict[str, object], PortfolioUpdatePublication]] = []

    def day(self, update: str, reviewed: str | None) -> dict[str, object]:
        """An update's day and book, how many holdings it opened, increased, reduced and exited
        (`counts`, as the day's own page counts them), how its review (`reviewed`) came out and,
        once settled, its net return (`net`), or the code of why its record cannot be read."""
        said: dict[str, object] = {
            "day": None,
            "update": update,
            "book": None,
            "counts": None,
            "net": None,
            "verdict": None,
            "watched": 0,
            "waits": None,
            "unreadable": None,
        }
        try:
            owner = self.history.research_updates()
            if owner is None:
                raise ValueError(_UNREADABLE)
            task = self.operations.workspace_session.task_control_registry.task(UUID(update))
            plan, value = self.history.final_publication(owner, task)
            positions = portfolio_update_positions(value)
            said["day"] = positions.schedule.entry_session.isoformat()
            before, compared = positions.preceding, positions.preceding is not None
            rows = zip(
                positions.weights,
                before or positions.weights,
                positions.changes or positions.weights,
                strict=True,
            )
            said["counts"] = day_counts(
                (
                    moved(
                        held=now > HELD_WEIGHT_EPSILON,
                        carried=was > HELD_WEIGHT_EPSILON if compared else None,
                        change=10_000 * change,
                    )
                    for now, was, change in rows
                    if max(now, was) > HELD_WEIGHT_EPSILON
                ),
                compared=compared,
            )
            # a book whose record cannot be read is not linked; what else the day says stands
            checkpoint = self.history.checkpoint(plan.checkpoint_hash)
            said["book"] = strategy_key(checkpoint)
            if getattr(
                checkpoint, "entry", None
            ):  # a strategy file: no saved book stands behind it
                said["file"] = True
            self.opened.append((said, value))
            held = zip(checkpoint.listing_labels, positions.weights, strict=True)
            if reviewed is not None:
                weights = {t: w for t, w in held if w > HELD_WEIGHT_EPSILON}
                said |= self.review(update, reviewed, weights)
        except (ValueError, LookupError, OSError) as error:
            said["unreadable"] = public_failure(error, _UNREADABLE)
        return said

    def review(
        self, update: str, publication: str, weights: Mapping[str, float]
    ) -> dict[str, object]:
        """The word of a published review of the day, with its slots and tone (`verdict`), and how
        many companies it says to watch (`watched`) of those the day holds (`weights`), or that
        its committee has not decided (`waits`).

        Raises:
            ValueError: The review cannot be read, or it is another update's.
        """
        application = self.operations.review
        if application is None:
            return {}
        view = application.review_publications.read(publication)
        subject = view.dossier.update_subject
        if subject is None or str(subject.update_task_id) != update:
            raise ValueError(_UNREADABLE)
        floor = committee.published_floor(
            self.operations.goals.store, update, subject.update_publication_hash
        )
        if floor is None:
            stances, outcome = {}, None
        else:
            decided = committee.verdict(floor, self.operations.dispatcher.clock())
            if decided is None:
                return {"waits": "COMMITTEE_OPEN"}
            stances, outcome = committee.stances_on_holdings(floor), str(decided["outcome"])
        said = {
            "recommendation": view.recommendation.model_dump(mode="json"),
            "dossier": view.dossier.model_dump(mode="json", include={"coverage", "issuers"}),
            "receipt": view.receipt.model_dump(mode="json", include={"submission"}),
        }
        return {
            "verdict": review_verdict(said, stances, outcome),
            "watched": len(review_watch(said, stances, weights)),
        }

    def settle(self) -> None:
        """Say what each day's holdings came to, after the cost its book was run at: the outcome of
        the very proposal the day was made from, settled by the first update to have seen it end."""
        updates = self.history.updates()
        if updates is None:
            return
        opened = {value.parent_hash: value for _, value in self.opened}
        costs: dict[str, str | None] = {}
        for said, value in self.opened:
            proposal, outcome = value.pending_proposal, None
            step: PortfolioUpdatePublication | None = value
            try:
                while proposal is not None and outcome is None and step is not None:
                    if step.observed_through >= proposal.schedule.holding_end_session:
                        break
                    ends = step.checkpoint_hash, step.content_hash
                    step = opened.get(ends[1]) or updates.store.decision_successor(*ends)
                    settled = [] if step is None else step.events
                    outcome = next(
                        (
                            event
                            for event in settled
                            if event.phase == "OUTCOME_SETTLED"
                            and event.proposal_hash == proposal.content_hash
                        ),
                        None,
                    )
            except (ValueError, LookupError, OSError) as error:
                said["unreadable"] = public_failure(error, _UNREADABLE)
            if outcome is None:
                continue
            book = str(said["book"])
            if book not in costs:
                costs[book] = file_cost() if "file" in said else book_cost(self.operations, book)
            net = getattr(outcome, f"net_return_{costs[book]}bps", None)
            said["net"] = None if net is None else round(net, _DIGITS)
