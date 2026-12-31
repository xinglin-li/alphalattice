"""A judged strategy file as something `strategy deploy` starts, beside an installed strategy.

A name is a file when no installed strategy has it, when it is written with its folder, or when a
file already runs, or closes, under it. The file runs under its own name and the start of its
bytes' hash, so an edited file is another strategy with a record of its own, and the one it
replaces settles under its own name.

Its start opens the prices its judgement was kept from: the judge's own run goes on through them
to the last session held, and the running book opens on what that run then holds.

One file starts before it is judged: the example a first use begins with, in the bytes it ships
in, from cash, where nothing has run yet. It opens no price, and everything said of it says that
it is not judged.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Protocol, cast

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.data_platform.readiness import latest_settled_session
from alphalattice.control.product_host.composition import strategy_documents
from alphalattice.control.product_host.composition.data_question import (
    bring_written,
    names_told,
)
from alphalattice.control.product_host.composition.strategy_activation import Opening
from alphalattice.control.product_host.composition.strategy_judge_task import checked_file
from alphalattice.control.product_host.research_authoring.feature_activations import (
    workspace_feature_catalog,
)
from alphalattice.control.task_control.authored_file import kept
from alphalattice.control.task_control.file_list import FileList, Form, read_list
from alphalattice.control.task_control.strategy_authoring import (
    EXAMPLE,
    check_example,
    example,
    runs_as,
)
from alphalattice.control.task_control.strategy_file import STRATEGY, StrategyFile
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.workspace_runtime.paths import resolve_confined
from alphalattice.foundation.causal_outcomes.execution.readers import planned_local_qa_schedule
from alphalattice.foundation.data_layer.history_file_results import (
    StandingResult,
    file_result,
    newest_try,
)
from alphalattice.foundation.data_layer.history_file_tries import entry_of, ledger
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.runtime.strategy_days import LIST, sessions_held
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.coverage import written_names
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application.goals import target_sessions
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.investment.portfolio_strategy_lab.application.file_book import (
    PortfolioFileCheckpoint,
)
from alphalattice.investment.portfolio_strategy_lab.application.file_day import DayList
from alphalattice.investment.portfolio_strategy_lab.application.list_day import list_of_day
from alphalattice.investment.portfolio_strategy_lab.application.list_trial import by_the_whole
from alphalattice.investment.portfolio_strategy_lab.application.strategy_book import LastBook
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import Word
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.identity import identity_blake3, tagged_blake3
from alphalattice.markets import Market

if TYPE_CHECKING:
    from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest

    from .application_session import WorkspaceApplicationSession
    from .goals import GoalApplication
    from .research_workspace import ResearchWorkspaceTakeover
    from .strategy_activation import StrategyActivation, _Book
    from .strategy_judge_task import StrategyJudgeCommand

_SAID = {
    Word.BETTER: "strategy_deploy.past_of_a_file_better",
    Word.UNTOLD: "strategy_deploy.past_of_a_file_untold",
    Word.REPEATS: "strategy_deploy.past_of_a_file_repeats",
    Word.WORSE: "strategy_deploy.past_of_a_file_worse",
    Word.LUCK: "strategy_deploy.past_of_a_file_luck",
    Word.TOO_SHORT: "strategy_deploy.past_of_a_file_too_short",
}
"""The scorecard's one line, by what its lead means with the files tried until now."""


class FileHost(Protocol):
    """What a file's start needs of the Host, whose operations load this module: so it names no
    class of theirs."""

    @property
    def activations(self) -> StrategyActivation | None: ...
    @property
    def judge_task(self) -> StrategyJudgeCommand: ...
    @property
    def goals(self) -> GoalApplication: ...
    @property
    def workspace_session(self) -> WorkspaceApplicationSession: ...


@dataclass(frozen=True, slots=True)
class NamedFile:
    """A checked file by the name it was asked for."""

    asked: str
    strategy: StrategyFile
    runs_as: str
    """The name its days are kept and asked for under."""


def named_file(host: FileHost, name: str) -> NamedFile | None:
    """The strategy file `name` is, or None where it is an installed strategy, or nothing.

    Raises:
        StrategyRefused: The file is no strategy, or no check passed it as it stands.
    """
    workspace, activations = host.workspace_session.workspace, host.activations
    assert activations is not None
    files = {
        row.strategy_package_id: row.strategy_package_hash
        for row in activations.manifest().decision_updates or ()
        if row.runs is not None
    }
    if name in files:
        folder = resolve_confined(workspace, STRATEGY.checked)
        return NamedFile(name, kept(folder, files[name], STRATEGY), name)
    stem = name.removeprefix(f"{STRATEGY.folder}/").removesuffix(".py")
    if stem == name and name in activations.packages():
        return None
    if stem == name and not resolve_confined(workspace, STRATEGY.shown(stem)).is_file():
        return None
    strategy = checked_file(workspace, stem, STRATEGY)
    # The same bytes under another file's name are the strategy that already has a record.
    held = next((name for name, file in files.items() if file == strategy.hash), None)
    return NamedFile(name, strategy, held or runs_as(stem, strategy))


