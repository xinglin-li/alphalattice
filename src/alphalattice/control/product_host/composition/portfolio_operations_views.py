"""The workspace's context, the Session projection, controls and their offers."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal, cast
from uuid import UUID

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition.evidence_review_resume import brought
from alphalattice.control.product_host.composition.local_web_query import TodayUnreadable
from alphalattice.control.product_host.composition.plain_refusals import (
    explain,
)
from alphalattice.control.product_host.composition.portfolio_operations_core import (
    _STRATEGY_READS,
    _latest_update,
    _PortfolioOperationsCore,
)
from alphalattice.control.product_host.composition.research_review_outcome import (
    _review_outcome_body as _review_outcome_body,
)
from alphalattice.control.product_host.composition.strategy_tasks import (
    latest_by_strategy,
    planned,
    strategy_task,
    task_absent,
)
from alphalattice.control.product_host.composition.task_kinds import DECISION_ADVANCEMENT_SCHEMA
from alphalattice.control.product_host.composition.task_recovery import asked_work
from alphalattice.control.task_control.contracts import (
    TaskLifecycle,
    TaskRecord,
)
from alphalattice.control.task_control.file_list import OWN_LIST
from alphalattice.control.task_control.registry import (
    TaskNotFoundError,
    TaskVersionStale,
)
from alphalattice.foundation.feature_engine.runtime.strategy_days import supports_sector_research
from alphalattice.foundation.market_data_ops.storage.listing_markets import own_market
from alphalattice.interface.local_application.failure_codes import (
    located_failure,
    public_failure,
)
from alphalattice.interface.local_application.goals import NASDAQ_100, update_offers
from alphalattice.interface.local_application.person_report import Language, first_screen
from alphalattice.interface.local_application.portfolio_research import (
    OperationCaller,
    PortfolioResearchOperationRequest,
)
from alphalattice.interface.local_application.strategy_page import strategy_name
from alphalattice.interface.local_application.today_page import day_without, today_page

if TYPE_CHECKING:
    from alphalattice.control.product_host.composition.committee import Floor
    from alphalattice.control.product_host.composition.work_notes import DayWord
    from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
        RunningBook,
    )


def _named(selector: dict[str, str]) -> tuple[str, str]:
    """A dated book's Task and publication, as its committee's floor is found by them."""
    return selector["update_task_id"], selector["update_publication_hash"]


def _without(
    day: str, updates: Sequence[Mapping[str, Any]], now: datetime, language: Language
) -> dict[str, object]:
    """What is said of a day that none of these updates brought positions for: why, the days that
    have some, and the work that holds the update it names."""
    from .day_facts import why_no_positions, work_of  # lazy: a day with none

    of = own_market(OWN_LIST)
    facts = why_no_positions(day, now.astimezone(of.zone).date(), updates, of)
    days = {str(e["positions_session"]) for e in updates if e["final_delivery"]}
    said, task = day_without(day, facts, language), facts.get("task")
    work = None if task is None else work_of(task)
    return {"days": sorted(days, reverse=True), **said, "work": work}


_Stands = tuple[dict[str, Any], str, dict[str, Any] | None]
"""A computed book as History lists it, how it stands and its review."""


def _at_work_row(
    operations: _PortfolioOperationsCore, package: str, running: RunningBook, language: Language
) -> dict[str, object]:
    """One strategy at work as the first page lists it before its day: what it is called, by what
    its pages know it, since when it runs and the day its schedule could not run."""
    from .research_history import started_at, strategy_key  # lazy: with the History it reads

    automation, since = operations.automation, started_at(running)
    refused = {} if automation is None else automation.refused_days()
    return {
        "strategy_package_id": package,
        "strategy": getattr(running, "name", None) or strategy_name(package, language),
        "book_task_id": strategy_key(running),
        "file": hasattr(running, "entry"),
        "since": None if since is None else since.astimezone().date().isoformat(),
        "date": None,
        "refused_day": refused.get(package),
    }


class PortfolioOperationsViews(_PortfolioOperationsCore):
    """The workspace's context, the Session projection, controls and their offers."""

    __slots__ = ()

    def seal_promise(self, package_id: str) -> None:
        """Keep what the history of a strategy that just went to work promises, for its watch."""
        from . import strategy_watch  # lazy: only a start seals one

        strategy_watch.seal_promise(self, package_id)

    def workspace_context(
        self, *, caller: OperationCaller, opening: bool = False
    ) -> dict[str, object]:
        """Join existing read operations on demand; no cached readiness or new authority.

        A page's `opening` leaves the data's own state out: it proves every Panel the working copy
        serves, no page shows it first, and those that do ask for it by itself.
        """
        sections: dict[str, object] = {}
        requests = (
            (
                "goals",
                PortfolioResearchOperationRequest(operation="GOAL_LIST", history_limit=5),
            ),
            ("inputs", PortfolioResearchOperationRequest(operation="RESEARCH_INPUTS")),
            (
                "recent_research",
                PortfolioResearchOperationRequest(operation="RESEARCH_HISTORY", history_limit=5),
            ),
            ("tasks", PortfolioResearchOperationRequest(operation="TASKS")),
            ("data_update", PortfolioResearchOperationRequest(operation="DATA_UPDATE_READBACK")),
            # Read preparation state and its next step once with the session.
            (
                "preparation",
                PortfolioResearchOperationRequest(operation="WORKSPACE_PREPARE_READBACK"),
            ),
        )
        # Share each store across six readers. A Data writer never blocks entry:
        # saved-input/Task metadata uses its owners; mutable Data discovery stays
        # explicitly unread, never empty or cached as ready. The gate keeps a Task's writers out, so
        # the log stays free: a reader inside proves its files, and nothing waits for them there.
        with self.workspace_session.reads(
            timeout_seconds=0.05, task_log=False, proves_market_bytes=False
        ) as batched:
            for name, request in requests:
                if opening and name == "data_update":
                    continue
                if not batched and name == "data_update":
                    sections[name] = {
                        "status": "BUSY",
                        "failure_code": "workspace_context.writer_busy",
                        "message": "Current data state is being changed; Task progress and saved "
                        "inputs remain readable.",
                        "next_action": "DATA_UPDATE_READBACK",
                    }
                    continue
                try:
                    sections[name] = self.execute(request, caller=caller)
                except (ValueError, KeyError, OSError) as error:
                    sections[name] = {
                        "status": "REFUSED",
                        **located_failure(error, "portfolio_research.section_refused"),
                    }
        return {
            **sections,
            "verification": "DISCOVERY_ONLY_SELECTED_OPERATIONS_REVALIDATE",
            "actions": [
                {
                    "action": "update_data",
                    "label": "Update source data",
                    "entry_operation": "DATA_UPDATE_PLAN",
                    "configured": self.has_data_update
                    and self.workspace_manifest.data_update is not None,
                    "selection": [],
                    "effect": "May fetch data and rebuild affected Features after confirmation; "
                    "does not change sealed research inputs.",
                    "confirmation": "HUMAN",
                    "panel": "workspace",
                },
                {
                    "action": "capture_input",
                    "label": "Seal a research input version",
                    "entry_operation": "RESEARCH_INPUT_PLAN",
                    "selection": ["research_input_id"],
                    "effect": "Capture prepared local data as an immutable input, or reuse an "
                    "unchanged version; does not run an experiment.",
                    "confirmation": "HUMAN",
                    "panel": "workspace",
                },
                {
                    "action": "research",
                    "label": "Research with an existing input",
                    "entry_operation": "EXPERIMENT_CONTROLS",
                    "selection": ["research_input_id", "input_binding_hash", "experiment_kind"],
                    "effect": "Obtain a declaration, then PLAN before RUN. Selected sealed "
                    "inputs remain fixed; browsing does not download data or fit models.",
                    "confirmation": "INSPECT_PLAN_BEFORE_RUN",
                    "panel": "research",
                },
            ],
        }

    def session_projection(
        self,
        *,
        session_token: str,
        include_context: bool = False,
        opening: bool = False,
        caller: OperationCaller = "HUMAN",
    ) -> dict[str, object]:
        # Context's first reader refreshes the manifest inside its shared scope.
        # Refreshing here would reopen Task Control before that scope.
        """Read session mode, capacity and installed strategy context.

        Args:
            session_token: Explicit connection session token to project.
            include_context: Whether to include the workspace context projection.
            opening: Whether a page asks it to open, which leaves out the data's own state and each
                strategy's dates: no page reads them here, and its activation states them.
            caller: Declared operation caller.

        Returns:
            Preparation/research mode, bounded execution capacity and exact available strategy
            views.
        """
        if include_context:
            context = {"research_context": self.workspace_context(caller=caller, opening=opening)}
        else:
            self._refresh_prepared_inputs()
            context = {}
        if not self.has_strategy():
            return {
                **context,
                "workspace_id": self.workspace_manifest.workspace_id,
                "workspace_name": self.workspace_session.workspace.name,
                "workspace_purpose": self.workspace_manifest.purpose,
                "workspace_manifest_hash": self.workspace_manifest.manifest_hash,
                "execution_mode": "RESEARCH_PREPARATION",
                "session_token": session_token,
                "capacity": {"active": 1, "queued": 1},
                "strategy": None,
                "installed_strategies": [],
                "runs_forward": [],
            }
        assert self.service is not None
        package = (
            self._package(self.workspace_manifest.default_strategy_package_id)
            if self.workspace_manifest.default_strategy_package_id is not None
            else None
        )
        return {
            **context,
            "workspace_id": self.service.workspace_id,
            "workspace_name": self.workspace_session.workspace.name,
            "workspace_purpose": self.workspace_manifest.purpose,
            "workspace_manifest_hash": self.workspace_manifest.manifest_hash,
            "execution_mode": "DEVELOPMENT_REPLAY",
            "session_token": session_token,
            "capacity": {"active": 1, "queued": 1},
            "strategy": None
            if package is None
            else {
                "strategy_id": package.strategy_id,
                "package_hash": package.package_hash,
                "score_source_mode": self.workspace_manifest.default_score_source_mode,
                "score_source": package.score_source(
                    self.workspace_manifest.default_score_source_mode
                    or package.default_score_source_mode
                ).description,
                "merge_semantics": package.merge_semantics,
                "component_count": len(package.component_plan),
            },
            "installed_strategies": [
                {
                    "strategy_id": value.strategy_id,
                    "package_hash": value.package_hash,
                    "score_source_modes": list(value.installed_modes),
                    "research_update_configured": self._update_configured(value.strategy_id),
                    "strategy_dates": None
                    if opening or self.activations is None
                    else self.activations.dates(value.strategy_id),
                }
                for value in sorted(self._packages.values(), key=lambda item: item.strategy_id)
            ],
            # What a Daily continues, small enough for any bounded read to keep whole.
            "runs_forward": [
                {"strategy_package_id": v, "status": "ACTIVE"} for v in self._running()
            ],
        }

    def _running(self) -> tuple[str, ...]:
        """The strategies the activation record runs forward; none without activations."""
        return () if self.activations is None else self.activations.running()

    def _update_configured(self, package_id: str) -> bool:
        if self.workspace_manifest.data_update is None or not all(
            any(v.strategy_package_id == package_id for v in bindings or ())
            for bindings in (
                self.workspace_manifest.score_inputs,
                self.workspace_manifest.decision_updates,
            )
        ):
            return False
        updates = self.updates
        assert updates is not None
        if package_id in updates.closing():
            return False  # another one runs in its place
        checkpoint = updates._checkpoint(package_id, current=False)
        if not updates.model_bindings_match(checkpoint):
            return False
        return not any(c.weight_rule == "mu.iv0" for c in checkpoint.recipe.components) or any(
            v.strategy_package_id == package_id
            for v in self.workspace_manifest.calibration_inputs or ()
        )

    def _scheduled(self) -> tuple[str, ...]:
        """The strategies a daily schedule may name: each installed one whose daily inputs are
        bound, and each file that runs, which needs none installed."""
        manifest = self.workspace_manifest
        return (
            *(name for name in self._packages if self._update_configured(name)),
            *(() if manifest.data_update is None else manifest.running_files),
        )

    def controls(self, strategy_package_id: str | None) -> dict[str, object]:
        """Project the installed portfolio controls and explicit frozen/refused choices.

        Args:
            strategy_package_id: Optional explicit package selection; otherwise use the declared
                default.

        Returns:
            Service catalog, selected package presentation, admitted controls and frozen
            controls/refusals.
        """

        # Only this operation needs risk reports.
        from ..research_authoring.risk_reports import (  # lazy: on use
            RiskReportLinks,
        )

        assert self.service is not None
        catalog = self.service.controls
        package = self._package(
            strategy_package_id or self.workspace_manifest.default_strategy_package_id
        )
        rows, frozen = self._package_controls(package)
        activation = (
            {"status": "INACTIVE"}
            if self.activations is None
            else self._activation_offer(package.strategy_id)
        )
        offered: dict[str, object] = {
            "preview": {"operation": "PLAN", "spec": {"strategy_package_id": package.strategy_id}}
        }
        if activation.get("status") == "ACTIVE":  # a date's positions come from its update
            offered["update"] = {
                "operation": "RESEARCH_UPDATE_PLAN",
                "strategy_package_id": package.strategy_id,
            }
        return {
            "catalog_hash": catalog.catalog_hash,
            "presentation_hash": catalog.presentation_hash,
            "package_hash": package.package_hash,
            "strategy_package_id": package.strategy_id,
            "report_reference_selection": RiskReportLinks.selection(
                task_kind="INSTALLED_STRATEGY_BOOK", completed_portfolio=False
            ),
            "strategy_dates": None
            if self.activations is None
            else self.activations.dates(package.strategy_id),
            "default_score_source_mode": package.default_score_source_mode,
            "score_source_modes": list(package.installed_modes),
            "controls": rows,
            "frozen": frozen,
            "template": {
                "strategy_package_id": package.strategy_id,
                "score_source_mode": package.default_score_source_mode,
                **{str(row["control_id"]): row["default_value"] for row in rows},
            },
            "next_requests": offered,
            "refused": [
                {
                    "control_id": refusal.control_id,
                    "refusal_code": refusal.refusal_code,
                    "reason": refusal.reason,
                    "evidence_reference": refusal.evidence_reference,
                }
                for refusal in catalog.refusals
            ],
            # Whether the package runs forward, from which book and through when, and what a
            # person can do with it (LS1).
            "activation": activation,
        }

    def review_page(self, publication: str, language: Language) -> dict[str, object]:
        """What the review of that publication shows, for a reader that holds only its hash."""
        from .workbench_review import workbench_review  # lazy: the review's own records

        shown: dict[str, object] = workbench_review(self, None, publication, language)
        return shown

    def day_word(self, review: str) -> DayWord | None:
        """The word the day of that published review came to; None for a review of no day."""
        from .workbench_review import reviewed_day  # lazy: the review's own records

        return reviewed_day(self, review)

    def today(
        self,
        day: str | None,
        language: Language,
        book: str | None = None,
        update: str | None = None,
        *,
        update_publication_hash: str | None = None,
    ) -> dict[str, object]:
        """What Home shows of a date: the latest delivered one, or the day named.

        A date is delivered once its review is published and its committee, if one opened, has
        closed. Until then its book stands alone, with what it still waits for (`review`, and
        `review_begun` where that is a review) and no verdict. A later date that has a book and no
        delivery yet is named beside it (`newer`).

        A strategy at work is told by its own account's days, never by those of an earlier account
        of it. Where none at work has a day yet, that is what an ask that names nothing is told.

        Args:
            day: The holding day, or None for the latest delivered.
            language: The language of the page's own words; an author's stay as written.
            book: The saved book whose own updates alone are read; every one's when None.
            update: The update Task whose own day is read, whatever else ran on it.
            update_publication_hash: The publication of that Task, before choosing by day.

        Returns:
            The date's first screen (`FirstScreen.answer`), the days its saved book has run
            (`days`) and whether an ask that names nothing answers this same update (`latest`),
            or NO_BOOK when no positions answer, of a day named with why it has none (`_without`).

        Raises:
            ValueError: A record that could have been the date's cannot be read.
        """
        from . import committee  # lazy: this read asks whether a committee closed
        from .research_history import (  # lazy: a dated read opens History
            at_work,
            damaged_days,
            lost_to,
            refuse_unread,
            strategy_key,
        )

        floors: dict[str, Floor | None] = {}

        def floor(task: str, named: str) -> Floor | None:
            """A publication's floor, read from its goal's ledger once for the whole ask."""
            if named not in floors:
                floors[named] = committee.published_floor(self.goals.store, task, named)
            return floors[named]

        with self.dispatcher.serving_request():
            now, history = self.dispatcher.clock(), self._research_history()
            listing = history.listing(limit=None)
            listed = cast(list[dict[str, Any]], listing["entries"])

            def extends(update: Mapping[str, Any]) -> str:
                """The strategy an update is of, as the running book its plan sealed names it."""
                return strategy_key(history.checkpoint(update["checkpoint_hash"]))

            def account(update: Mapping[str, Any]) -> str:
                """The account of that strategy the update is a day of."""
                return str(history.checkpoint(update["checkpoint_hash"]).history_hash)

            computed = [
                e for e in listed if e["kind"] == "CONTINUOUS_UPDATE" and e["final_delivery"]
            ]
            # the latest holding day first, whenever each was computed; a day's newest book first
            dated = sorted(computed, key=lambda e: str(e["positions_session"]), reverse=True)
            # With several at work each stands by itself. Where nothing names one, the page tells
            # the one that has run longest of those with a day that can be read.
            running_books = at_work(self, history)
            own_days = {
                package: [
                    e
                    for e in dated
                    if e["strategy_package_id"] == package and account(e) == running.history_hash
                ]
                for package, running in running_books.items()
            }
            whole = listing

            def lost(package: str, of: str) -> dict[str, Any]:
                return lost_to(whole, {package: of}, history.checkpoint)

            def unreadable(package: str) -> str | None:
                """The code of a record that may hold a later day of this strategy than it shows."""
                own, running = own_days[package], running_books[package]
                after = str(own[0]["recorded_at"]) if own else None
                try:
                    refuse_unread(lost(package, running.history_hash), "update", after=after)
                except ValueError as error:
                    return str(error)
                return None

            with_days = [package for package, own in own_days.items() if own]
            leading = next((one for one in with_days if unreadable(one) is None), None)
            leading = leading or next(iter(with_days), None)
            theirs = dated if not running_books else own_days[leading] if leading else []
            unnamed = book is None and update is None
            if leading is not None and unnamed:
                if day is None or any(e["positions_session"] == day for e in theirs):
                    listing = lost(leading, running_books[leading].history_hash)
                else:
                    leading = None
            at_book = next(
                (p for p, one in running_books.items() if strategy_key(one) == book), None
            )
            choice = dated
            if unnamed and (leading is not None or day is None):
                choice = theirs
                if leading is None and running_books:  # none at work has a day yet
                    now_run = {name: one.history_hash for name, one in running_books.items()}
                    listing = lost_to(whole, now_run, history.checkpoint)
            elif at_book is not None and update is None:  # a day of its earlier account by its date
                own = own_days[at_book]
                if day is None or any(e["positions_session"] == day for e in own):
                    choice, listing = own, lost(at_book, running_books[at_book].history_hash)
            if update_publication_hash is not None:
                # History names the entry; the day projection below opens it by its sealed selector.
                books = [
                    e
                    for e in listed
                    if e["kind"] == "CONTINUOUS_UPDATE"
                    and e.get("book")
                    and e["book"]["update_task_id"] == update
                    and (
                        e["book"]["update_publication_hash"] == update_publication_hash
                        or e.get("entry_id") == f"update:{update_publication_hash}"
                    )
                    and (book is None or extends(e) == book)
                ]
                if not books:
                    raise ValueError("portfolio_update.publication_not_bound_to_task")
            else:
                books = [
                    e
                    for e in choice
                    if day in (None, e["positions_session"])
                    and update in (None, e["book"]["update_task_id"])
                    and (book is None or extends(e) == book)
                ]
            # each at work has a row where there are several, and where the only one has no day yet
            # and another's, or its own earlier account's, could be taken for it
            listed_apart = unnamed and (
                len(running_books) > 1 or bool(running_books and dated and not with_days)
            )
            damage = (
                damaged_days(listing)
                if listing["blocked_entries"] and book is None and update is None
                else []
            )
            dates = {date for item in damage for date in item["dates"]}

            def unread(what: Literal["review", "update"], after: str | None = None) -> None:
                try:
                    refuse_unread(listing, what, after=after)
                except ValueError as error:
                    if not damage:
                        raise
                    offered = dates | {str(item["positions_session"]) for item in books}
                    raise TodayUnreadable(
                        str(error),
                        {"date": day, "days": sorted(offered, reverse=True), "damage": damage},
                    ) from error

            if not books:
                unread("update")
                none: dict[str, object] = {"status": "NO_BOOK", "date": day}
                if listed_apart:
                    none["at_work"] = [
                        _at_work_row(self, package, running, language)
                        | {"unread": unreadable(package)}
                        for package, running in running_books.items()
                    ]
                if damage:
                    none["damage"] = damage
                if day is None:
                    return none
                own = [
                    e
                    for e in listed
                    if e["kind"] == "CONTINUOUS_UPDATE" and (book is None or extends(e) == book)
                ]
                answer = none | _without(day, own, now, language)
                if dates:
                    healthy = cast(list[str], answer["days"])
                    answer["days"] = sorted(set(healthy) | dates, reverse=True)
                return answer
            reviews: dict[str, dict[str, Any]] = {}
            for entry in listed:
                if entry["kind"] == "CRO_REVIEW":
                    named = (entry["book"] or {}).get("update_publication_hash")
                    reviews.setdefault(str(named), entry)

            def standing(book: dict[str, Any], review: dict[str, Any] | None) -> str:
                """Whether a date's positions are delivered, or what they still wait for."""
                if review is None:
                    unread("review")
                    return "REVIEW_UNFINISHED"
                stood = floor(*_named(book["book"]))
                waits = stood is not None and committee.verdict(stood, now) is None
                return "COMMITTEE_OPEN" if waits else "DELIVERED"

            def awaited(book: dict[str, Any], stood: str) -> dict[str, object]:
                """What a date's positions wait for, and of a review whether one was ever begun: an
                update is reviewed by its road alone."""
                said: dict[str, object] = {"review": stood}
                if stood == "REVIEW_UNFINISHED":
                    road = self.roads.ledger.update_road(book["book"]["update_task_id"])
                    said["review_begun"] = road is not None
                return said

            def stands(book: dict[str, Any]) -> _Stands:
                review = reviews.get(book["book"]["update_publication_hash"])
                return book, standing(book, review), review

            def newest_and_latest(books: list[dict[str, Any]]) -> tuple[_Stands, _Stands]:
                """The newest of these books, and the newest delivered of them, else that one."""
                # a later update that cannot be read may hold the latest day
                unread("update", after=str(books[0]["recorded_at"]))
                reads = map(stands, books)
                newest = next(reads)
                if newest[1] == "DELIVERED":
                    return newest, newest
                return newest, next((read for read in reads if read[1] == "DELIVERED"), newest)

            def newest_day(package: str) -> dict[str, object]:
                """What the list of those at work says of one's newest day, as that day's own first
                screen has it; one that cannot be read says so in its own row alone."""
                said: dict[str, object] = {"unread": unreadable(package)}
                if not (own := own_days[package]) or said["unread"] is not None:
                    return said
                try:
                    stood = stands(own[0])
                    shown = self._first_screen(*stood, language, now, floor)
                    parts = ("date", "compared", "counts", "verdict", "late")
                    return said | {name: shown[name] for name in parts} | awaited(*stood[:2])
                except (DataError, ValueError, OSError, KeyError) as error:
                    return {"unread": public_failure(error, "research_history.entry_unreadable")}

            if day is None and update is None and update_publication_hash is None:
                newest, chosen = newest_and_latest(books)
            else:
                newest = chosen = stands(books[0])
            answer = self._first_screen(*chosen, language, now, floor) | awaited(*chosen[:2])
            # the book's page shows its last computed day, when none is later; else name the update
            shown, package = chosen[0], chosen[0]["strategy_package_id"]
            own = [
                e
                for e in computed
                if e["strategy_package_id"] == package and account(e) == account(shown)
            ]
            days = sorted({str(e["positions_session"]) for e in [*own, shown]}, reverse=True)
            answer["days"] = sorted(set(days) | dates, reverse=True) if damage else days
            if damage:
                answer["damage"] = damage
            at = running_books.get(package)
            answer["running"] = at is not None and at.history_hash == account(shown)
            if not own or shown is not own[0] or shown["positions_session"] < days[0]:
                answer["earlier_update"] = shown["book"]["update_task_id"]
                if answer.get("waits"):  # an update came since, and its own page says what waits
                    answer |= {"waits": "", "owed": False}
            try:  # a record the unnamed ask cannot read leaves the day standing under its own name
                answer["latest"] = bool(theirs) and shown is newest_and_latest(theirs)[1][0]
            except ValueError:
                answer["latest"] = False
            planned = answer.pop("planned_under", None)

            def its_last() -> bool:
                """Whether the day shown is the last delivered one of its own strategy, whatever
                another delivered since."""
                nonlocal listing
                listing = lost(package, account(shown))
                last_first = sorted(own, key=lambda e: str(e["positions_session"]), reverse=True)
                try:
                    return shown is newest_and_latest(last_first)[1][0]
                except ValueError:
                    return False

            if answer["running"] and own and its_last():  # outside the kept page: settings move
                from ..limits.owner_limits import moved_since  # lazy: on a day's read

                answer["limits_moved"] = moved_since(planned, language)
            if chosen is not newest:
                newer = {"date": newest[0]["positions_session"], **awaited(*newest[:2])}
                package = str(newest[0]["strategy_package_id"])
                if listed_apart and package in running_books:  # whichever of them it is
                    row = _at_work_row(self, package, running_books[package], language)
                    newer["strategy"] = row["strategy"]
                answer["newer"] = newer
            if listed_apart:
                answer["at_work"] = [
                    _at_work_row(self, package, running, language) | newest_day(package)
                    for package, running in running_books.items()
                ]
            return answer

    def _first_screen(
        self,
        entry: dict[str, Any],
        standing: str,
        reviewed: dict[str, Any] | None,
        language: Language,
        now: datetime,
        floor: Callable[[str, str], Floor | None],
    ) -> dict[str, object]:
        """A date's first screen in one language, held by its delivery's own digests while its
        words stand: the update's publication, the review's, and what its committee has said."""
        from ....oversight.chief_risk_officer.decision import (  # lazy: saved book selector
            book_evidence,
        )
        from .company_name_display import page_companies, position_names  # lazy: on a day's read
        from .portfolio_result_context import position_rows  # lazy: positions read
        from .research_delivery import update_delivery  # lazy: numpy, for a delivery only
        from .research_history import strategy_key  # lazy: with the History it reads
        from .workbench_review import workbench_review  # lazy: the review's own records

        selector, delivered = entry["book"], standing == "DELIVERED"
        review = reviewed["review_publication_hash"] if reviewed and delivered else None
        stood = floor(*_named(selector))
        said = () if stood is None else tuple(str(m["id"]) for m in stood.messages)
        asked = (selector["update_publication_hash"], review, said, language)
        held = self.todays.get(asked)
        if held is None or (held["until"] is not None and held["until"] <= now):
            selected = {**selector, "update_task_id": UUID(selector["update_task_id"])}
            request = PortfolioResearchOperationRequest(
                operation="EXPERIMENT_DELIVERY_EXPORT",
                **selected,
                review_publication_hash=review,
            )

            def compose() -> dict[str, object]:
                day = self._published_day(book_evidence.BookSelector(**selected), floor)
                parts = self._delivery_parts(
                    request, now, positions=position_rows, floor=floor, day=day
                )
                if not delivered:  # what an open committee's members say is not the day's answer
                    parts |= {"committee": None, "floor": None}
                snapshot, reading = update_delivery(**parts)
                sealed = parts["readback"]["publication"]["checkpoint_hash"]
                running = self._research_history().checkpoint(sealed)  # once, for all below
                facts = self._day_facts(parts["readback"], parts["put_off"], running)
                # Its words change when its entry opens and, with no result yet, when one is due.
                sections = cast(dict[str, Any], snapshot["sections"])
                opens = sections["positions"]["value"]["schedule"]["entry_open_at"]
                moments = [datetime.fromisoformat(opens)]
                moments += [] if facts["result"] else [facts["due"]]
                ahead = [at for at in moments if at > now]
                rows = [*position_names(parts["readback"]), *facts["put_off"]]
                names = page_companies(rows, parts["review"], reading.companies, language)
                said = replace(reading, language=language, companies=names)
                shown = first_screen(snapshot, said).answer()
                shown.pop("left_out", None)  # the read of the day's companies says it
                read = None  # the review's own value, whose companies to watch Today lists
                if delivered:
                    read = workbench_review(
                        self, book_evidence.BookSelector(**selected), review, language
                    )
                else:
                    shown["verdict"] = None
                shown |= today_page(shown, facts, read, language, now=now, names=names)
                shown["strategy"] = strategy_name(entry["strategy_package_id"], language)
                planned = parts["readback"]["publication"].get("pending_proposal")
                shown["planned_under"] = planned and {"limits": planned.get("limits")}
                # the saved book this day extends, as its own reading names it
                shown["book_task_id"] = parts["readback"]["realized_performance"][
                    "source_book_task_id"
                ]
                if named := getattr(running, "name", None):  # a file says its own, and has no book
                    key = strategy_key(running)
                    shown |= {"strategy": named, "book_task_id": key, "file": True}
                return {"until": min(ahead, default=None), "shown": shown}

            held = self.readbacks.read(("today", asked), compose)
            self.todays[asked] = held
            if self.day_shown is not None:
                self.day_shown()
        return {
            "status": "TODAY",
            "review": standing,
            "selector": selector,
            "earlier_update": None,
            "reviewed": None
            if reviewed is None
            else {
                "at": reviewed["recorded_at"],
                "publication": reviewed["review_publication_hash"],
            },
            "committee": None
            if stood is None
            else {
                "update_task_id": stood.opened["update_task_id"],
                "native_session_id": stood.opened["session"][1],
            },
            **cast(dict[str, object], held["shown"]),
            **({} if delivered else {"verdict": None}),
        }

    def _day_facts(
        self, readback: dict[str, Any], put_off: list[dict[str, Any]], running: RunningBook
    ) -> dict[str, Any]:
        """What an update says alike in every language, read once a Host."""
        from .day_facts import day_facts  # lazy: the index's prices and the book's own sources

        key = ("facts", readback["realized_performance"]["publication_hash"])
        if (held := self.todays.get(key)) is None:
            held = self.todays[key] = day_facts(self, readback, put_off, running)
        return held

    def _day_chosen(self, readback: dict[str, Any], running: RunningBook) -> dict[str, Any]:
        """Why an update's day chose as it did, from the facts its first screen kept, else made
        again: a readback without its position rows makes no other fact."""
        from .day_facts import day_chosen  # lazy: as above

        held = self.todays.get(("facts", readback["realized_performance"]["publication_hash"]))
        chosen: dict[str, Any] = day_chosen(readback, running) if held is None else held["chosen"]
        return chosen

    def _strategy_task(
        self, request: PortfolioResearchOperationRequest
    ) -> UUID | dict[str, object]:
        """The Task a readback of work planned per strategy reads, or its answer without one.

        Its Task, or its strategy's latest, never another strategy's; unselected, refused where two
        strategies hold Tasks, or where the workspace holds no Task of its id. The owner then
        reads the Task it is handed.
        """
        registry = self.workspace_session.task_control_registry
        try:
            return strategy_task(
                _STRATEGY_READS[request.operation],
                request.operation,
                registry.tasks(),
                registry.task,
                request.task_id,
                request.strategy_package_id,
                self._of_its_account,
            )
        except TaskNotFoundError as error:
            return task_absent(error.task_id)

    def _of_its_account(self, package: str, task: TaskRecord) -> bool:
        """Whether an update Task is of the account its strategy runs on now; so is any of a
        strategy that does not run, and one whose book cannot be read, which its own read says."""
        sealed = planned(task, "checkpoint_hash")
        rows = self.workspace_manifest.decision_updates or ()
        bound = next((r.checkpoint_hash for r in rows if r.strategy_package_id == package), None)
        if self.activations is None or not isinstance(sealed, str) or bound in (None, sealed):
            return True
        try:
            books = map(self.activations.ledger.load_running_book, (sealed, str(bound)))
            return len({one.history_hash for one in books}) == 1
        except (ValueError, OSError, KeyError):
            return True

    def _automation_answer(self, body: dict[str, object]) -> dict[str, object]:
        """The daily update with the strategies it runs forward, and a person's two requests
        on it: on for exactly those strategies, or off. It offers no other package, and
        refuses one by name (`research_update.automation_package_not_installed`)."""
        from .research_history import (  # lazy: research history requested
            ResearchHistory,
        )

        assert self.automation is not None
        ids = sorted(self.automation.installed)
        # Each strategy owns its latest update and its read.
        read = _STRATEGY_READS["RESEARCH_UPDATE_READBACK"]
        latest = latest_by_strategy(
            (
                task
                for task in self.workspace_session.task_control_registry.tasks()
                if read.kind(task)
            ),
            read.path,
        )
        rows = [
            {
                "strategy_package_id": package_id,
                **(
                    {"status": "ACTIVE"}
                    if self.activations is None
                    else self.activations.summary(package_id)
                ),
                "latest_update": (
                    None
                    if (task := latest.get(package_id)) is None
                    or not self._of_its_account(package_id, task)
                    else {
                        **(_latest_update(task) or {}),
                        **(
                            ResearchHistory.latest_update(self.research_updates, task)
                            if task.lifecycle is TaskLifecycle.SUCCEEDED
                            and self.research_updates is not None
                            else {}
                        ),
                    }
                ),
            }
            for package_id in ids
        ]
        settings = body.get("settings")
        on = (
            body.get("status") == "ENABLED_SERVICE_LIFETIME"
            and isinstance(settings, dict)
            and list(settings.get("package_ids") or ()) == ids
        )
        requests: dict[str, object] = {}
        if ids and not on:
            requests["enable"] = {
                "operation": "RESEARCH_UPDATE_AUTOMATION_CONFIGURE",
                "automation_enabled": True,
                "automation_package_ids": ids,
            }
        if body.get("status") != "DISABLED":
            requests["disable"] = {
                "operation": "RESEARCH_UPDATE_AUTOMATION_CONFIGURE",
                "automation_enabled": False,
                "automation_package_ids": [],
            }
        return {**body, "runs_forward": rows, "next_requests": requests}

    def _intents(self) -> Iterator[dict[str, object]]:
        """The workspace's intents: its open first use, each strategy's way forward and the
        inputs' flows, each read only when a reader goes past those before."""
        if first := self.goals.first_use_intent():
            yield first
        yield from self._forward_intents()
        yield from self.experiments.intents()

    def _onward(self, task: TaskRecord) -> dict[str, object]:
        """A finished Task's way on, from the first of the workspace's intents that continues it:
        the open first use for a Task it holds, what a Task of the review brought, a strategy's
        next update for an update that served it. Nothing for any other Task."""
        from ..maintenance.data_update import DATA_UPDATE_TASK_KIND  # lazy: a finished Task's read

        if task.lifecycle is not TaskLifecycle.SUCCEEDED:
            return {}
        if first := self.goals.first_use_intent(task.task_id):
            return {"next_command": first["next_command"]}
        dated = task.input.input_schema_id == DECISION_ADVANCEMENT_SCHEMA
        if not dated and task.task_kind != DATA_UPDATE_TASK_KIND:
            ways = {} if self.review is None else brought(self.review, task)
            return {"next_requests": ways} if ways else {}
        for intent in self._forward_intents():
            requests = cast(dict[str, object], intent["next_requests"])
            if "update" in requests and (
                not dated or intent["strategy_package_id"] == asked_work(task)[1]
            ):
                return {"next_requests": requests}
        return {}

    def _forward_intents(self) -> list[dict[str, object]]:
        """Each strategy's way forward, beside the inputs' flows.

        A strategy that runs forward offers its daily update's plan; one that does not names its
        activation, a person's, with the book it would activate or the book it holds. A default
        installation's packages have no activation and are not listed. A file that runs offers its
        update's plan too; on the list a first use starts on, with none, its example is offered.
        """
        from .strategy_activation import (  # lazy: workspace's forward intent
            EXAMPLE_WORDS,
            INSTALLED_BOOK_WORDS,
            RUN_FORWARD_WORDS,
        )

        road = (first := self.goals.first_use()) is not None and bool(
            self.goals.first_use_delegation(first)["active"]
        )
        named = first.declaration.target_date if first is not None and road else None
        own: frozenset[str] = frozenset()
        if first is not None and named is not None:
            from .first_use_road import first_use_strategies  # lazy: an open first use with a date

            own = first_use_strategies(self, first)

        def update(package: str) -> dict[str, object]:
            """The plan of its update, on the open first use's own date where it serves this one."""
            plan = {"operation": "RESEARCH_UPDATE_PLAN", "strategy_package_id": package}
            return update_offers(plan, named if package in own else None, None)

        files: list[dict[str, object]] = [
            {
                "flow": "RUN_FORWARD",
                "strategy_package_id": name,
                "status": "FILE_RUNS",
                "next_requests": update(name),
            }
            for name in self.workspace_manifest.running_files
        ]
        if files and not self.installed():
            return files
        if not self.installed() and self.goals.first_use_list() == NASDAQ_100:
            from ...task_control.strategy_authoring import EXAMPLE  # lazy: a start not made yet

            return [
                {
                    "flow": "RUN_FORWARD",
                    "status": "NO_STRATEGY_RUNS",
                    "detail": EXAMPLE_WORDS[road],
                    "next_requests": {
                        "start": {"operation": "STRATEGY_DEPLOY", "strategy_name": EXAMPLE}
                    },
                }
            ]
        if not self.installed():
            # No strategy installed: the research strategy's controls name what each missing
            # component needs.
            return [
                {
                    "flow": "RUN_FORWARD",
                    "status": "NO_RESEARCH_STRATEGY_INSTALLED",
                    "detail": RUN_FORWARD_WORDS[road],
                    "next_requests": {
                        "strategy_controls": {"operation": "RESEARCH_STRATEGY_CONTROLS"}
                    }
                    if supports_sector_research(self.workspace_session.workspace)
                    else {},
                }
            ]
        if self.activations is None:
            return []
        intents: list[dict[str, object]] = []
        for package_id in sorted(self._packages):
            offer = self._activation_offer(package_id)
            if (
                offer["status"] == "INACTIVE"
                and "next_requests" not in offer
                and "held" not in offer
            ):
                # Installed with no book yet.
                intents.append(
                    {
                        "flow": "RUN_FORWARD",
                        "strategy_package_id": package_id,
                        "status": "NO_BOOK_YET",
                        "detail": INSTALLED_BOOK_WORDS[road],
                        "next_requests": {
                            "books": {"operation": "CONTROLS", "strategy_package_id": package_id}
                        },
                    }
                )
                continue
            offered = offer.get("next_requests")
            waits = (
                offer["status"] == "INACTIVE"
                and isinstance(offered, dict)
                and "activate" in offered
                and not self.activations.activated_before(package_id)
            )
            intents.append(
                {
                    "flow": "RUN_FORWARD",
                    "strategy_package_id": package_id,
                    # Its finished book was never activated: a first use goes on from it.
                    **({"status": "BOOK_NOT_ACTIVATED"} if waits else {}),
                    "activation": offer,
                    "next_requests": update(package_id)
                    if offer["status"] == "ACTIVE"
                    else {"books": {"operation": "CONTROLS", "strategy_package_id": package_id}},
                }
            )
        return intents + files

    def _reopen_runner_block(self, record: TaskRecord, confirmed: str) -> dict[str, object]:
        """Reopen a Task the runner itself blocked, as its RECOVER confirms.

        The block is Task Control's own (`TASK_STAGE_RAISED`, or the memory check before a
        stage), so any Task kind reopens: the cause is fixed or memory is free, the confirmed
        version reopens it as interrupted, and the resume reruns the stage (its raise budget
        whole, the memory check first).
        """
        registry = self.workspace_session.task_control_registry
        try:
            reopened = registry.mark_recovery_required(
                task_id=record.task_id,
                failure_code=str(record.failure_code),
                observed_at=self.dispatcher.clock(),
                allow_blocked=True,
                expected_task_hash=confirmed,
            )
        except TaskVersionStale:
            current = registry.task(record.task_id)
            return {
                "failure_code": "task_control.recovery_version_stale",
                "task_id": str(record.task_id),
                "lifecycle": current.lifecycle.value,
                "task_record_hash": current.record_hash,
            }
        return {
            "disposition": "RETRY_ADMITTED",
            "task_id": str(record.task_id),
            "task_record_hash": reopened.record_hash,
        }

    def _activation_offer(self, package_id: str) -> dict[str, object]:
        """The activation's offer, a held book with its refusal's words."""
        assert self.activations is not None
        offer: dict[str, object] = self.activations.offer(package_id)
        held = offer.get("held")
        if isinstance(held, dict):
            detail = explain(str(held["failure_code"])).get("detail")
            if detail is not None:
                held["detail"] = detail
        return offer
