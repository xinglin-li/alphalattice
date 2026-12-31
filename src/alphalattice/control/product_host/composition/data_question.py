"""A question put to the data in one SELECT, what one may read, and the prices and reports of the
companies a question names."""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import closing
from contextvars import ContextVar
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from functools import cache, partial
from itertools import chain, islice
from typing import TYPE_CHECKING, Any, Final, NamedTuple, Protocol, cast

from alphalattice.capabilities.data import market_days
from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.own_file import own_file
from alphalattice.control.data_platform.readiness import (
    daily_source_ready_at,
    latest_settled_us_session,
)
from alphalattice.control.product_host.composition.company_name_display import (
    company_names,
    name_words,
    tell_names,
    written_name,
)
from alphalattice.control.product_host.composition.company_reports import (
    NOT_A_FILER,
    NOT_OPEN,
    Company,
    bring_reports,
    numbers,
    registry_held,
    registry_of,
)
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.composition.result_standing import (
    HoldoutWorkspace,
    holdout_query_cutoff,
)
from alphalattice.control.product_host.maintenance.data_update import PROFILE
from alphalattice.control.product_host.research_authoring.feature_activations import (
    activated_feature_specs,
    workspace_feature_catalog,
)
from alphalattice.control.product_host.scripts import runs
from alphalattice.control.workspace_runtime.network_access import NetworkAccess, network_access
from alphalattice.evidence.alternative_evidence.sources.admission import (
    files_of_a_question,
    files_permitted,
    workspace_files_transport,
)
from alphalattice.evidence.alternative_evidence.sources.reported_figures import RULE
from alphalattice.evidence.alternative_evidence.storage.company_figures import (
    standing,
    told_twice,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.calls import record_price_read
from alphalattice.foundation.data_layer.factor_view import Factors
from alphalattice.foundation.data_layer.sql_read import (
    as_meant,
    columns_listed,
    filings_asked,
    may_ask_of_a_past_day,
    price_days,
    symbols_named,
    words_named,
)
from alphalattice.foundation.feature_engine.catalog.layer import FeatureCatalogLayer
from alphalattice.foundation.feature_engine.producers.reference_data import MarketReference
from alphalattice.foundation.feature_engine.runtime.strategy_days import workspace_manifest
from alphalattice.foundation.feature_engine.storage.value_store import FeatureValueStore
from alphalattice.foundation.market_data_ops.runtime.asked_names import (
    NO_PRICES,
    NO_SUCH_COMPANY,
    NOT_ALLOWED,
    AskedName,
    AskedNames,
    may_try_secondary,
    one_question,
)
from alphalattice.foundation.market_data_ops.runtime.filing_prices import exchange_sessions
from alphalattice.foundation.market_data_ops.sources.manifest import (
    asked_name_manifest,
    read_market_profile,
)
from alphalattice.foundation.market_data_ops.sources.providers import (
    HistoricalHydrationProvider,
    YFinanceMarketDataProvider,
    fetches_locally,
    market_provider,
)
from alphalattice.foundation.market_data_ops.storage import (
    coverage,
    market_snapshots,
    payouts_listed_twice,
    world_reads,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    market_store,
)
from alphalattice.foundation.market_data_ops.storage.filing_lists import admit_shipped_membership
from alphalattice.foundation.market_data_ops.storage.listing_ids import asked_listing, world_listing
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    entry,
    join,
    refusal_words,
    shell,
    worded,
)
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.message_catalog import factor_formula, factor_named
from alphalattice.interface.local_application.portfolio_research import (
    OperationCaller,
    PortfolioResearchOperationRequest,
)
from alphalattice.interface.local_application.questions import NETWORK_QUESTION, PRICES_QUESTION
from alphalattice.interface.local_application.record_report import spoken
from alphalattice.kernel.telemetry import resolved_input
from alphalattice.markets import MARKETS, Market, asked_market, market
from alphalattice.protocols.plugin_contract.readers import (
    MarketQuote,
    NotHeld,
    PriceWindow,
    PriceWindows,
    validate_until,
)
from alphalattice.protocols.plugin_contract.tool import Lack, Say, told_lack

if TYPE_CHECKING:
    from pathlib import Path

    from alphalattice.control.product_host.maintenance.data_update import (
        WorkspaceDataUpdateApplication,
    )
    from alphalattice.evidence.alternative_evidence.contracts import SecIssuerRegistrySnapshot

    from .application_session import WorkspaceApplicationSession
    from .evidence_review_application import EvidenceReviewApplication
    from .goals import GoalApplication
    from .operation_route_families import WorkspaceOperationCall
    from .reported_figures_task import ReportedFigures

_OF_REPORTS: Final = re.compile(r"\b(?:figure|filing)\b", re.IGNORECASE)
"""The views that hold what companies have reported, as a statement names them."""
_OF_FIGURES: Final = re.compile(r"\bfigure\b", re.IGNORECASE)
_TOTALS: Final = ("revenue", "assets", "shares_outstanding")
"""The figures that are a whole: a company at work seldom has nought of one, and never less."""
_YEAR: Final = re.compile(r"\b(?:19|20)\d\d\b")
FIGURES: Final = tuple(str(one) for one in RULE["figures"])
OF_SHARES: Final = ("earnings_per_share", "diluted_shares", "shares_outstanding")
"""The figures a split moves."""
FORMS_READ: Final = ("10-Q", "10-K")
_LISTINGS: Final = (world_listing, asked_listing)
"""The figures `figure` holds of every company, by the registered rule."""
_PHRASES: Final = 3
"""The most words of a statement offered to the search of a company's filings."""
_LISTS: Final = "us-current-index-research"
INDEX: Final = str(market(None).reference)
"""The fund a question's figures are set beside: that of the market a name asked by its symbol alone
is of. A list's preparation brings its prices; where none has, the first question that stands beside
it does."""
BOOK: Final = "book"
STRATEGY: Final = "strategy:"
SECTOR: Final = "sector:"
_FITS: Final = 10
"""How many companies are told that fit one name."""
NO_LIST: Final = "analysis.no_list_prepared"
"""Only a prepared list answers for the name asked, and none is prepared here."""
AT_MOST: Final = 20
"""How many companies one question may send for."""
_SYMBOL: Final = re.compile(r"[A-Z][A-Z0-9]{0,5}([.-][A-Z]{1,2})?")
TOLD: Final = 20
"""How many of the companies asked about are told one by one."""
READS_ONLY: Final = "asked_names.session_reads_only"
_PUBLIC: Final = (YFinanceMarketDataProvider,)
"""The sources shipped here that anybody reads unnamed, so that asking about a company is the yes
to them. A plugin's own source, whatever it says of itself, is asked for."""
_TOO_MANY: Final = "asked_names.too_many_to_fetch"
_PRICES_ALONE: ContextVar[bool | None] = ContextVar("a_question_of_prices", default=None)
"""Whether a tool that answers from prices sends for them: it has no use for their reports, which
are read with them only where the person agreed to filings. None outside a question's own fetch,
whose answer nobody but the question reads."""
_LEAST_DAYS: ContextVar[int] = ContextVar("the_days_a_question_needs", default=0)
"""How many days with a price a question needs of a company: one whose list here has fewer is sent
for as one no list has."""
_SOURCE_BUSY: Final = "asked_names.source_busy"
_BUSY: Final = timedelta(minutes=5)
"""How long a source that turned an ask away is left alone, as the lists' own download does."""
_LOOKED: Final = timedelta(minutes=1)
"""When a look among the companies held that did not end is worth another."""


class QuestionHost(HoldoutWorkspace, Protocol):
    """What a question needs of the Host: its workspace, and the names its reviews know."""

    @property
    def workspace_session(self) -> WorkspaceApplicationSession:
        """The session that holds the workspace."""
        ...

    @property
    def review(self) -> EvidenceReviewApplication | None:
        """The reviews, whose register names companies; None where none is open."""
        ...

    @property
    def goals(self) -> GoalApplication:
        """The goals, whose clock says what day it is."""
        ...

    @property
    def reported_figures(self) -> ReportedFigures:
        """The reading of the list's reports behind the person's own work."""
        ...

    @property
    def data_update(self) -> WorkspaceDataUpdateApplication | None:
        """The daily update, whose price source a fetch asks; None where the workspace has none."""
        ...


def told(operations: QuestionHost, statement: str = "") -> str | None:
    """What an answer to `statement` must say of what the Host knows and world does not yet: the
    companies' names and lists, told to world here, and how far the reading of their reports is."""
    said = [names_told(operations)]
    if _OF_REPORTS.search(statement):
        said.append(_reports_read(operations))
    return " ".join(filter(None, said)) or None


def _reports_read(operations: QuestionHost) -> str | None:
    """Why the views of the companies' reports may not hold the whole list yet; None where they do,
    or where there is no list to read."""
    if not files_permitted(operations.workspace_session.workspace, operations.goals.clock()):
        return (
            "`filing` and `figure` hold the reports of the companies that were named here: name one"
            " by its `symbol`, or by `alphalattice data fetch`. The reports of a whole list are"
            " read once the person has agreed to SEC filings."
        )
    reading = operations.reported_figures.command
    task = reading.task()
    if task is not None and reading.followed(task):
        return None
    if task is None and not reading.companies():
        return None
    done = reading.stands
    came = "" if done is None else f": {done[0]:,} of {done[1]:,} companies are in"
    return (
        f"The reports of the list's companies are not all read yet{came}. Do not take an answer"
        " over the whole list as whole; one company's come at once by `data fetch`."
    )