def file_opening(host: FileHost, file: NamedFile, *, asked: bool = False) -> Opening:
    """What putting a judged file to work now would open with.

    Args:
        host: The workspace's operations.
        file: The judged file.
        asked: Whether the start has asked that no daily update needs what it changes; anyone
            else asks here.

    Raises:
        DataError: `strategy_deploy.list_falls_short`: the list it names is today not one its judge
            would take, with what it lacks.
        ValueError: It already runs; `strategy_deploy.not_judged`, or
            `strategy_deploy.file_did_not_run`, with its name; `strategy_deploy.prices_behind`,
            when its run could not reach the last session; or work of a daily update that needs
            what the start would change.
    """
    activations = host.activations
    assert activations is not None
    if file.runs_as in activations.running():
        raise ValueError("strategy_activation.already_active")
    trial, standing = _judged(file)
    if file.strategy.tables:
        from alphalattice.control.product_host.strategies import (  # lazy: a file that names tables
            kept_tables,
        )

        try:
            kept_tables.require_recipes(file.strategy)
        except StrategyRefused as error:
            raise ValueError(f"{error.code}:{file.asked}") from error
    card = host.judge_task.answer(trial, standing)
    shut = card["kept_shut"]
    closing = {
        row.strategy_package_id
        for row in activations.manifest().decision_updates or ()
        if row.closes_after is not None
    }
    of = read_list(file.strategy.universe)
    venue = None if of is None else of.venue
    back = _goes_on(host, file, trial)
    if not asked:
        activations.between_updates(None if back else file.runs_as)
    year = None
    if back is not None:
        since = back[1]
    else:
        settled = latest_settled_session(activations.clock(), of=venue)
        if date.fromisoformat(shut["through"]) < settled:
            raise ValueError("strategy_deploy.prices_behind")
        # The run ends with the last holding that has ended; the daily run asks from the next day.
        since = max(
            point.formation_session
            for point in planned_local_qa_schedule(settled - timedelta(days=14), settled, of=venue)
            if point.holding_end_session <= settled
        )
        year = (date.fromisoformat(card["span"]["last"]), settled)
    decides_on, enters_on, closes_after, behind = activations.first_days(since, of=venue)
    judged_on = None if of is None else _list_today(host, of, trial)
    return Opening(
        book_task_id=None,
        trial=trial,
        list_revision=_revision(_listed(host, of=venue), judged_on),
        judged_on=judged_on,
        opened=date.fromisoformat(shut["opened"]) if "opened" in shut else None,
        seen=date.fromisoformat(shut["seen_through"]) if "seen_through" in shut else None,
        package_hash=file.strategy.hash,
        universe=file.strategy.universe if of is None else of.shown,
        decides_on=decides_on,
        enters_on=enters_on,
        closes_after=closes_after,
        record="GOES_ON" if back else "BEGINS_AGAIN" if file.runs_as in closing else "FIRST",
        since=since,
        behind=behind,
        past=(
            _SAID[Word(card["word_today"])],
            {
                "first": card["span"]["first"],
                "last": card["span"]["last"],
                "earned": f"{card['strategy']['yearly_return']:+.1%}",
                "listed": f"{card['held_list']['yearly_return']:+.1%}",
                "lead": f"{100 * card['lead']['yearly']:+.1f}",
            },
        ),
        year=year,
    )


def example_file() -> NamedFile:
    """The example a first use begins with, as it ships, whatever the workspace's copy says."""
    strategy = example()
    return NamedFile(EXAMPLE, strategy, runs_as(EXAMPLE, strategy))


