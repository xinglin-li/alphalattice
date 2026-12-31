"""A strategy's file asked for its days by the daily update.

The bytes that run are the ones the workspace kept when they were checked and judged. A session is
read as the workspace knew it when the update sealed its inputs, however often it is asked; the
update seals the answer before anything is decided from it, and a session already sealed is never
asked again.

A file that names a list of its own is asked on that list as it was on the day. Files whose updates
seal the same inputs are asked from one read of the day, each on its own list.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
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
from alphalattice.control.data_platform.readiness import latest_settled_session
from alphalattice.control.product_host.composition import strategy_documents
from alphalattice.control.product_host.research_authoring.feature_activations import (
    feature_catalog_for,
)
from alphalattice.control.task_control.authored_file import kept
from alphalattice.control.task_control.file_list import Form, read_list
from alphalattice.control.task_control.strategy_child import StrategyChild
from alphalattice.control.task_control.strategy_file import STRATEGY, StrategyFile
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.workspace_runtime.paths import make_confined_parents, resolve_confined
from alphalattice.foundation.causal_outcomes.execution.readers import planned_local_qa_schedule
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    DayRead,
    lived_days,
    read_day,
)
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.listing_terms import listing_terms_history
from alphalattice.foundation.market_data_ops.storage.world_companies import list_told_on
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    DayInput,
    ForwardBookProvider,
    LineAtClose,
    RunningBook,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_asked import (
    ask_for_day,
    kept_as_it_is,
)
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
from alphalattice.investment.portfolio_strategy_lab.application.list_day import list_of_day
from alphalattice.investment.portfolio_strategy_lab.application.lot_execution import (
    HeldPaper,
    one_lot,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import LastBook
from alphalattice.investment.portfolio_strategy_lab.application.strategy_fits import Learned
from alphalattice.investment.portfolio_strategy_lab.application.strategy_trial import learn_by
from alphalattice.markets import Market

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
    workspace_id: str | None = None,
    learned: Learnt | None = None,
    ranks_across: bool = False,
) -> PortfolioFileCheckpoint:
    """A judged file put to run from the book its judged run ended with.

    Args:
        strategy: The judged bytes.
        strategy_id: The strategy its days are kept and asked for under.
        entry: The try the bytes were judged under.
        opening_hash: The judge's document that holds the last book.
        last: That book.
        listings: The names of the workspace's list today, each with its symbol, and those a file
            names by hand besides.
        source_hash: The version of the workspace's list they come from.
        now: The moment it is put to run.
        workspace_id: The workspace whose own workbook supplies terms for the opening.
        learned: What a file that learns ended its run with (`keep_learned`).
        ranks_across: Whether it was judged with its names ranked across the whole list it names.

    Raises:
        ValueError: The last book's holding did not end at the last completed session: the run can
            go on, by the same rules, to that session first (a book of cash waits for none); or a
                file that learns came without what it learned.
    """
    if (strategy.learns is None) != (learned is None):
        raise ValueError("portfolio_update.file_learned_unnamed")
    listed = read_list(strategy.universe)
    venue = None if listed is None else listed.venue
    (filled,) = (
        point
        for point in planned_local_qa_schedule(last.session, last.session, of=venue)
        if point.formation_session == last.session
    )
    if any(last.names) and filled.holding_end_session != latest_settled_session(now, of=venue):
        raise ValueError("portfolio_update.file_run_ended_earlier")
    symbols = {**last.symbols, **listings}
    axis = tuple(sorted({*listings, *(name for names in last.names for name in names)}))
    paper = None
    if venue is not None:
        if last.paper is None:
            raise ValueError("portfolio_update.file_opening_invalid")
        terms = listing_terms_history(
            {symbols[name]: name for name in axis}, world_reads.cutoff(now), workspace=workspace_id
        )
        day = now.astimezone(venue.zone).date()
        paper = HeldPaper(
            venue.id,
            {name: one_lot(terms.get(symbols[name]), day) for name in axis},
            last.paper,
        )
    return PortfolioFileCheckpoint.create(
        activated_at=now,
        strategy_id=strategy_id,
        name=strategy.name,
        file_hash=strategy.hash,
        entry=entry,
        opening_hash=opening_hash,
        universe=strategy.universe,
        parts=strategy.parts,
        ranks_across=ranks_across,
        largest_name=strategy.largest_name,
        ordered_listing_ids=axis,
        listing_labels=tuple(symbols[name] for name in axis),
        initial_book=opening_book(last, axis, filled, paper=paper),
        learned=learned,
        source_hashes=(source_hash,),
    )


type TablesOfDay = Callable[[StrategyFile, str, date, int], TableDays | None]
"""What a file reads of its kept tables on a day, by the try it was judged under and the moment
the update sealed its inputs at."""


def _no_tables(strategy: StrategyFile, *_: object) -> None:
    if strategy.tables:
        raise ValueError("strategy.table_not_built")


@dataclass(frozen=True, slots=True)
class _Sealed:
    """The sessions read of the inputs one update sealed, for the files asked after it."""

    source: str
    factors: str
    known_us: int
    days: dict[tuple[str | None, date, bool], DayRead] = field(default_factory=dict)
    """By the calendar, the session, and whether it was read as known now (`read_day`)."""


class StrategyFileDays:
    """Asks the running files of one workspace for their days."""

    def __init__(
        self,
        workspace: Path,
        clock: Callable[[], datetime],
        tables: TablesOfDay = _no_tables,
        *,
        tell_lists: Callable[[], object] | None = None,
    ) -> None:
        """Bind the workspace, which kept the judged bytes, the Host's clock, what makes the kept
        `tables` a file names for its day, and what tells the store of index lists the workspace
        has and it has not."""
        self._workspace, self._clock, self._tables = workspace, clock, tables
        self._tell_lists = tell_lists
        self._sealed: _Sealed | None = None

    def implementation(self) -> str:
        """The identity of the rules that decide a file's day."""
        return file_daily_identity()

    @property
    def open_book(self) -> ForwardBookProvider:
        """The replay's own book, opened on what every part held."""
        return open_file_parts

    def known_us(self, running: RunningBook, source: str, through: date) -> int:
        """What an update that seals its inputs now knows, as a moment in microseconds: this one,
        or the one a session was read at for another file while nothing it is read from has moved.

        Args:
            running: The running file's book.
            source: The workspace's inputs, by the identity the update seals.
            through: The last session it decides.
        """
        assert isinstance(running, PortfolioFileCheckpoint)
        now: int = world_reads.cutoff(self._clock())
        sealed = self._sealed
        of = read_list(running.universe)
        index = of.value if of is not None and of.form is Form.INDEX else None
        if index is not None and self._tell_lists is not None:
            self._tell_lists()  # while another writer has the store the day reads what it holds
            now = world_reads.cutoff(self._clock())
        venue = None if of is None else of.venue
        read = (None if venue is None else venue.id, through)
        if sealed is None or sealed.source != source or read not in {k[:2] for k in sealed.days}:
            return now
        moved = index and list_told_on(index, now) != list_told_on(index, sealed.known_us)
        return now if moved else sealed.known_us

    def ask(
        self,
        running: RunningBook,
        line: LineAtClose,
        observed: LocalQAMarketSnapshot,
        *,
        known_us: int,
        source: str,
        factors: str,
        last: DayInput | None,
    ) -> FileDayAnswer:
        """Ask for the session `observed` ends with, on what the book holds at its close.

        Args:
            running: The running file's book.
            line: The book at that close, with what the last day left settled.
            observed: The market through the session.
            known_us: The moment the update sealed its inputs at (`known_us`).
            source: Those inputs, by their identity.
            factors: The factors the update began with, by their catalog's hash: one a person
                turns on or off since is the next update's.
            last: The answer sealed for the day before, which names what the file had learned.

        Returns:
            The answer to seal: the part's shares, or what the file did wrong or its list lacks.

        Raises:
            ValueError: The judged bytes or those factors are not kept here, the session cannot be
                read, the last decision's entry has not been observed, or this computer has no
                room; the code is the cause's own, and nothing is sealed.
        """
        if line.pending is not None:
            raise ValueError("portfolio_update.previous_entry_pending")
        try:
            return self._ask(running, line, observed, known_us, source, factors, last)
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
        source: str,
        factors: str,
        last: DayInput | None,
    ) -> FileDayAnswer:
        assert isinstance(running, PortfolioFileCheckpoint)
        workspace = self._workspace
        strategy = kept(resolve_confined(workspace, STRATEGY.checked), running.file_hash, STRATEGY)
        if (catalog := feature_catalog_for(workspace, factors)) is None:
            raise ValueError("workspace_data_update.panel_binding_mismatch")
        learnt, judged_on, through = running.learned_by(last), None, observed.through
        if (of := read_list(running.universe)) is None:
            read = self._read(catalog, source, factors, through, known_us)
            assert read.own is not None  # it was read for every list
            day = read.on(read.own)
        else:
            named, judged_on, short = list_of_day(
                *(workspace, catalog, of, through),
                now_us=known_us,
                across=running.ranks_across,
                standing=running.ordered_listing_ids,
            )
            read = self._read(
                *(catalog, source, factors, through, known_us, named.union),
                of=of.venue,
                later=through in named.came_later,
            )
            if short is not None:
                assert read.own is not None
                return kept_as_it_is(
                    *(read.on(read.own), running, line.book, observed, short),
                    learnt=learnt,
                    judged_on=judged_on,
                )
            day = read.on(named)
        tables = self._tables(strategy, running.entry, through, known_us)
        if tables is not None:
            day = tables.on(day)
        scratch = make_confined_parents(workspace, f"{_ASKING}/any").parent
        return ask_for_day(
            *(strategy, day, running, line.book, observed),
            judged_on=judged_on,
            scratch=scratch,
            child=StrategyChild,
            learned=None
            if learnt is None
            else self._learn(
                *(strategy, catalog, learnt, through, scratch, known_us),
                across=running.ranks_across,
                tables=tables,
            ),
        )

    def _read(
        self,
        catalog: FeatureCatalog,
        source: str,
        factors: str,
        day: date,
        known_us: int,
        names: Collection[str] = (),
        *,
        of: Market | None = None,
        later: bool = False,
    ) -> DayRead:
        """The session of these inputs with the workspace's own list and `names`: as it was read
        for another file, or read now for the files after this one. A list a name of which came
        `later` has a reading of its own, so no other file's day moves with it."""
        sealed = self._sealed
        if sealed is None or (sealed.source, sealed.factors, sealed.known_us) != (
            *(source, factors),
            known_us,
        ):
            sealed = _Sealed(source, factors, known_us)
        key = (None if of is None else of.id, day, later)
        if (read := sealed.days.get(key)) is None or not read.holds(names):
            besides = names if read is None else {*names, *read.listings}
            read = read_day(
                *(self._workspace, catalog, day),
                now_us=known_us,
                besides=besides,
                of=of,
                later=later,
            )
            sealed.days[key] = read
            self._sealed = sealed
        return read

    def _learn(
        self,
        strategy: StrategyFile,
        catalog: FeatureCatalog,
        before: Learnt,
        day: date,
        scratch: Path,
        known_us: int,
        *,
        across: bool,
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
                across=across,
                tables=tables,
            )
        if fits.made:
            failed = fits.made[-1].failed
            before = keep_learned(
                self._workspace, fits.learned(), failed=None if failed is None else failed["what"]
            )
        return before, fits.on(day)


__all__ = ["LEARNT", "StrategyFileDays", "file_daily_identity", "keep_learned", "running_file"]