def names_told(operations: QuestionHost) -> str | None:
    """Tell world what the workspace alone knows, where it changed: its prices' basis, its
    companies' names and its index lists. A statement reads world and nothing else. While another
    writer has world it is not waited for: what an answer must then say of these facts."""
    opened, review = history.opened_log(), operations.review
    workspace = operations.workspace_session.workspace
    if opened is None or market_store(MarketDataRepository(workspace)) is None:
        return None
    known = tell_names(workspace, opened[1], None if review is None else review.registry)
    if known is None or "waits_since" not in known:
        return None
    if (since := known["waits_since"]) is None:
        return "The companies' names and index lists are not recorded yet: ask again in a minute."
    at = datetime.fromtimestamp(since / 1e6, UTC).strftime("%Y-%m-%d %H:%M UTC")
    return (
        f"The companies' names and index lists here are of {at}; a newer change waits to"
        " be recorded. Do not take a name or a list as settled: ask again in a minute."
    )


def factors_here(
    operations: QuestionHost, *, by_us: int | None = None
) -> Callable[[], Factors | None]:
    """What a statement asked here may read of the workspace's factors, now or at a moment."""
    return partial(_factors, operations.workspace_session.workspace, by_us)


def _factors(workspace: Path, by_us: int | None) -> Factors:
    """The factors of the workspace's installed catalog, its own included, each with its line, and
    where its values of them stand."""
    catalog = workspace_feature_catalog(workspace)
    store = FeatureValueStore(
        MarketDataRepository(workspace).path, FeatureCatalogLayer.over(catalog)
    )
    lines = {
        one.factor_id: (
            f"{factor_named(one.factor_id)} Formula: {factor_formula(one.factor_id, one.formula)}"
        )
        for one in catalog.factors
    }
    own = frozenset(one.factor_id for one in activated_feature_specs(workspace))
    return Factors(store.asked(by_us=by_us), lines, own)


def read_surface(operations: QuestionHost) -> dict[str, object]:
    """What a SELECT may read here, as it stands (`history.read_surface`)."""
    try:
        found = history.read_surface(
            waits=partial(told, operations), factors=factors_here(operations)
        )
    except DataError as error:
        return refused(public_failure(error, "experience.history_unavailable"))
    return refused("experience.history_unavailable") if found is None else found


def _sent_for(
    statement: str, operations: QuestionHost, caller: OperationCaller
) -> dict[str, object]:
    """What a statement's own companies, named by their symbols, brought before it is read: the
    prices they lack, and their reports where it reads those. What the answer then says of it:
    whose yes the network was used under, or the refusal that `stopped` it, with the question that
    is the person's to answer. A run of a script sends for nothing by a statement, nor does whoever
    may only read."""
    names, reports = symbols_named(statement), _OF_REPORTS.search(statement)
    if not names or runs.asks():
        return {}
    here = _Asked(names, operations)
    taken = dict.fromkeys(one.symbol for one in here.found.values() if one.symbol)
    owed = [one for one in taken if one != INDEX] if reports else here.owed
    if not owed or reads_only(caller):
        return {}
    if _companies_of(owed) > AT_MOST:
        return {"stopped": _TOO_MANY}
    body = _send_for(owed, operations, caller, prices_alone=not reports)
    # Why a company's reports were not read; or, of one with no price, which has none here, why not.
    brought = {
        one["symbol"]: one.get("reports") or ({} if "first_day" in one else one)
        for one in body.get("companies", ())
        if "symbol" in one
    }
    unread = {
        symbol: ":".join(filter(None, (each["why"], each.get("cause"))))
        for symbol, each in brought.items()
        if "why" in each
    }
    off = NOT_OPEN in unread.values() and not here.access().allowed
    if body.get("failure_code") != NOT_ALLOWED and not off:
        use = {"network_use": body["network_use"]} if "network_use" in body else {}
        return {**use, "unread": unread} if reports else use
    words = refusal_words(NOT_ALLOWED, workspace=here.workspace, now=here.now)
    told = {
        "person_questions": words.get("person_questions"),
        "network_use": body.get("network_use"),
    }
    return {"stopped": NOT_ALLOWED, **{key: one for key, one in told.items() if one}}


def _companies_of(symbols: Iterable[str]) -> int:
    """How many of these are companies a question names: the index beside them is not one."""
    return sum(one != INDEX for one in symbols)


def _send_for(
    owed: Sequence[str], operations: Any, caller: OperationCaller, *, prices_alone: bool
) -> dict[str, Any]:
    """The answer of the fetch of these companies, an operation of its own. The index is none of
    the `AT_MOST` that one request names, so where it would be one more it is sent for apart."""
    apart = len(owed) > AT_MOST

    def fetched(symbols: Iterable[str]) -> dict[str, Any]:
        named = PortfolioResearchOperationRequest(operation="DATA_FETCH", companies=tuple(symbols))
        return cast(dict[str, Any], operations.execute(named, caller=caller))

    token = _PRICES_ALONE.set(prices_alone)
    try:
        body = fetched(one for one in owed if one != INDEX or not apart)
        index = fetched((INDEX,)) if apart else {}
    finally:
        _PRICES_ALONE.reset(token)
    stopped = body if body.get("failure_code") or not index.get("failure_code") else index
    told = [*body.get("companies", ()), *index.get("companies", ())]
    uses = (body.get("network_use"), index.get("network_use"))
    return {**stopped, "companies": told, **said_once(uses)}


def holdout_query_notice(
    days: tuple[date, date] | None, operations: QuestionHost, caller: OperationCaller
) -> str | None:
    """Tell the caller before the answer exposes rows that could reach a sealed window."""
    cutoff = holdout_query_cutoff(days, operations, caller)
    if cutoff is None:
        return None
    return worded("research_holdout.query_notice", slots={"day": cutoff.isoformat()})


def lay_filings(statement: str, caller: OperationCaller) -> None:
    """Lay the filings a statement asks a past day's list of, once; a script and a caller that
    only reads lay nothing."""
    if "member" in statement.lower() and not (runs.asks() or reads_only(caller)):
        admit_shipped_membership(partial(filings_asked, statement))


def read_sql(
    request: PortfolioResearchOperationRequest,
    operations: QuestionHost,
    caller: OperationCaller = "SERVICE_AUTOMATION",
) -> dict[str, object]:
    """One agent SELECT over the registered views, read only (`history.read_sql`); refused by
    name, with the reader's own words on the statement. A script is told each column's type, since
    it makes a table of the rows, where a day's text and a text like a day read the same."""
    statement = request.sql if request.operation == "DATA_ASK" else request.experience_statement
    assert statement is not None
    if (listed := columns_listed(statement)) is not None:
        if not runs.asks():
            del listed["types"]
        return listed
    sent = _sent_for(statement, operations, caller)
    unread = cast(Mapping[str, str] | None, sent.pop("unread", None))  # named, so told by name
    asked = "" if unread is not None else statement
    try:
        if request.operation == "DATA_ASK":
            lay_filings(statement, caller)
        found = history.read_sql(
            statement=statement,
            waits=partial(told, operations, asked),
            factors=factors_here(operations),
            count_capped=request.operation == "DATA_ASK",
            save_capped=request.operation == "DATA_ASK" and not reads_only(caller),
        )
    except DataError as error:  # the read's own code, or the history unavailable
        if error.failure.code == "experience.sql_off_the_surface":
            meant, read_as = as_meant(statement)
            if read_as:  # refused before anything was sent for; now each view has its own name
                field = "sql" if request.operation == "DATA_ASK" else "experience_statement"
                again = replace(request, **{field: meant})
                answered = read_sql(again, operations, caller)
                if "notes" in answered:
                    answered["notes"] = [*read_as, *cast(list[str], answered["notes"])]
                return answered
        used = {key: sent[key] for key in ("network_use",) if key in sent}  # read all the same
        if "stopped" in sent and error.failure.code == "experience.no_market":
            return refused(sent["stopped"]) | used  # no price stands: none could be fetched
        return refused_in_words(error) | used
    if found is None:
        return refused("experience.history_unavailable")
    days = price_days(statement)
    record_price_read(days)
    field = "sql" if request.operation == "DATA_ASK" else "experience_statement"
    resolved_input(field, statement, statement)
    if not runs.asks():
        del found["types"]
    if stopped := sent.pop("stopped", None):
        workspace, now = operations.workspace_session.workspace, operations.goals.clock()
        said = refusal_words(str(stopped), workspace=workspace, now=now)
        found["notes"] = [str(said["detail"]), *found["notes"]]
    ranges = _OF_A_RANGE.search(statement) is not None
    paid = days if _OF_A_PAYMENT.search(statement) else None
    read_close = days is not None and _MAY_READ_A_CLOSE.search(statement)
    closes = _days_shown(found) or days if read_close else None
    symbols = symbols_named(statement)
    found["notes"] += as_read(operations, symbols, ranges=ranges, paid=paid, closes=closes)
    figures: tuple[str, ...] = ()
    if _OF_REPORTS.search(statement):
        figures = words_named(statement, "figure")
        found["notes"] = [*found["notes"], *_how_far_reports_reach(operations, symbols, figures)]
    if _OF_FIGURES.search(statement):
        if _asks_a_total(figures) and any(map(_nought_or_less, chain(*found["rows"]))):
            found["notes"] = [*found["notes"], str(worded("company_reports.nought_or_less"))]
        if not may_ask_of_a_past_day(statement):
            years = {int(one) for one in _YEAR.findall(statement)}
            found["notes"] = [*found["notes"], *_told_twice(operations, symbols, figures, years)]
    for symbol, why in (unread or {}).items():
        found["notes"] = [*found["notes"], f"{symbol}: {refusal_words(why)['detail']}"]
    if said_apart := _said_in_its_filings(symbols, figures, unread or {}):
        found["notes"] = [said_apart, *found["notes"]]
    if _reads_closes_alone(statement):
        found["notes"] = [*found["notes"], str(worded("data_ask.close_without_dividends"))]
    warning = holdout_query_notice(days, operations, caller)
    if (
        (issue := found.get("file_issue"))
        and found.get("shown_rows") is not None
        and issue.get("row_limit") is None
    ):
        summary = worded("data_ask.incomplete_file", slots={"shown": f"{found['shown_rows']:,}"})
        found["notes"] = [str(summary), *found["notes"]]
        if found.get("total_rows") is None:
            summary = " ".join(filter(None, (warning, summary)))
            return {"summary": summary} | found | sent
    if found.get("total_rows") is not None:
        fields = {
            "total": f"{found['total_rows']:,}",
            "shown": f"{found['shown_rows']:,}",
        }
        if whole := found.get("whole_table"):
            summary = worded(
                "data_ask.capped_file",
                slots=fields | {"path": whole["path"], "columns": ", ".join(whole["columns"])},
            )
        elif (issue := found.get("file_issue", {})).get("row_limit") is not None:
            summary = worded(
                "data_ask.capped_limit", slots=fields | {"limit": f"{issue['row_limit']:,}"}
            )
        else:
            summary = worded("data_ask.capped_preview", slots=fields)
        if warning:
            summary = " ".join(filter(None, (warning, summary)))
        return {"summary": summary} | found | sent
    return ({"summary": warning} if warning else {}) | found | sent