def example_opening(host: FileHost, *, asked: bool = False) -> Opening:
    """What starting the example before it is judged would open with: a book of cash, and the
    session the first use's date asks for as its first, or the next in time where that is sooner.

    Args:
        host: The workspace's operations.
        asked: Whether the start has asked that no daily update needs what it changes.

    Raises:
        ValueError: `strategy_deploy.not_judged` where a strategy runs or closes here, no first
            use is open or no try of the file is entered: it starts as any other file then.
    """
    activations, first = host.activations, host.goals.first_use()
    assert activations is not None
    strategy = example()
    trial = newest_try(*ledger(), strategy.hash)
    named = None if first is None else first.declaration.target_date
    if activations.manifest().decision_updates or named is None or trial is None:
        raise ValueError(f"strategy_deploy.not_judged:{EXAMPLE}")
    if not asked:
        activations.between_updates(None)
    dated = date.fromisoformat(str(target_sessions(named)["formation_session"]))
    begins = min(dated, activations.first_days(dated)[0])
    points = planned_local_qa_schedule(begins - timedelta(days=14), begins)
    since = max(p.formation_session for p in points if p.formation_session < begins)
    return Opening(
        book_task_id=None,
        trial=trial,
        list_revision=_listed(host).revision_sha256,
        package_hash=strategy.hash,
        universe=strategy.universe,
        decides_on=begins,
        enters_on=next(p.entry_session for p in points if p.formation_session == begins),
        closes_after=since,
        record="FIRST",
        since=since,
        behind=activations.first_days(since)[3],
        past=("strategy_deploy.past_of_a_file_not_judged", {}),
        year=None,
    )


def start_example(
    host: FileHost,
    takeover: Callable[[_Book | None], ResearchWorkspaceTakeover],
    list_revision: str,
) -> dict[str, Any]:
    """Put the example to work from cash, once it has passed its check on this computer.

    Raises:
        ValueError: The terms have changed, or work of a daily update needs what this changes.
        StrategyRefused: What the file did wrong here.
    """
    from .strategy_file_daily import running_file  # lazy: only a file's start opens its book

    activations, workspace = host.activations, host.workspace_session.workspace
    assert activations is not None
    takeover(None)
    file, opening = example_file(), example_opening(host)
    parts = file.strategy.parts
    check_example(workspace, {f.factor_id: f.formula for f in FeatureCatalog.load().factors})
    last = LastBook(opening.since, parts, ({},) * parts, (1 / parts,) * parts, {})
    opened = strategy_documents.publish(
        workspace,
        {"file": file.strategy.hash, "trial": opening.trial, "last_book": last.document()},
    )
    return activations.start_file(
        file.runs_as,
        lambda now: running_file(
            file.strategy,
            strategy_id=file.runs_as,
            entry=str(opening.trial),
            opening_hash=opened,
            last=last,
            listings=_names(_listed(host)),
            source_hash=list_revision,
            now=now,
        ),
        takeover,
    )


def start_file(
    host: FileHost,
    file: NamedFile,
    takeover: Callable[[_Book | None], ResearchWorkspaceTakeover],
    list_revision: str,
) -> dict[str, Any]:
    """Put a judged file to work in the place of what the person's yes replaces.

    One that is still closing goes on with its own book. Any other opens the prices its
    judgement was kept from first, outside the writer's gate, since that takes the file's whole
    year; until the one write that follows, what runs goes on. What those prices showed is part
    of the answer and changes nothing by itself.

    Args:
        host: The workspace's operations.
        file: The judged file.
        takeover: What the yes lets it take over, asked again under the writer's gate.
        list_revision: The version of its list the yes was given on, which `takeover` finds
            there: the names its running book opens on.

    Raises:
        ValueError: The terms have changed, or the run did not reach the last session.
        DataError: A day can no longer be read as it was known.
        StrategyRefused: What the file did wrong, with the day it did it on.
    """
    from .strategy_file_daily import (  # lazy: only a file's start opens its book
        LEARNT,
        running_file,
    )

    activations = host.activations
    assert activations is not None
    trial, standing = _judged(file)
    if _goes_on(host, file, trial) is not None:
        return activations.resume(file.runs_as, takeover)
    # Nothing is opened for terms that have moved, or while an update needs what runs.
    activations.between_updates(file.runs_as)
    takeover(None)
    digest, later = host.judge_task.open_the_year(trial, standing.scorecard, list_revision)
    entered = entry_of(ledger()[0], trial)
    if file.strategy.tables:
        from alphalattice.control.product_host.strategies import (  # lazy: a file that names tables
            kept_tables,
        )

        kept_tables.keep_for_good(entered.params["tables"])
    learned, of = later.get("learned"), read_list(file.strategy.universe)
    across = of is not None and by_the_whole(entered)
    written = () if of is None else of.names

    def opened(now: datetime) -> PortfolioFileCheckpoint:
        listed = _listed(host, of=None if of is None else of.venue)
        market = MarketDataRepository(host.workspace_session.workspace)
        return running_file(
            file.strategy,
            strategy_id=file.runs_as,
            entry=trial,
            opening_hash=digest,
            last=LastBook.read(later["last_book"]),
            listings=written_names(written, market, listed) | _names(listed),
            source_hash=listed.revision_sha256,
            now=now,
            workspace_id=world_reads.workspace(market.path),
            learned=None if learned is None else LEARNT.validate_python(learned),
            ranks_across=across,
        )

    answer = activations.start_file(
        file.runs_as,
        opened,
        takeover,
    )
    return answer | _what_the_year_showed(later)


