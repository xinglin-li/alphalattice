"""A strategy's file asked for its days by the daily update.

The bytes that run are the ones the workspace kept when they were checked and judged. A session is
read as the workspace knew it when the update sealed its inputs, however often it is asked; the
update seals the answer before anything is decided from it, and a session already sealed is never
asked again.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Final

from pydantic import TypeAdapter

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.project_layout import resolve_playpen_root
from alphalattice.capabilities.domain_contracts.source_identity import (
    source_role_acquisition,
    source_rule_closure_hash,
)
from alphalattice.control.data_platform.readiness import latest_settled_us_session
from alphalattice.control.product_host.composition import strategy_documents
from alphalattice.control.product_host.research_authoring.feature_activations import (
    feature_catalog_for,
)
from alphalattice.control.task_control.authored_file import kept
from alphalattice.control.task_control.strategy_child import StrategyChild
from alphalattice.control.task_control.strategy_file import STRATEGY, StrategyFile
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.workspace_runtime.paths import make_confined_parents, resolve_confined
from alphalattice.foundation.causal_outcomes.execution.readers import planned_local_qa_schedule
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.feature_engine.runtime.strategy_days import lived_days, strategy_days
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    DayInput,
    ForwardBookProvider,
    LineAtClose,
    RunningBook,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_asked import ask_for_day
from alphalattice.investment.portfolio_strategy_lab.application.file_book import (
    PortfolioFileCheckpoint,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_day import (
    FileDayAnswer,
    Learnt,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_parts import (
    open_file_parts,
    opening_book,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import LastBook
from alphalattice.investment.portfolio_strategy_lab.application.strategy_fits import Learned
from alphalattice.investment.portfolio_strategy_lab.application.strategy_trial import learn_by

if TYPE_CHECKING:
    from datetime import date, datetime

    from alphalattice.foundation.causal_outcomes.execution.contracts import LocalQAMarketSnapshot
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
    from alphalattice.foundation.feature_engine.runtime.strategy_tables import TableDays

_ASKING: Final = f"{STRATEGY.folder}/.asking"
"""Where a running file's child keeps its own while it is asked for a day."""


LEARNT: Final = TypeAdapter(Learnt)
"""Reads and writes what a file had learned in the document of its opening."""


def file_daily_identity() -> str:
    """What decides a file's day: how it is read, asked, traded and settled, by the rules' own
    source."""
    with source_role_acquisition():
        return source_rule_closure_hash(
            root=resolve_playpen_root(Path(__file__)),
            semantic_owner="product_host",
            numerical_role="STRATEGY_FILE_DAILY",
            tracked_paths=(
                "src/alphalattice/control/product_host/composition/strategy_file_daily.py",
            ),
        )


def keep_learned(workspace: Path, learned: Learned, *, failed: str | None = None) -> Learnt:
    """Keep what a file has learned where its judge keeps it, and name it for the days asked with
    it. `failed` says what went wrong in the last fit that was due, when it did."""
    document = strategy_documents.publish(workspace, learned.document())
    return Learnt(document, learned.fit.due, learned.due, failed)


def running_file(
    strategy: StrategyFile,
    *,
    strategy_id: str,
    entry: str,
    opening_hash: str,
    last: LastBook,
    listings: Mapping[str, str],
    source_hash: str,
    now: datetime,
    learned: Learnt | None = None,
) -> PortfolioFileCheckpoint:
    """A judged file put to run from the book its judged run ended with.

    Args:
        strategy: The judged bytes.
        strategy_id: The strategy its days are kept and asked for under.
        entry: The try the bytes were judged under.
        opening_hash: The judge's document that holds the last book.
        last: That book.
        listings: The list's names today, each with its symbol.
        source_hash: The version of the list they come from.
        now: The moment it is put to run.
        learned: What a file that learns ended its run with (`keep_learned`).

    Raises:
        ValueError: The last book's holding did not end at the last completed session: the run can
            go on, by the same rules, to that session first (a book of cash waits for none); or a
                file that learns came without what it learned.
    """
    if (strategy.learns is None) != (learned is None):
        raise ValueError("portfolio_update.file_learned_unnamed")
    (filled,) = (
        point
        for point in planned_local_qa_schedule(last.session, last.session)
        if point.formation_session == last.session
    )
    if any(last.names) and filled.holding_end_session != latest_settled_us_session(now):
        raise ValueError("portfolio_update.file_run_ended_earlier")
    symbols = {**last.symbols, **listings}
    axis = tuple(sorted({*listings, *(name for names in last.names for name in names)}))
    return PortfolioFileCheckpoint.create(
        activated_at=now,
        strategy_id=strategy_id,
        name=strategy.name,
        file_hash=strategy.hash,
        entry=entry,
        opening_hash=opening_hash,
        universe=strategy.universe,
        parts=strategy.parts,
        largest_name=strategy.largest_name,
        ordered_listing_ids=axis,
        listing_labels=tuple(symbols[name] for name in axis),
        initial_book=opening_book(last, axis, filled),
        learned=learned,
        source_hashes=(source_hash,),
    )