def _said_in_its_filings(
    symbols: Sequence[str], words: Sequence[str], unread: Collection[str]
) -> str | None:
    """What an answer over `figure` says of a word asked that is none of its figures, or of a
    company whose reports are not here: that the company's own filings say it, and the one call
    that quotes them. `symbols` and `words` are those the statement compares `symbol` and `figure`
    with."""
    lacking = [
        " ".join(re.findall(r"[^\W_]+", word))
        for word in words
        if not any(_like(word).fullmatch(figure) for figure in FIGURES)
    ]
    asked = [" ".join(re.findall(r"[^\W_]+", word)) for word in words] if unread else lacking
    told = [word for word in dict.fromkeys(asked) if len(word) > 2]
    companies = [one for one in symbols if not unread or one in unread]
    if not told or not companies:
        return None
    line = ["alphalattice", "evidence", "search", companies[0]]
    line += [part for word in told[:_PHRASES] for part in ("--phrase", word)]
    none = " or ".join(f"'{word}'" for word in lacking if word in told)
    missing = f" None is called like {none}." if none else ""
    return (
        f"`figure` holds the same {len(FIGURES)} figures for every company: {', '.join(FIGURES)}."
        f"{missing} What a company counts in its own way, such as bookings, members, stores or"
        " employees, stands in the text of its filings, and one call finds and quotes it, with or"
        f" without a price here: `{join(line, shell())}`, in the words the filing would use."
    )


def _listings_of(apart: Any, symbols: Iterable[str]) -> dict[str, str]:
    """The symbol of each listing these go by: a company in a list has another listing there than
    where it was asked about by name."""
    ids = {symbol: apart.listing_id(symbol) for symbol in symbols}
    return {name(one): symbol for symbol, one in ids.items() for name in _LISTINGS}


def _how_far_reports_reach(
    operations: QuestionHost, symbols: Sequence[str], words: Sequence[str]
) -> Iterator[str]:
    """What the figures held here of these companies cannot say, in words, whether or not anything
    was sent for: whose last report has no figure here, and why; and, where a figure a split moves
    is among the `words` asked, the day splits are known from, which is the first price's."""
    port, apart = history.store(), asked_names(operations.workspace_session.workspace)
    if port is None or not symbols:
        return
    each = _listings_of(apart, symbols)
    reach = {each[listing]: said for listing, said in standing(port, [*each]).items()}
    for symbol, said in reach.items():
        if (last := said["without_figures"]) is None:
            continue
        read = last["form"] in FORMS_READ
        code = "form_not_read" if not read else "behind" if said["newest_figure"] else "no_figure"
        slots = {"name": symbol, "newest": said["newest_figure"]} | last
        yield str(worded(f"company_reports.{code}", slots=slots))
    of_shares = not words or any(_like(one).fullmatch(each) for one in words for each in OF_SHARES)
    old = {symbol: said["first_of_shares"] for symbol, said in reach.items() if of_shares}
    if any(old.values()):
        yield from _splits_known_from({one: first for one, first in old.items() if first})


def _asks_a_total(words: Sequence[str]) -> bool:
    """Whether a statement that compares a figure with these words may ask for a whole."""
    return not words or any(_like(word).fullmatch(one) for word in words for one in _TOTALS)


def _nought_or_less(cell: Any) -> bool:
    """Whether a cell of an answer is a number of nought or less, a decimal's text included. Of
    which company or figure is not asked: a statement may give any number any name."""
    try:
        return float(str(cell)) <= 0
    except ValueError:
        return False


def _told_twice(
    operations: QuestionHost, symbols: Sequence[str], words: Sequence[str], years: Collection[int]
) -> Iterator[str]:
    """Where a figure asked has two values for one period, both of them, each with its report; and
    where no company is named, how many companies have such a figure."""
    port, apart = history.store(), asked_names(operations.workspace_session.workspace)
    asked = [
        one
        for one in FIGURES
        if one not in OF_SHARES and (not words or any(_like(word).fullmatch(one) for word in words))
    ]
    if port is None or not asked:
        return
    each = _listings_of(apart, symbols)
    found = told_twice(port, [*each], asked, years)
    if not found["periods"]:
        return
    if not symbols:
        yield str(worded("company_reports.some_told_twice", slots=found))
        return
    for one in found["shown"]:
        slots = {"name": each[one["listing"]], **{key: one[key] for key in ("start", "end")}}
        slots["figure"] = one["figure"].replace("_", " ")
        for which in ("earlier", "later"):
            slots |= {f"{which}_{key}": value for key, value in one[which].items()}
            slots[f"{which}_value"] = f"{one[which]['value']:,.0f}"
        yield str(worded("company_reports.told_twice", slots=slots))
    yield str(worded("company_reports.told_twice_why", slots={"periods": found["periods"]}))


def _splits_known_from(first_of_shares: Mapping[str, str]) -> Iterator[str]:
    """Of the companies whose first figure of shares is older than their first price, that day."""
    names = ", ".join(f"('{symbol}')" for symbol in first_of_shares if _SYMBOL.fullmatch(symbol))
    try:
        found = history.read_sql(
            statement="SELECT symbol, first_day FROM company JOIN"
            f" (VALUES {names}) asked(symbol) USING (symbol) ORDER BY ALL"
        )
    except DataError:  # another statement has the reader, or no price stands
        return
    before: dict[str, list[str]] = {}
    for symbol, day in () if found is None else found["rows"]:
        if day is not None and first_of_shares[symbol] < str(day):
            before.setdefault(str(day), []).append(symbol)
    for day, those in before.items():
        slots = {"names": ", ".join(those), "day": day}
        yield str(worded("company_reports.splits_known_from", slots=slots))


def _like(word: str) -> re.Pattern[str]:
    """The names a word of a statement stands for, as `LIKE` reads its marks."""
    marks = {"%": ".*", "_": "."}
    return re.compile("".join(marks.get(one, re.escape(one)) for one in word), re.IGNORECASE)


class _Found(NamedTuple):
    """The company one asked name is taken for, or why none is."""

    symbol: str | None
    code: str | None = None
    fits: tuple[dict[str, str | None], ...] = ()
    known: bool = True
    """Whether anything here has the name; a bare symbol only the source may have is taken so."""


_INDEX_ALIASES: Final = {
    **dict.fromkeys(
        ("s&p500", "sp500", "^gspc", "spx", "标普500", "標普500", "标准普尔500"), ("S&P 500", INDEX)
    ),
    **dict.fromkeys(
        ("nasdaq100", "nasdaq100index", "^ndx", "ndx", "纳指100", "纳斯达克100"),
        ("Nasdaq-100", "QQQ"),
    ),
    **dict.fromkeys(
        ("hangseng", "hangsengindex", "hsi", "^hsi", "恒生指数", "恆生指數"),
        (
            "Hang Seng",
            next(
                (venue.reference for venue in MARKETS.values() if venue.name["en"] == "Hong Kong"),
                None,
            ),
        ),
    ),
    **dict.fromkeys(("csi300", "沪深300", "滬深300", "000300", "000300.ss"), ("CSI 300", None)),
}
"""Index names; SPY and the Hong Kong fund are the markets' references, and the Nasdaq-100
fund is the QQQ named by the market data filing record."""


class MarketName(NamedTuple):
    """A spelling offered to price readers, together with any substitution they must tell."""

    symbol: str | None
    index: str | None = None
    code: str | None = None
    alternatives: tuple[str, ...] = ()

    def words(self, asked: str) -> str:
        """Disclose the fund or the exchange symbol used to answer the name."""
        if self.index is not None and self.symbol is not None:
            return str(
                worded("analysis.uses_index_fund", slots={"fund": self.symbol, "index": self.index})
            )
        if self.symbol is not None and self.symbol != asked:
            return str(
                worded("analysis.named_at_venue", slots={"asked": asked, "symbol": self.symbol})
            )
        return ""

    def refusal(self, asked: str) -> NotHeld:
        """Name the refusal and any supported spellings without choosing one."""
        assert self.code is not None
        return NotHeld(
            self.code,
            asked=asked,
            **({"index": self.index} if self.index is not None else {}),
            **({"fund": self.alternatives[0]} if self.index and self.alternatives else {}),
            **(
                {"nearest": list(self.alternatives)} if not self.index and self.alternatives else {}
            ),
        )