def _list_today(host: FileHost, of: FileList, trial: str) -> DayList:
    """What the list a file names comes to on the last session held here, ranked as its judge
    ranked it in `trial`.

    Raises:
        DataError: `strategy_deploy.list_falls_short`.
    """
    if of.form is Form.INDEX:
        names_told(cast(Any, host))  # the question says of which day the list is
    workspace = host.workspace_session.workspace
    through = sessions_held(workspace, of=of.venue)[1]
    written = of.names if of.venue is None else ()  # another market's list holds its own prices
    if (lacks := bring_written(written, cast(Any, host), "HUMAN", through=through)) is not None:
        raise DataError(str(lacks["detail"]), code=str(lacks["failure_code"]))
    _, judged_on, short = list_of_day(
        *(workspace, workspace_feature_catalog(workspace, of=of.venue), of, through),
        now_us=world_reads.cutoff(utc_now()),
        across=by_the_whole(entry_of(ledger()[0], trial)),
    )
    if short is not None:
        raise DataError(
            f"{short.words} Name a list with prices here for nine in ten of its companies, or add"
            " the missing ones to the workspace's own list, and judge the file again",
            code="strategy_deploy.list_falls_short",
        )
    return judged_on


def _revision(listed: UniverseManifest, judged_on: DayList | None) -> str:
    """The version of a file's list: the workspace's own, or with it who is on the one it names."""
    own: str = listed.revision_sha256
    if judged_on is None:
        return own
    return str(tagged_blake3(identity_blake3(f"{own} {judged_on.members}".encode())))


def _listed(host: FileHost, *, of: Market | None = None) -> UniverseManifest:
    """The names the workspace's own list holds now."""
    listed = MarketDataRepository(
        host.workspace_session.workspace
    ).current_quality_filtered_research_manifest(market_profile_id=LIST if of is None else of.id)
    if listed is None:
        raise ValueError("portfolio_update.checkpoint_listing_authority_mismatch")
    return listed


def _names(listed: UniverseManifest) -> dict[str, str]:
    """Each listing's symbol in a version of the workspace's own list."""
    return {listing.listing_id: listing.symbol for listing in listed.listings}


def told_again(host: FileHost, runs_as: str) -> dict[str, Any]:
    """What a started file's answer says of the prices its start opened, read back from the book
    it runs on, for a start whose Host stopped between the swap and its answer."""
    activations = host.activations
    assert activations is not None
    [row] = [
        row
        for row in activations.manifest().decision_updates or ()
        if row.strategy_package_id == runs_as
    ]
    book = activations.ledger.load_running_book(row.checkpoint_hash)
    assert isinstance(book, PortfolioFileCheckpoint)
    return _what_the_year_showed(host.judge_task.later_days(book.opening_hash))


def _what_the_year_showed(later: dict[str, Any]) -> dict[str, Any]:
    shown = {name: later[name] for name in ("first", "last", "sessions", "strategy", "list")}
    said = {
        language: words.format(
            first=later["first"],
            last=later["last"],
            earned=f"{later['strategy']:+.1%}",
            listed=f"{later['list']:+.1%}",
        )
        for language, words in catalog_words()["strategy_deploy.what_the_year_showed"].items()
    }
    return {"kept_shut": shown | {"in_words": said}}


def _goes_on(host: FileHost, file: NamedFile, trial: str) -> tuple[str, date] | None:
    """The closing run of these bytes, and its last session: of this very try where they read kept
    tables, since the same bytes judged on other rows are another strategy."""
    activations = host.activations
    assert activations is not None
    return activations.continues(file.strategy.hash, trial=trial if file.strategy.tables else None)


def _judged(file: NamedFile) -> tuple[str, StandingResult]:
    """The newest try of these bytes, once it has ended with a scorecard."""
    log, held = ledger()
    trial = newest_try(log, held, file.strategy.hash)
    standing = None if trial is None else file_result(log, trial)
    if trial is None or standing is None:
        raise ValueError(f"strategy_deploy.not_judged:{file.asked}")
    if standing.lead is None:
        raise ValueError(f"strategy_deploy.file_did_not_run:{file.asked}")
    return trial, standing


__all__ = [
    "NamedFile",
    "example_file",
    "example_opening",
    "file_opening",
    "named_file",
    "start_example",
    "start_file",
    "told_again",
]