type TablesOfDay = Callable[[StrategyFile, str, date, int], TableDays | None]
"""What a file reads of its kept tables on a day, by the try it was judged under and the moment
the update sealed its inputs at."""


def _no_tables(strategy: StrategyFile, *_: object) -> None:
    if strategy.tables:
        raise ValueError("strategy.table_not_built")


class StrategyFileDays:
    """Asks the running file of one workspace for its days."""

    def __init__(
        self, workspace: Path, clock: Callable[[], datetime], tables: TablesOfDay = _no_tables
    ) -> None:
        """Bind the workspace, which kept the judged bytes, the Host's clock, and what makes the
        kept `tables` a file names for its day."""
        self._workspace, self._clock, self._tables = workspace, clock, tables

    def implementation(self) -> str:
        """The identity of the rules that decide a file's day."""
        return file_daily_identity()

    @property
    def open_book(self) -> ForwardBookProvider:
        """The replay's own book, opened on what every part held."""
        return open_file_parts

    def known_us(self) -> int:
        """This moment, in microseconds: what an update that seals its inputs now knows."""
        return world_reads.cutoff(self._clock())

    def ask(
        self,
        running: RunningBook,
        line: LineAtClose,
        observed: LocalQAMarketSnapshot,
        *,
        known_us: int,
        factors: str,
        last: DayInput | None,
    ) -> FileDayAnswer:
        """Ask for the session `observed` ends with, on what the book holds at its close.

        Args:
            running: The running file's book.
            line: The book at that close, with what the last day left settled.
            observed: The market through the session.
            known_us: The moment the update sealed its inputs at (`known_us`).
            factors: The factors the update began with, by their catalog's hash: one a person
                turns on or off since is the next update's.
            last: The answer sealed for the day before, which names what the file had learned.

        Returns:
            The answer to seal: the part's shares, or what the file did wrong.

        Raises:
            ValueError: The judged bytes or those factors are not kept here, the session cannot be
                read, the last decision's entry has not been observed, or this computer has no
                room; the code is the cause's own, and nothing is sealed.
        """
        if line.pending is not None:
            raise ValueError("portfolio_update.previous_entry_pending")
        try:
            return self._ask(running, line, observed, known_us, factors, last)
        except StrategyRefused as error:
            raise ValueError(error.code) from error
        except DataError as error:
            raise ValueError(error.failure.code) from error

    def _ask(
        self,
        running: RunningBook,
        line: LineAtClose,
        observed: LocalQAMarketSnapshot,
        known_us: int,
        factors: str,
        last: DayInput | None,
    ) -> FileDayAnswer:
        assert isinstance(running, PortfolioFileCheckpoint)
        workspace = self._workspace
        strategy = kept(resolve_confined(workspace, STRATEGY.checked), running.file_hash, STRATEGY)
        if (catalog := feature_catalog_for(workspace, factors)) is None:
            raise ValueError("workspace_data_update.panel_binding_mismatch")
        (day,) = strategy_days(workspace, catalog, (observed.through,), now_us=known_us, lived={})
        tables = self._tables(strategy, running.entry, observed.through, known_us)
        if tables is not None:
            day = tables.on(day)
        scratch = make_confined_parents(workspace, f"{_ASKING}/any").parent
        learnt = running.learned_by(last)
        return ask_for_day(
            *(strategy, day, running, line.book, observed),
            scratch=scratch,
            child=StrategyChild,
            learned=None
            if learnt is None
            else self._learn(
                *(strategy, catalog, learnt, observed.through, scratch, known_us), tables=tables
            ),
        )

    def _learn(
        self,
        strategy: StrategyFile,
        catalog: FeatureCatalog,
        before: Learnt,
        day: date,
        scratch: Path,
        known_us: int,
        *,
        tables: TableDays | None,
    ) -> tuple[Learnt, bytes]:
        """What the file has learned by `day`, every fit due since `before` made in its order as
        its judge makes them, and what the fit in use returned."""
        with TemporaryDirectory(prefix="learn-", dir=scratch) as own:  # another book may learn too
            fits = learn_by(
                *(self._workspace, catalog, strategy),
                Learned.read(strategy_documents.read(self._workspace, before.document)),
                *(day, Path(own)),
                now_us=known_us,
                lived=lived_days(history.read_forward_record()),
                tables=tables,
            )
        if fits.made:
            failed = fits.made[-1].failed
            before = keep_learned(
                self._workspace, fits.learned(), failed=None if failed is None else failed["what"]
            )
        return before, fits.on(day)


__all__ = ["LEARNT", "StrategyFileDays", "file_daily_identity", "keep_learned", "running_file"]