def market_name(asked: str, listed: Collection[str]) -> MarketName:
    """Read an index alias or bare exchange symbol without asking a provider to choose it."""
    name = asked.strip()
    plain = name.casefold()
    endings = (" index level", " level", "点位", "點位")
    ending = next((one for one in endings if plain.endswith(one)), "")
    exact = plain.startswith("index:") or bool(ending)
    index_name = plain.removeprefix("index:").removesuffix(ending).strip()
    key = re.sub(r"[\s-]", "", index_name)
    if re.fullmatch(r"[0-9]{6}\.sh", key):
        key = f"{key[:-3]}.ss"
    if found := _INDEX_ALIASES.get(key):
        title, fund = found
        if exact or fund is None:
            return MarketName(
                None,
                title,
                "analysis.index_level_not_held" if exact else "analysis.index_fund_not_held",
                (fund,) if fund is not None else (),
            )
        return MarketName(fund, title)
    if re.fullmatch(r"[0-9]{6}\.sh", plain):
        return MarketName(key.upper())
    if not re.fullmatch(r"[0-9]{1,6}", name):
        return MarketName(asked)
    if len(name) < 6:
        return MarketName(f"{int(name):04d}.HK")
    venues = {symbol for symbol in (f"{name}.SS", f"{name}.SZ") if symbol in listed}
    if name == "000001":
        venues.update((f"{name}.SS", f"{name}.SZ"))
    elif not venues and name.startswith("6"):
        venues.add(f"{name}.SS")
    elif not venues and name.startswith(("00", "30")):
        venues.add(f"{name}.SZ")
    if len(venues) == 1:
        return MarketName(next(iter(venues)))
    if venues:
        return MarketName(None, code="asked_names.several_fit", alternatives=tuple(sorted(venues)))
    return MarketName(asked)


def market_names(asked: Sequence[str], workspace: Path) -> dict[str, MarketName]:
    """Resolve spellings before analysis picks a venue or reads a price."""
    listed: Collection[str] = ()
    if any(re.fullmatch(r"[0-9]{6}", name.strip()) for name in asked):
        repository = market_store(MarketDataRepository(workspace))
        if repository is not None:
            listed = _members(repository)
    return {name: market_name(name, listed) for name in asked}


def shared_fund_words(spellings: Mapping[str, MarketName]) -> list[str]:
    """Name each set of requested names that uses the same fund for its prices."""
    by_fund: dict[str, list[str]] = {}
    for asked, spelling in spellings.items():
        if spelling.symbol is not None:
            by_fund.setdefault(spelling.symbol, []).append(asked)
    return [
        str(
            worded("analysis.shared_tracking_fund", slots={"names": ", ".join(names), "fund": fund})
        )
        for fund, names in by_fund.items()
        if len(names) > 1 and any(spellings[name].index is not None for name in names)
    ]


def _symbol(asked: str) -> str:
    symbol = asked.strip().upper()
    return symbol if asked_market(symbol) else symbol.replace("-", ".")


def _settled(of: Market, now: datetime) -> date:
    """The latest session whose daily bar can stand, by the market's own clock."""
    day = market_days.session_of(of, now)
    end = market_days.session_end(of, day)
    ready_at = daily_source_ready_at(end) if of.day_ends == "exchange_close" else end
    if now < ready_at:
        return market_days.session_of(of, market_days.day_starts(of, day) - timedelta(seconds=1))
    return day


def is_company(name: str) -> bool:
    """Whether a name asked can be a company's: it is not the index, a strategy, an industry or a
    file. Those words mean the same to every command, so none is ever looked for as a company."""
    asked = name.strip().casefold()
    return (
        asked not in {INDEX.casefold(), BOOK}
        and not asked.startswith((STRATEGY, SECTOR))
        and own_file(asked) is None
    )


def _several(fits: Iterable[tuple[str, str | None]]) -> _Found:
    """None is taken of the companies, each a symbol and a name, that fit one name."""
    told = tuple({"symbol": symbol, "name": name} for symbol, name in islice(fits, _FITS))
    return _Found(None, "asked_names.several_fit", told)


def asked_names(workspace: Path) -> AskedNames:
    """The workspace's prices that were asked for, the index's under the id a list's preparation
    gives it."""
    index = MarketReference.spy(asked_name_manifest(PROFILE, INDEX)).manifest
    return AskedNames(workspace, PROFILE, {INDEX: index})


class OlderPrices(NamedTuple):
    """What `price` shows of a company before its list's own first day, as a named list's filings
    brought it."""

    parts: list[tuple[str, date]]
    """The listing of each piece and the day from which a newer one stands in its place, the
    newest first."""
    days: list[date]


def older_prices(
    workspace: Path, market: MarketDataRepository, since: Mapping[str, date], through: date
) -> dict[str, OlderPrices]:
    """The older prices of companies, each by its listing in the lists here, whose own first day
    `since` gives; none of a company that has none. Whoever counts the days and whoever reads the
    prices takes both from here."""
    if not since:
        return {}
    apart, pieces = asked_names(workspace), history.older_pieces(world_reads.LATEST)
    symbols = {_symbol(one): one for one in pieces if _SYMBOL.fullmatch(_symbol(one))}
    of = {apart.listing_id(symbol): pieces[one] for symbol, one in symbols.items()}
    wanted = {one for own in since.keys() & of.keys() for held, _ in of[own] for one in held}
    days = market.raw_bar_sessions_by_listing(sorted(wanted), through=through)
    found = {}
    for own in since.keys() & of.keys():
        parts, shown = [], []
        for held, before in of[own]:
            end = min(before or since[own], since[own])
            if one := next((name for name in held if days.get(name)), None):
                mine = [day for day in days[one] if day < end]
                if mine:
                    parts.append((one, end))
                    shown = [*mine, *shown]
        if parts:
            found[own] = OlderPrices(parts, shown)
    return found


def fetched_reach_further(fetched: tuple[date, date], held: tuple[date, date]) -> bool:
    """Whether the prices that were fetched for a company are read, and not those held of it: they
    end later, or on the same day and begin earlier."""
    return fetched[1] > held[1] or (fetched[1] == held[1] and fetched[0] < held[0])


def without_a_list(workspace: Path) -> dict[str, object]:
    """What stands in a workspace that no list was chosen for, and the two ways on: another
    question about companies by name, and the first use, which chooses a list."""
    from alphalattice.interface.local_application.goals import (  # lazy: as asked
        first_use_here,
    )

    asked = asked_names(workspace)
    symbols: list[str] = []
    if (apart := asked.store()) is not None:
        with closing(apart.database.connect(read_only=True)) as store:
            found = store.execute("SELECT display_symbol FROM listing ORDER BY 1").fetchnumpy()
        symbols = [one for one in found["display_symbol"].tolist() if one != INDEX]
    held = asked.held(symbols[:TOLD])
    return {
        "status": "NO_LIST_CHOSEN",
        "detail": str(worded("workspace.no_list_chosen")),
        "companies": len(symbols),
        "asked_about": [
            {"symbol": one.symbol, **_span(one.first, one.last, one.sessions)}
            for one in held.values()
            if one.first is not None and one.last is not None
        ],
        "next_commands": {
            "ask": join([*entry(workspace), "analyze", "look", "<symbol>"], shell()),
            "first_use": first_use_here(workspace)["next_command"],
        },
    }


def _members(market: MarketDataRepository) -> Collection[str]:
    """The symbols of the workspace's list as its source names it, a company whose prices did not
    pass among them; those it admitted, where it was prepared from no such list."""
    record = market.readiness.load(_LISTS)
    document: Any = None if record is None else record.active_candidate_manifest_document
    if document is not None:
        return {str(one["symbol"]) for one in document["candidates"]}
    source = market.source_admission_manifest(market_profile_id=_LISTS)
    return () if source is None else {one.symbol for one in source.listings}


def _company(
    asked: str,
    listed: Collection[str],
    called: Callable[[], Mapping[str, str]],
    renamed: Callable[[], Mapping[str, _Now] | None],
) -> _Found:
    """The company a name is of: by its symbol, by one it had before, then by the names that
    companies are `called`. Two that fit are both told and neither is taken."""
    symbol = _symbol(asked)
    if symbol != INDEX and not is_company(asked):
        return _Found(None, "asked_names.not_a_company")
    if asked_market(symbol) is not None:
        return _Found(symbol, known=False)
    if symbol in listed or symbol in called():
        return _Found(symbol)
    if _SYMBOL.fullmatch(symbol):
        if (former := renamed()) is None:  # not looked up, so the source is not asked for it
            return _Found(None, "asked_names.lookup_busy")
        if now := former.get(symbol):
            return _Found(now[0][0]) if len(now) == 1 else _several(now)
    words = name_words(asked)
    fits = [(one, name, name_words(name)) for one, name in called().items()]
    exact = [one for one in fits if one[2] == words]
    close = exact or [one for one in fits if words and {*words} <= {*one[2]}]
    if len(close) == 1:
        return _Found(close[0][0])
    if close:
        return _several((one, name) for one, name, _ in close)
    if _SYMBOL.fullmatch(symbol):  # a fund's, or one newer than the file: the source knows
        return _Found(symbol, known=False)
    return _Found(None, NO_SUCH_COMPANY)


type _Now = list[tuple[str, str | None]]
"""The symbol today and the name of each company that had one symbol before."""


def _renamed(symbols: Collection[str]) -> dict[str, _Now] | None:
    """The companies that had one of these symbols before, by it, in one read; None where the look
    did not end, as when another statement has the reader."""
    asked = ", ".join(f"('{symbol}')" for symbol in symbols)
    try:
        found = history.read_sql(
            statement=f"SELECT former, symbol, name FROM (VALUES {asked}) asked(former) JOIN"
            " company ON list_contains(string_split(former_symbols, ', '), former) ORDER BY ALL"
        )
    except DataError as error:
        # with no price held yet, no company had another symbol here
        return {} if error.failure.code == "experience.no_market" else None
    now: dict[str, _Now] = {}
    for former, symbol, name in () if found is None else found["rows"]:
        now.setdefault(former, []).append((symbol, name))
    return now


def _called(workspace: Path, registry: SecIssuerRegistrySnapshot | None) -> dict[str, str]:
    """Each company's name by its symbol, as the SEC's file and the lists call it."""
    filed = () if registry is None else registry.entries
    return {
        one.ticker.replace("-", "."): written_name(one.legal_name) for one in filed
    } | company_names(workspace, registry)


class _Asked:
    """The companies one question names, what stands here of each, and which are owed: those no
    list has a price of and whose prices end before the last settled session."""

    def __init__(self, asked: Iterable[str], operations: QuestionHost) -> None:
        """Take each name for its company. Nothing is sent for."""
        self.operations, self.now = operations, operations.goals.clock()
        self.workspace = operations.workspace_session.workspace
        self.by_a_script = runs.asks()  # of this request; a thread that fetches has none
        self.through = latest_settled_us_session(self.now)
        self.market = market_store(MarketDataRepository(self.workspace))
        self.listed = set() if self.market is None else {*_members(self.market)}
        self._names: tuple[str | None, dict[str, str]] | None = None
        stands, names = self.listed | {INDEX}, tuple(dict.fromkeys(asked))
        self.spellings = {name: market_name(name, stands) for name in names}
        symbols = sorted(
            {
                _symbol(one.symbol)
                for one in self.spellings.values()
                if one.symbol is not None and _SYMBOL.fullmatch(_symbol(one.symbol))
            }
        )
        former = cache(partial(_renamed, symbols))  # read once, where one is nobody's today
        self.found = {
            name: _company(one.symbol, stands, self.names, former)
            if one.symbol is not None
            else _Found(
                None,
                one.code,
                tuple({"symbol": symbol, "name": None} for symbol in one.alternatives),
            )
            for name, one in self.spellings.items()
        }
        taken = dict.fromkeys(one.symbol for one in self.found.values() if one.symbol)
        self.apart = asked_names(self.workspace)
        self.ids = {one: self.apart.listing_id(one) for one in taken if one in stands}
        listings = [*self.ids.values()]
        found = {} if self.market is None else self.market.raw_bar_sessions_by_listing(listings)
        # From a list's first price of a company on, the list's are the ones served, but to a
        # question that needs more days than it has.
        held = {one: found[listing] for one, listing in self.ids.items() if found.get(listing)}
        self.short = {one for one, days in held.items() if len(days) < _LEAST_DAYS.get()}
        self.days = {one: days for one, days in held.items() if one not in self.short}
        self.joined = self._joined(held)
        """Those with days enough once their older prices here are counted."""
        self.owned = [one for one in taken if one not in self.days and one not in self.joined]
        self.markets: dict[str, Market] = {}
        self.cutoffs: dict[str, date] = {}
        self.until: dict[str, date] = {}
        """The last day each of them has a close of, by its own market."""
        for symbol in self.owned:
            of = asked_market(symbol)
            group = "" if of is None else of.id
            if of is not None:
                self.markets[symbol] = of
            if group not in self.cutoffs:
                self.cutoffs[group] = self.through if of is None else _settled(of, self.now)
            self.until[symbol] = self.cutoffs[group]
        self.owed = self.apart.owed(self.until)

    def _joined(self, held: Mapping[str, Sequence[date]]) -> dict[str, list[date]]:
        """The days of each company a list has too few of, with those its older prices add."""
        if self.market is None or not self.short:
            return {}
        store = self.apart.store()
        ids = {self.ids[one]: one for one in self.short}
        since = {listing: held[one][0] for listing, one in ids.items()}
        fetched = {} if store is None else store.listing_raw_ranges(tuple(ids))
        found = {}
        for listing, older in older_prices(self.workspace, self.market, since, date.max).items():
            whole = [*older.days, *held[ids[listing]]]
            span = whole[0], whole[-1]
            if len(whole) >= _LEAST_DAYS.get() and not (
                listing in fetched and fetched_reach_further(fetched[listing], span)
            ):
                found[ids[listing]] = whole
        return found

    @property
    def registry(self) -> SecIssuerRegistrySnapshot | None:
        """The SEC's file of companies as it stands here (`registry_held`)."""
        review = self.operations.review
        return registry_held(self.workspace, None if review is None else review.registry)

    def names(self) -> dict[str, str]:
        """Each company's name by its symbol, as the SEC's file and the lists call it, read only
        where a name asked is no list's symbol, and again once that file has come."""
        registry = self.registry
        held = None if registry is None else registry.registry_hash
        if self._names is None or self._names[0] != held:
            self._names = held, _called(self.workspace, registry)
        return self._names[1]

    def access(self) -> NetworkAccess:
        """What decides now whether this question may use the network. It names its companies, so
        asking is the yes to them for this call alone (`NetworkAccess.for_a_question`); a script's
        run and the service's own work have the workspace's setting and nothing more."""
        return _question_access(self.operations, by_a_script=self.by_a_script)

    def admitted(self, caller: OperationCaller) -> HistoricalHydrationProvider | str:
        """The source that may be asked for this question now, or why none may."""
        return _admitted(self.operations, caller, self.access)


def _admitted(
    operations: QuestionHost, caller: OperationCaller, access: Callable[[], NetworkAccess]
) -> HistoricalHydrationProvider | str:
    """The source of the lists' own prices that may be asked now, or why none may: the service's own
    run or a session that only reads asks, the source has no company's whole history, or what
    decides over the network (`access`) does not allow it. A question's own yes is to a source that
    is shipped here and needs no key (`_PUBLIC`)."""
    if reads_only(caller):
        return READS_ONLY
    workspace, update = operations.workspace_session.workspace, operations.data_update
    named = read_market_profile(PROFILE).provider
    source = market_provider(workspace, named, None if update is None else update.provider)
    if not isinstance(source, HistoricalHydrationProvider):
        return "asked_names.source_lacks_history"
    if fetches_locally(source):
        return source
    found = access()
    if not found.allowed or (found.decided_by == "ASKED" and not isinstance(source, _PUBLIC)):
        return NOT_ALLOWED
    return source


@market_snapshots.held_for_the_call()  # several reads of one store beside each other
def bring_written(
    names: Collection[str],
    operations: QuestionHost,
    caller: OperationCaller,
    *,
    through: date | None = None,
) -> dict[str, object] | None:
    """Bring the prices of the names a file wrote by hand that no list here has held, with whether
    each is a fund or a company; up to the session `through` where the file goes to work. A file is
    no question of the person's, so the workspace's own setting decides over the network.

    Returns:
        None once each stands here; else the refusal, which names those that do not.
    """
    workspace, now = operations.workspace_session.workspace, operations.goals.clock()
    market = market_store(MarketDataRepository(workspace))
    if market is None or not names:
        return None
    held = coverage.tickers(market, workspace_manifest(market))
    apart = asked_names(workspace)
    owed = [name.replace("-", ".") for name in names if name not in held]
    kinds = apart.kinds(owed)
    unsaid = [one for one in owed if kinds.get(one) is None]
    until = {} if through is None else dict.fromkeys(owed, through)
    late = [one for one in apart.owed(until) if one in kinds]
    if not unsaid and not late:
        return None
    if len(unsaid) > AT_MOST:
        return refused(_TOO_MANY)

    def admitted() -> HistoricalHydrationProvider | str:
        return _admitted(
            operations, caller, lambda: network_access(workspace, now=operations.goals.clock())
        )

    source = admitted()
    if isinstance(source, str):
        return _refused_for([*unsaid, *late], source) | {"command": fetch_command([*unsaid, *late])}
    settled = through or latest_settled_us_session(now)
    brought: dict[str, AskedName] = {}
    for symbols, whole in ((unsaid, True), (late, False)):
        if symbols:
            brought |= apart.fetch(
                symbols,
                source,
                through=settled,
                observed_at=now,
                whole=whole,
                permitted=lambda: not isinstance(admitted(), str),
            )
    lacks = [one for one, each in brought.items() if each.first is None or each.again]
    if lacks:
        each = brought[lacks[0]]
        why = _late(each) if each.again else each.failure_code or NO_PRICES
        code = why if each.cause is None else f"{why}:{each.cause}"
    elif lacks := [one for one, kind in apart.kinds(unsaid).items() if kind is None]:
        code = "asked_names.neither_fund_nor_company"
    else:
        return None
    return _refused_for(lacks, code)


def _refused_for(names: Collection[str], code: str) -> dict[str, object]:
    """A refusal that says first which names it is for."""
    return refused(code) | {
        "failure_code": code.partition(":")[0],
        "detail": f"{', '.join(names)}: {refusal_words(code)['detail']}",
    }


def _question_access(operations: QuestionHost, *, by_a_script: bool) -> NetworkAccess:
    """What decides now whether a question that names its companies may use the network."""
    workspace = operations.workspace_session.workspace
    found = network_access(workspace, now=operations.goals.clock())
    return found if by_a_script else found.for_a_question(partial(_declined, operations))


def _declined(operations: QuestionHost) -> bool:
    """Whether the person's last answer to a question about the network was a no, which stands
    until they act on it again. A no to daily updates is not one: it leaves the asking free."""
    standing = operations.goals.store.decisions.standing((PRICES_QUESTION, NETWORK_QUESTION))
    last = next(iter(standing), None)
    return last is not None and last.request.get("choice") == "decline"


class Filer(NamedTuple):
    """The one company a question names, as the SEC's file of companies has it."""

    symbol: str
    cik: str
    name: str | None


class FilesOfAQuestion:
    """The SEC's files of the one company a question names, its filings' text among them, read
    under that question's own yes (`files_of_a_question`): for this answer alone, on a budget of
    its own, and asked again before every request and before what was read is handed on. Nothing
    is recorded as agreed to."""

    def __init__(self, operations: QuestionHost, *, requests: int, size: int) -> None:
        """Open the official client.

        Raises:
            ValueError: `alternative_evidence.network_disabled` where the person's setting, their
                stop or their earlier no stands above the question.
        """
        self.operations, clock = operations, operations.goals.clock
        self.workspace = operations.workspace_session.workspace
        self._access = partial(_question_access, operations, by_a_script=runs.asks())
        self.agreed = files_permitted(self.workspace, clock())
        self._permitted = lambda: files_of_a_question(self.workspace, self._access())
        self.transport = workspace_files_transport(
            self.workspace,
            clock=clock,
            maximum_requests=requests,
            maximum_bytes=size,
            permitted=self._permitted,
        )

    def close(self) -> None:
        """Close the client."""
        self.transport.close()

    def filer(self, asked: str) -> Filer | dict[str, Any]:
        """The company `asked` is a name of, or the refusal that says why none is."""
        review, now = self.operations.review, self.operations.goals.clock()
        held = None if review is None else review.registry
        registry = registry_of(self.workspace, held, self.transport, now)
        names = cache(lambda: _called(self.workspace, registry))
        found = _company(asked, (), names, partial(_renamed, [_symbol(asked)]))
        if found.symbol is None:
            assert found.code is not None
            fits = ", ".join(f"{one['symbol']} ({one['name']})" for one in found.fits)
            said = f"{refusal_words(found.code)['detail']} {fits}".strip()
            return refused(found.code) | {"detail": said}
        if (cik := numbers(registry).get(found.symbol)) is None:
            return refused(NOT_A_FILER)
        resolved_input("companies", [asked], [found.symbol])
        return Filer(found.symbol, cik, names().get(found.symbol))

    def use(self, filer: Filer, opened: int) -> dict[str, object]:
        """`network_use` of the answer: whose yes it was read under, and what was read.

        Raises:
            ValueError: `alternative_evidence.network_disabled` where that yes no longer stands,
                so that nothing read under it is handed on.
        """
        if not self._permitted():
            raise ValueError("alternative_evidence.network_disabled")
        used = self._access().use()
        words = str(worded("asked_names.filings_read_now")).format(name=filer.symbol, count=opened)
        return {**used, "under": used["under"] if self.agreed else "ASKED", "words": words}


def reads_only(caller: OperationCaller) -> bool:
    """Whether this caller may read already-held data alone."""
    provenance = REQUEST_PROVENANCE.get()
    return caller == "SERVICE_AUTOMATION" or (provenance is not None and provenance.reads_only)


def fetch_prices(
    asked: Sequence[str], operations: QuestionHost, caller: OperationCaller = "HUMAN"
) -> dict[str, object]:
    """Bring the prices of the companies `asked` that no list has a price of up to the last settled
    session, and what each company with a price reported to the SEC; and tell what is held of each
    and what was read just now, under whose yes. Whoever may only read brings neither."""
    here = _Asked(asked, operations)
    source = here.admitted(caller) if here.owed else None
    stopped = source if isinstance(source, str) else None
    names = here.names()
    if source is not None and not isinstance(source, str):
        held = here.apart.fetch(
            here.owned,
            source,
            through=here.until,
            observed_at=here.now,
            names=names,
            permitted=lambda: not isinstance(here.admitted(caller), str),
        )
    else:
        held = here.apart.told(here.owned)
    # Turned off while the fetch went on: what came before stands, and the rest is asked for.
    if off := [one for one, each in held.items() if each.failure_code == NOT_ALLOWED]:
        stopped = NOT_ALLOWED
    waiting = off or here.owed
    wanted = waiting
    # The index stands beside every question and is no company: its filings are not looked for.
    shares = [
        Company(one, world_listing(here.ids[one]), each[0])
        for one, each in here.days.items()
        if one != INDEX
    ]
    # What the SEC knows of a company is read whether its prices pass our check or not. A symbol
    # that neither the source nor the SEC's file knows has none; with no file here, it is read.
    looked = here.registry is not None
    nobody = {one.symbol for one in here.found.values() if looked and not one.known}
    shares += [
        Company(one, asked_listing(each.listing_id), each.first)
        for one, each in held.items()
        if one != INDEX and one not in here.markets
        if each.first is not None
        or not (one in nobody and each.failure_code in {NO_PRICES, NO_SUCH_COMPANY})
    ]
    reports: Mapping[str, dict[str, object]] = {}
    agreed = files_permitted(here.workspace, here.now)
    if reads_only(caller):
        if shares:  # their reports would be sent for, also where no price is owed
            stopped = READS_ONLY
            wanted = [*dict.fromkeys([*wanted, *(one.symbol for one in shares)])]
    elif (agreed or not _PRICES_ALONE.get()) and (shares or not here.markets):
        reports = bring_reports(
            here.workspace,
            shares,
            here.registry,
            through=here.through,
            clock=operations.goals.clock,
            permitted=lambda: files_of_a_question(here.workspace, here.access()),
        )
        names = here.names()
        read = {symbol for symbol, told in reports.items() if "why" not in told}
        no_price = [one.symbol for one in shares if one.since is None and one.symbol in read]
        here.apart.enter(no_price, names)

    verified = here.listed | names.keys()
    verified.update(symbol for symbol, record in held.items() if record.sessions > 0)
    if all(here.found[name].symbol in verified for name in asked):
        resolved_input("companies", list(asked), [here.found[name].symbol for name in asked])
    through = here.through
    if len(here.cutoffs) == 1 and not here.days:
        (through,) = here.cutoffs.values()

    def tell(name: str, one: _Found) -> dict[str, Any]:
        if one.symbol is None:
            assert one.code is not None
            more: dict[str, object] = {"fits": list(one.fits)} if one.fits else {}
            if one.code == "asked_names.lookup_busy":
                more["ask_again_at"] = (here.now + _LOOKED).isoformat(timespec="seconds")
            spelling = here.spellings[name]
            if spelling.index is not None:
                more["index"] = spelling.index
            return {"asked": name, **_why(one.code), **more}
        known = {"asked": name, "symbol": one.symbol, "name": names.get(one.symbol)}
        known |= {"reports": reports[one.symbol]} if one.symbol in reports else {}
        if have := here.days.get(one.symbol):
            return {**known, "in_a_list": True, **_span(have[0], have[-1], len(have))}
        known["in_a_list"] = one.symbol in here.listed
        unpriced = known["in_a_list"] and one.symbol not in here.short
        lacks = _why("asked_names.list_lacks") if unpriced else {}
        waits = _why(stopped) if stopped is not None and one.symbol in waiting else {}
        own = held[one.symbol]
        if own.first is None and own.failure_code == NO_SUCH_COMPANY:
            return {"asked": name, **_why(NO_SUCH_COMPANY)}
        market_facts: dict[str, object] = {}
        if (of := here.markets.get(one.symbol)) is not None:
            market_facts = {
                "market": of.id,
                "currency": own.currency or of.currency,
                "quote_scale": of.quote_scale,
                "price_basis": of.sources["yfinance"].prices,
                "through": str(here.cutoffs[of.id]),
            }
            if own.last is not None:
                key = "closed_at" if of.day_ends == "exchange_close" else "ended_at"
                market_facts[key] = market_days.session_end(of, own.last).isoformat()
                # What a question sends for itself nobody reads, so it uses up no notice.
                paid = _ANY_DAY if _PRICES_ALONE.get() is None else None
                if gone := as_read(operations, [one.symbol], ranges=True, paid=paid):
                    market_facts["as_read"] = gone
        if (
            own.again
            and source is not None
            and not isinstance(source, str)
            and may_try_secondary(own, source.name)
        ):
            known["may_ask_secondary_prices"] = True
        return {**known, **lacks, **_held(own, here.now), **market_facts, **waits}

    # What stops the fetch is the answer's own refusal, with its question; it still tells each name.
    if stopped is None:
        answer: dict[str, object] = {"status": "PRICES_ASKED"}
    else:
        answer = {**refused(stopped), "command": fetch_command(wanted)}
    priced = [one for one, each in held.items() if each.fetched]
    read = [one for one, each in reports.items() if each.get("read_now")]
    if source is not None and not isinstance(source, str) and fetches_locally(source):
        priced = []  # it used no network
    if priced or read:
        used = here.access().use()
        under = "ASKED" if read and not agreed else used["under"]
        answer["network_use"] = {**used, "under": under, "words": _read_now(priced, read)}
    said = [words for name, one in here.spellings.items() if (words := one.words(name))]
    said += days_unknown(here.markets, lambda: here.now)
    if said:
        detail = " ".join([*said, str(answer.get("detail", ""))]).strip()
        answer = {
            "detail": detail,
            **{key: value for key, value in answer.items() if key != "detail"},
        }
    return answer | {
        "through": str(through),
        "companies": [tell(name, one) for name, one in here.found.items()],
        "note": "A company that is in no list here is kept because it was asked about: no list, "
        "strategy or daily update reads it, and its prices stand at its last day until it is "
        "fetched again.",
    }


def _read_now(priced: Sequence[str], reports: Sequence[str]) -> str:
    """The one line that says what was read from the network just now, and from whom."""
    said = {"asked_names.prices_read_now": priced, "asked_names.reports_read_now": reports}
    return " ".join(
        str(worded(key)).format(names=", ".join(names)) for key, names in said.items() if names
    )


def said_once(uses: Iterable[Mapping[str, Any] | None]) -> dict[str, object]:
    """`network_use` of an answer whose question sent for prices more than once, its words once."""
    found = [one for one in uses if one is not None]
    words = " ".join(dict.fromkeys(str(one["words"]) for one in found))
    return {"network_use": {**found[0], "words": words}} if found else {}


def fetch_command(symbols: Iterable[str]) -> str:
    """The command that brings these companies' prices."""
    return join(["alphalattice", "data", "fetch", *symbols], shell())


class Brought(NamedTuple):
    """What a question stands on of one company it names, once the missing prices were sent for."""

    symbol: str | None
    """Its symbol today; None where no one company fits the name."""
    listed: bool = False
    """Whether an index list here holds it."""
    apart: bool = False
    """Whether it stands on prices that were asked for, since no list here has one of it."""
    first: date | None = None
    """The first day it has a price on here; None where it has none."""
    fetched_now: bool = False
    lack: Lack | None = None
    """What is missing of it, and why: its prices, or the newest of them."""
    last: date | None = None
    """The last day with a price in the asked-name store."""
    currency: str | None = None
    secondary_allowed: bool = False
    network_use: Mapping[str, Any] | None = None
    """What its question read from the network just now, under whose yes."""
    short: bool = False
    """Whether a list here has prices of it, on fewer days than the question needs."""


def bring(
    asked: Sequence[str],
    operations: Any,
    caller: OperationCaller,
    unknown: Callable[[str], NotHeld],
    least_days: int = 0,
) -> dict[str, Brought]:
    """`_bring`, with a listed company of fewer than `least_days` sent for too."""
    token = _LEAST_DAYS.set(least_days)
    try:
        return _bring(asked, operations, caller, unknown)
    finally:
        _LEAST_DAYS.reset(token)


def _bring(
    asked: Sequence[str],
    operations: Any,
    caller: OperationCaller,
    unknown: Callable[[str], NotHeld],
) -> dict[str, Brought]:
    """Each company a question names, by the name it was asked by. The prices it lacks of those no
    list has one of are sent for by an operation of their own, as `data fetch` sends for them,
    which alone says whether they may be; a question whose companies all stand here sends nothing
    and writes nothing.

    Args:
        asked: The companies, by symbol, by a former one or by name.
        operations: The Host's operations, one of which the fetch is.
        caller: Who asks the question.
        unknown: Why a name nothing here or at the source has is refused, with the nearest.

    Raises:
        NotHeld: More than `AT_MOST` companies would have to be fetched, so none is.
    """
    here = _Asked(asked, operations)
    if (many := _companies_of(here.owed)) > AT_MOST:
        raise NotHeld(_TOO_MANY, has=many, needs=AT_MOST)
    body: Mapping[str, Any] = {}
    if here.owed:
        body = _send_for(here.owed, operations, caller, prices_alone=True)
    stopped = body.get("failure_code")
    came = {one["symbol"] for one in body.get("companies", ()) if one.get("fetched_now")}
    waiting = [one for one in here.owed if one not in came]
    again = {
        one["symbol"]: one
        for one in body.get("companies", ())
        if "symbol" in one and one.get("ask_again_at") is not None
    }
    held = here.apart.told(here.owned)
    # One that left the lists has prices in their store, before those that were asked for.
    ids = {symbol: here.apart.listing_id(symbol) for symbol in here.owned}
    stands = None if not ids else here.market
    ranges = {} if stands is None else stands.listing_raw_ranges(tuple(ids.values()))

    def lacks(
        name: str,
        code: str,
        day: date | None,
        step: str | None = None,
        check: str | None = None,
    ) -> Lack:
        words = _worded(code, check)
        return Lack(
            name,
            "prices" if day is None else "newest_prices",
            "a day with a price" if day is None else f"a price on {here.through}",
            0,
            why=code,
            detail=str(words["detail"]),
            next_step=step or str(words["next_action"]),
        )

    def one_of(name: str, one: _Found) -> Brought:
        if (symbol := one.symbol) is None:
            assert one.code is not None
            if one.code == "asked_names.no_such_company":
                return Brought(None, lack=lacking(name, unknown(name)))
            if (
                one.code == "asked_names.lookup_busy"
            ):  # who it is could not be looked up now, so nothing was sent for
                again_at = (here.now + _LOOKED).isoformat(timespec="seconds")
                return Brought(None, lack=lacks(name, one.code, None, f"ask again at {again_at}"))
            fits = tuple(str(each["symbol"]) for each in one.fits)
            return Brought(None, lack=replace(lacks(name, one.code, None), nearest=fits))
        if have := here.days.get(symbol):
            return Brought(symbol, True, first=have[0])
        if whole := here.joined.get(symbol):
            return Brought(symbol, True, True, whole[0], last=whole[-1])
        listed, own = symbol in here.listed, held[symbol]
        begun = (own.first, ranges.get(ids[symbol], (None, None))[0])
        first = min((day for day in begun if day is not None), default=None)
        code, step, check = own.failure_code, None, own.cause
        if stopped is not None and symbol in waiting:
            code, step, check = stopped, fetch_command(waiting), None
        elif symbol in again:
            code, step = again[symbol]["why"], f"ask again at {again[symbol]['ask_again_at']}"
            check = again[symbol].get("cause")
        if code is None:
            return Brought(
                symbol, listed, True, first, symbol in came, last=own.last, currency=own.currency
            )
        lack = lacks(name, code, first, step, check)
        nameless = not one.known and symbol not in here.names()
        if first is None and code in {NO_PRICES, NO_SUCH_COMPANY} and nameless:
            nobody = lacking(name, unknown(name))
            if here.registry is not None or symbol in here.markets:
                return Brought(None, lack=nobody)
            # With no file of the SEC's here, only that it has no price is known of it.
            lack = replace(lack, nearest=nobody.nearest)
        secondary_allowed = bool(again.get(symbol, {}).get("may_ask_secondary_prices"))
        return Brought(
            symbol,
            listed,
            True,
            first,
            symbol in came,
            lack,
            own.last,
            own.currency,
            secondary_allowed,
        )

    use = body.get("network_use")
    return {
        name: one_of(name, one)._replace(network_use=use, short=one.symbol in here.short)
        for name, one in here.found.items()
    }


def price_windows(
    operations: QuestionHost,
    brought: Sequence[Brought],
    *,
    caller: OperationCaller,
    since: str | None,
    say: Say,
    until: str | None = None,
    used: Callable[[Mapping[str, Any]], None],
) -> PriceWindows | None:
    """Offer only complete asked-name windows from the secondary source, which is asked under the
    same yes as the first; what was read is told to `used`."""
    provenance = REQUEST_PROVENANCE.get()
    if caller == "SERVICE_AUTOMATION" or (provenance is not None and provenance.reads_only):
        return None
    symbols = tuple(dict.fromkeys(one.symbol for one in brought if one.symbol is not None))
    if INDEX in symbols or any(one.symbol is None for one in brought):
        return None
    here = _Asked((), operations)
    through = here.through
    try:
        prices = here.apart.secondary(
            symbols, through=through, admitted=lambda: here.access().allowed
        )
    except (DataError, OSError):
        return None
    if prices:
        words = str(worded("asked_names.recent_closes_read_now"))
        used(
            {
                **here.access().use(),
                "words": words.format(names=", ".join(one.symbol for one in prices)),
            }
        )
    if not prices or len(prices) != len(symbols):
        return None
    if until is not None:
        through = validate_until(until, since, max(one.rows[-1][0] for one in prices))
    try:
        first = None if since is None else date.fromisoformat(since)
    except ValueError as error:
        raise NotHeld("analysis.day_invalid", asked=since) from error
    if first is None and until is not None:
        first = max(one.rows[0][0] for one in prices)
    sessions = exchange_sessions(first, through) if first is not None and first < through else []
    if since is None and until is not None:
        sessions = sessions[-253:]
    source = prices[0].source
    windows = {one.symbol: dict(one.rows) for one in prices}
    if len(sessions) >= 2 and all(
        all(day in window for day in sessions) for window in windows.values()
    ):
        return PriceWindows(
            tuple(
                PriceWindow(symbol, source, tuple((day, window[day]) for day in sessions))
                for symbol, window in windows.items()
            )
        )
    failure = next(one.lack for one in brought if one.lack is not None)
    error = needed(failure.name, failure, (one.lack for one in brought if one.lack is not None))
    spans = {one.symbol: _span(one.rows[0][0], one.rows[-1][0], len(one.rows)) for one in prices}
    error.said["secondary_prices"] = {"source": source, "available": spans}
    note = " ".join(
        say("fallback_available", name=symbol, first=span["first_day"], last=span["last_day"])
        for symbol, span in spans.items()
    )
    error.said["secondary_prices_note"] = note
    error.said["detail"] = f"{failure.detail} {note}"
    raise error


def market_quote(
    operations: Any,
    name: str,
    *,
    caller: OperationCaller,
    unknown: Callable[[str], NotHeld],
    since: str | None = None,
    until: str | None = None,
) -> MarketQuote | None:
    """The latest completed quote of a single asked market symbol."""
    symbol = _symbol(name)
    if (of := asked_market(symbol)) is None:
        return None
    own = bring([name], operations, caller, unknown)[name]
    if own.lack is not None:
        raise needed(name, own.lack, [own.lack])
    apart = asked_names(operations.workspace_session.workspace)
    day = own.last
    currency = own.currency or of.currency
    if day is None or currency is None or (store := apart.store()) is None:
        raise NotHeld(NO_PRICES, asked=name)
    first = through = day
    if until is not None:
        through = validate_until(until, since, day)
        first = own.first or day
        if first > through:
            raise NotHeld(NO_PRICES, asked=name)
    rows = store.raw_close_volume_observations(
        (apart.listing_id(symbol),), start=first, through=through
    )
    if not rows.num_rows or (until is None and rows.num_rows != 1):
        raise NotHeld(NO_PRICES, asked=name)
    day = rows["session_date"][-1].as_py()
    record_price_read((first, through))
    return MarketQuote(
        symbol=symbol,
        market=of.id,
        day=day,
        through=_settled(of, operations.goals.clock()) if until is None else through,
        ends_at=market_days.session_end(of, day),
        price=float(rows["close"][-1].as_py()),
        currency=currency,
        scale=of.quote_scale,
        basis=of.sources["yfinance"].prices,
        day_ends=of.day_ends,
    )


_OF_A_RANGE: Final = re.compile(r"\b(?:high|low)\b|\*", re.IGNORECASE)
"""A statement that may read a day's range."""
_OF_A_PAYMENT: Final = re.compile(r"\b(?:dividend|total_return)\b|\*", re.IGNORECASE)
"""A statement that may read a payment."""
_MAY_READ_A_CLOSE: Final = re.compile(r"\b(?:close\w*|total_return)\b|\*", re.IGNORECASE)
"""A statement that may read a day's close."""
_ANY_DAY: Final = (date.min, date.max)
_OF_A_PRICE: Final = re.compile(r"\bprice\b", re.IGNORECASE)
_OF_A_CLOSE: Final = re.compile(r"\b(?:open|high|low|close|close_as_traded)\b", re.IGNORECASE)
"""A statement that reads the prices themselves, which hold no dividend."""
_DAYS_SAID: Final = 5


def _reads_closes_alone(statement: str) -> bool:
    """Whether a statement reads prices and no payment, of a share or of nothing named, so that
    what it makes of them leaves the dividends out."""
    named = [asked_market(one) for one in symbols_named(statement)]
    pays = not named or any(of is None or of.day_ends == "exchange_close" for of in named)
    read = _OF_A_PRICE.search(statement) and _OF_A_CLOSE.search(statement)
    return bool(read and pays and not _OF_A_PAYMENT.search(statement))


def _days_shown(found: Mapping[str, Any]) -> tuple[date, date] | None:
    """The first and the last day of an answer whose rows all stand in it, each with its day."""
    if found["truncated"] or not found["rows"] or "day" not in found["columns"]:
        return None
    at = found["columns"].index("day")
    shown = sorted(str(row[at])[:10] for row in found["rows"])
    try:
        return date.fromisoformat(shown[0]), date.fromisoformat(shown[-1])
    except ValueError:  # a statement may call anything its day
        return None


def _half_days(of: Market, first: date, last: date) -> list[date]:
    """The market's sessions of these days that are shorter than its usual one, which stands
    within two weeks of any."""
    if first > last:
        return []
    clocks = [*market_days.session_clocks(of, first - timedelta(weeks=2), last)]
    usual = max((one.closes - one.opens for one in clocks), default=timedelta())
    return [one.day for one in clocks if one.day >= first and one.closes - one.opens < usual]


def half_day_closes(
    operations: QuestionHost, symbols: Iterable[str], within: tuple[date, date] = _ANY_DAY
) -> list[str]:
    """What to say of each market these names are of whose source gives a half day's close from
    before the closing auction, with the newest such days held here of those asked `within`."""
    held = asked_names(operations.workspace_session.workspace).held(symbols)
    spans: dict[str, list[date]] = {}
    for symbol, one in held.items():
        of = asked_market(symbol)
        if of and of.sources["yfinance"].half_day_before_auction and one.first and one.last:
            spans.setdefault(of.id, []).extend((one.first, one.last))
    said = []
    for one_market, ends in spans.items():
        of = MARKETS[one_market]
        days = _half_days(of, max(min(ends), within[0]), min(max(ends), within[1]))
        if days:
            more = f" (+{len(days) - _DAYS_SAID})" if len(days) > _DAYS_SAID else ""
            newest = ", ".join(map(str, days[: -_DAYS_SAID - 1 : -1])) + more
            slots = {"market": of.name[spoken()], "days": newest}
            said.append(str(worded("asked_names.half_day_closes", slots=slots)))
    return said


def as_read(
    operations: QuestionHost,
    symbols: Iterable[str],
    *,
    ranges: bool = False,
    paid: tuple[date, date] | None = None,
    closes: tuple[date, date] | None = _ANY_DAY,
) -> list[str]:
    """How these names' days here are other than their source gave them, in words: the days left
    out and why; where a day's range is read (`ranges`), how often a rate's was widened; where the
    payments of some days are (`paid`), which share one on the day of a split is per, and by what,
    one the source listed twice, and, once, those that were missing here until now; where closes
    are, of which days (`closes`), those of a half day that its exchange closed at another."""
    symbols = tuple(symbols)
    workspace = operations.workspace_session.workspace
    apart = asked_names(workspace)
    said = []
    for symbol in symbols if paid else ():
        if added := apart.payouts_added(symbol, paid):
            of = {"name": symbol, "days": ", ".join(map(str, added))}
            said.append(str(worded("asked_names.payouts_added", slots=of)))
    for symbol, first, again in payouts_listed_twice.told(workspace, symbols) if paid else ():
        if paid[0] <= again.day <= paid[1]:
            of = {"name": symbol, "amount": f"{again.amount:g}", "day": again.day, "first": first}
            said.append(str(worded("asked_names.payout_listed_twice", slots=of)))
    for symbol, found in apart.as_read(symbols).items():
        for why in dict.fromkeys(found.left_out.values()):
            days = [day.isoformat() for day, one in found.left_out.items() if one == why]
            more = f" (+{len(days) - _DAYS_SAID})" if len(days) > _DAYS_SAID else ""
            slots = {
                "name": symbol,
                "why": worded(f"asked_names.check.{why}"),
                "days": ", ".join(days[:_DAYS_SAID]) + more,
            }
            said.append(str(worded("asked_names.days_left_out", slots=slots)))
        if ranges and found.widened and (held := apart.held((symbol,)).get(symbol)):
            many = {"name": symbol, "count": len(found.widened), "held": held.sessions}
            said.append(str(worded("asked_names.range_widened", slots=many)))
        if paid and found.per_new_share:
            of = {"name": symbol, "days": ", ".join(map(str, found.per_new_share))}
            said.append(str(worded("asked_names.paid_per_new_share", slots=of)))
    return said if closes is None else [*said, *half_day_closes(operations, symbols, closes)]


def lacking(name: str, why: NotHeld) -> Lack:
    """What a question lacks of a thing it names, by the refusal of it, with the nearest names that
    stand."""
    code = str(why)
    words = refusal_words(code)
    detail, step = str(words["detail"]), str(words["next_action"])
    nearest = tuple(why.said.get("nearest", ()))
    return Lack(
        name,
        "prices",
        "a day with a price",
        0,
        why=code,
        detail=detail,
        next_step=step,
        nearest=nearest,
    )


def days_unknown(names: Iterable[str], clock: Callable[[], datetime]) -> list[str]:
    """What to say of each market these names are of whose days are not recorded as far as now. The
    clock is read where one of them is of a market a source is asked for by its own days."""
    markets = {of.id: of for name in names if (of := asked_market(_symbol(name))) is not None}
    if not markets:
        return []
    now = clock()
    return [
        str(worded("asked_names.days_not_recorded")).format(
            year=year, market=of.name[spoken()], last=market_days.session_of(of, now)
        )
        for of in markets.values()
        if (year := market_days.unrecorded(of, now)) is not None
    ]


def needed(name: str, lack: Lack, lacks: Iterable[Lack]) -> NotHeld:
    """The refusal of a question for want of a company, with all it lacks."""
    said: dict[str, Any] = {"asked": name, "lacks": [told_lack(one) for one in lacks]}
    if lack.nearest:
        said["nearest"] = list(lack.nearest)
    if lack.next_step is not None and lack.next_step.startswith("alphalattice "):
        said["command"] = lack.next_step
    return NotHeld(str(lack.why), **said)


def _span(first: date, last: date, days: int) -> dict[str, object]:
    return {"first_day": str(first), "last_day": str(last), "days_with_a_price": days}


def _why(code: str, check: str | None = None) -> dict[str, object]:
    """Why, in its own words, which name the `check` of ours that refused what came."""
    return {"why": code, "detail": _worded(code, check)["detail"]}


def _worded(code: str, check: str | None) -> dict[str, Any]:
    return refusal_words(code if check is None else f"{code}:{check}")


def _late(one: AskedName) -> str:
    """Why a source that may be asked again in a while brought nothing: that it was busy, unless a
    reason of our own is known."""
    code = one.failure_code or _SOURCE_BUSY
    return code if code.startswith("asked_names.") else _SOURCE_BUSY


def _held(one: AskedName, now: datetime) -> dict[str, object]:
    """What is held of a company in no list, and why the last ask of it brought nothing."""
    told: dict[str, object] = {}
    if one.first is not None and one.last is not None:
        told |= _span(one.first, one.last, one.sessions)
        told |= {"days_without_a_price": one.missing, "fetched_now": one.fetched}
    if one.failure_code is None:
        return told
    if one.again:
        told["ask_again_at"] = (now + _BUSY).isoformat(timespec="seconds")
        return told | {"cause": one.cause} | _why(_late(one), one.cause)
    cause = {} if one.cause is None else {"cause": one.cause}
    return told | cause | _why(one.failure_code, one.cause)


def refused_in_words(error: DataError) -> dict[str, Any]:
    """A statement's or a taken table's refusal, with its owner's words on what to change."""
    code = public_failure(error, "experience.history_unavailable")
    body = refused(code)
    if code.startswith("data_take.") or code in {
        "experience.sql_invalid",
        "experience.sql_unreadable",
        "experience.sql_off_the_surface",
        "experience.sql_refused",
        "experience.no_market",
        "experience.no_member_history",
        "experience.no_factor_values",
        "experience.sql_names_no_workspace",
        "experience.sql_busy",
        "experience.sql_too_long",
        "experience.sql_too_large",
    }:
        said = error.failure.message
        body["statement_error"] = said
        body["detail"] = f"{refusal_words(code)['detail'].rstrip('.')}: {said}."
    return body


@one_question()
def route(call: WorkspaceOperationCall[QuestionHost]) -> dict[str, object]:
    """Serve a question to the data, the prices it needs, or the list of what one may read."""
    if call.request.operation == "DATA_FETCH":
        assert call.request.companies is not None
        return fetch_prices(call.request.companies, call.operations, call.caller)
    if call.request.operation == "DATA_SHOW":
        return read_surface(call.operations)
    return read_sql(call.request, call.operations, call.caller)
