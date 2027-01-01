"""The limits the owner of the money sets on every strategy at work: what a day is held to, and
the two operations that show them and set them.

An agent may propose any limit, and may make a standing one narrower. Setting one for the first
time, making it wider, removing it and letting a strategy buy again after a fall are the person's
yes alone, to a question that says the values as they stand: where one of them moved since,
nothing is written and the person is asked again.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, date, datetime
from itertools import chain
from typing import TYPE_CHECKING, Any, Final, NamedTuple, Protocol

from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.product_host.strategies.strategy_sources import trained_sectors
from alphalattice.foundation.data_layer.history_runtime import opened_log
from alphalattice.foundation.data_layer.owner_limits import (
    LIMITS,
    Limit,
    LimitChange,
    OwnerLimits,
    change,
    exactly,
    open_again,
    opened_again,
    percent,
    standing,
)
from alphalattice.foundation.feature_engine.runtime.strategy_days import sectors_over
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.issuers import listing_issuers
from alphalattice.interface.local_application.cli_contract import REQUEST_PROVENANCE
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.questions import (
    LIMITS_QUESTION,
    OPEN_AGAIN_QUESTION,
    person_question,
)
from alphalattice.investment.portfolio_strategy_lab.application.limited_day import (
    DayRules,
    Fall,
    Settled,
    fall_now,
)

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.log import HostLog
    from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
        LineAtClose,
        PortfolioObservedSettlement,
        PortfolioUpdatePublication,
        RunningBook,
    )

    from ..composition.operation_route_families import WorkspaceOperationCall

_NOT_SET: Final = {"en": "not set", "zh-CN": "未设置"}


def limits_now() -> OwnerLimits | None:
    """What the owner has set, for a plan to bind; None where nothing is, or outside a Host."""
    opened = opened_log()
    if opened is None:
        return None
    log, workspace = opened
    limits, _ = standing(log, workspace)
    return limits or None


class Bound(NamedTuple):
    """What a plan takes of the owner's settings: its day is held to this, whatever is set or
    answered while it runs."""

    limits: OwnerLimits | None = None
    opened_again: date | None = None
    """The settled day the person last let the strategy buy again from, where its fall is
    limited."""


NOTHING_SET: Final = Bound()


def bound_now(strategy: str) -> Bound:
    """What a plan of `strategy` made now takes of the settings."""
    opened, limits = opened_log(), limits_now()
    if opened is None or limits is None or limits.deepest_fall is None:
        return Bound(limits)
    log, workspace = opened
    return Bound(limits, opened_again(log, workspace, strategy))


def moved_since(proposal: Mapping[str, Any] | None, language: str) -> str:
    """The sentence that says the owner's limits are others now than those a day's `proposal` was
    sealed under, which stands as it is; "" where they are the same, or nothing is proposed."""
    if proposal is None or opened_log() is None:
        return ""
    sealed = (proposal.get("limits") or {}).get("limits")
    bound = None if sealed is None else OwnerLimits(**sealed)
    words: str = catalog_words()["report.today.limit.moved"]["en" if language == "en" else "zh-CN"]
    return "" if bound == limits_now() else words


def day_rules(
    market: MarketDataRepository,
    bound: Bound,
    running: RunningBook,
    history: Sequence[PortfolioUpdatePublication],
    line: LineAtClose,
    day: date,
) -> DayRules | None:
    """What a strategy's `day` is held to under what its plan bound; None with no limit.

    Args:
        market: The workspace's market, which says the Sectors of the names the strategy's own
            record does not hold.
        bound: The owner's settings, as the plan has them.
        running: The strategy's book.
        history: Its publications before the day, oldest first.
        line: What it owed by the day's close, settled.
        day: The session that is decided.
    """
    limits = bound.limits
    if limits is None:
        return None
    sectors: Mapping[str, str] = {}
    if limits.largest_sector is not None:
        sectors = _sectors(market, running, day)
    issuers = (
        listing_issuers(running.ordered_listing_ids) if limits.largest_name is not None else {}
    )
    peers = Counter(issuers.values())
    return DayRules(
        limits,
        _fall(bound, history, line.events),
        sectors,
        {listing: issuer for listing, issuer in issuers.items() if peers[issuer] > 1},
    )


def _sectors(market: MarketDataRepository, running: RunningBook, day: date) -> Mapping[str, str]:
    """The Sector each name of a strategy's book was in on `day`, without those nobody knows one
    of: as the strategy's own record says it, and where that names none, or is no longer kept, as
    last said of the company."""
    workspace, listings = market.database.workspace, running.ordered_listing_ids
    said = sectors_over(workspace, listings, known_us=world_reads.LATEST).at(day)
    known = {**said, **trained_sectors(workspace, running, day)}
    return {listing: known[listing] for listing in listings if known.get(listing)}


def _fall(
    bound: Bound,
    history: Sequence[PortfolioUpdatePublication],
    events: Sequence[PortfolioObservedSettlement] = (),
) -> Fall | None:
    """The fall a strategy's book is past its limit by, on its settled days; None while it may
    buy."""
    if bound.limits is None or bound.limits.deepest_fall is None:
        return None
    settled = [
        Settled(
            event.entry.schedule.entry_session,
            event.entry.schedule.holding_end_session,
            event.net_return_5bps,
        )
        for event in chain(*(one.events for one in history), events)
        if event.net_return_5bps is not None
    ]
    decided = (one.pending_proposal for one in reversed(history))
    last = next((one for one in decided if one is not None), None)
    return fall_now(
        settled,
        opened=bound.opened_again,
        deepest=bound.limits.deepest_fall,
        before=None if last is None or last.limits is None else last.limits.fall,
    )


class _Host(Protocol):
    """What the two operations need of the Host, whose operations load this module."""

    activations: Any
    goals: Any
    dispatcher: Any
    updates: Any


def _stopped(
    host: _Host, log: HostLog, workspace: str, limits: OwnerLimits
) -> dict[str, tuple[str, Fall]]:
    """Each running strategy that buys nothing because of its fall: its name and that fall. No
    book is opened where the `limits` that stand have none on a fall."""
    if host.updates is None or host.activations is None or limits.deepest_fall is None:
        return {}
    found = {}
    for strategy in host.activations.running():
        running = host.updates.running(strategy, current=False)
        bound = Bound(limits, opened_again(log, workspace, strategy))
        fall = _fall(bound, host.updates.history(running.history_hash))
        if fall is not None:
            found[strategy] = str(getattr(running, "name", strategy)), fall
    return found


def route(call: WorkspaceOperationCall[_Host]) -> dict[str, Any]:
    """Show the limits, or set them: at once where an agent only makes one narrower, else on the
    person's yes to the question this answers with."""
    opened = opened_log()
    if opened is None:
        return refused("owner_limits.no_record")
    log, workspace = opened
    request, host = call.request, call.operations
    if request.operation == "STRATEGY_LIMITS":
        return {"status": "READ"} | _shown(host, log, workspace)
    said, again = REQUEST_PROVENANCE.get(), request.limit_opens
    changes: dict[Limit, float | None] = {
        limit: value for limit in LIMITS if (value := getattr(request, limit)) is not None
    }
    removed = request.limit_removed
    if bool(changes or removed) == (again is not None) or removed in changes:
        return refused("owner_limits.one_request")
    if removed is not None:
        changes[removed] = None
    before, _ = standing(log, workspace)
    try:
        after = before.after(changes)
    except ValueError:
        return refused("owner_limits.value")
    answers = None if said is None else said.answers
    asked = next(iter(host.goals.store.decisions.asked(answers)), None) if answers else None
    who = "workbench" if said is None or not said.relayed else str(said.vendor)
    if again is not None:
        stopped = _stopped(host, log, workspace, before).get(again)
        if stopped is None:
            return refused("owner_limits.not_stopped")
        name, fall = stopped
        terms: dict[str, Any] = {
            "strategy": again,
            "fall": fall.share,
            "since": fall.since.isoformat(),
            "through": fall.through.isoformat(),
            "limit": before.deepest_fall,
        }
        question = _open_question(name, fall, before)
        sent: dict[str, Any] = {"limit_opens": again}
    else:
        terms = {"before": asdict(before), "changes": changes}
        question = _limits_question(before, changes)
        sent = {name: getattr(request, name) for name in (*LIMITS, "limit_removed")}
    if asked is not None and asked.request.get("terms") == terms:
        shown = str(asked.request["words"])
        if again is not None:
            open_again(
                log,
                workspace,
                again,
                through=fall.through,
                fall=fall.share,
                since=fall.since,
                who=who,
                shown=shown,
            )
        else:
            change(log, workspace, changes, agreed=before, by=("person", who), shown=shown)
        return {"status": "LIMITS_SET"} | _shown(host, log, workspace)
    if again is None and after == before:
        return {"status": "UNCHANGED"} | _shown(host, log, workspace)
    if again is None and not before.loosened(changes):
        agent = None if said is None else said.vendor
        if agent is None and call.caller == "HUMAN":
            change(
                log, workspace, changes, agreed=before, by=("person", "command line"), shown=None
            )
        else:
            by = agent or "a program without a name"
            change(log, workspace, changes, agreed=before, by=("agent", by), shown=None)
        return {"status": "LIMITS_SET"} | _shown(host, log, workspace)
    kept = {name: value for name, value in sent.items() if value is not None}
    return {
        **(
            {"status": "PERSON_DECISION_REQUIRED"}
            if asked is None
            else refused("owner_limits.changed_since")
        ),
        "terms": terms,
        "person_questions": [
            question | {"terms": terms, "request": {"operation": request.operation, **kept}}
        ],
    }


def _shown(host: _Host, log: HostLog, workspace: str) -> dict[str, Any]:
    """Each limit with its last change, and the strategies that buy nothing because of one."""
    limits, changes = standing(log, workspace)
    last = {one.limit: one for one in changes}
    return {
        "limits": [
            {"limit": limit, "value": getattr(limits, limit)}
            | ({} if limit not in last else {"last_change": _told(last[limit])})
            for limit in LIMITS
        ],
        "stopped": [
            {
                "strategy": strategy,
                "name": name,
                "fall": fall.share,
                "since": fall.since.isoformat(),
                "through": fall.through.isoformat(),
                "next_requests": {
                    "open_again": {"operation": "STRATEGY_LIMITS_SET", "limit_opens": strategy}
                },
            }
            for strategy, (name, fall) in _stopped(host, log, workspace, limits).items()
        ],
    }


def _told(one: LimitChange) -> dict[str, Any]:
    return {
        "at": datetime.fromtimestamp(one.at_us / 1e6, UTC).isoformat(),
        "by": one.by,
        "who": one.who,
        "was": one.was,
    }


def _limits_question(before: OwnerLimits, changes: Mapping[Limit, float | None]) -> dict[str, Any]:
    question, catalog = person_question(LIMITS_QUESTION), catalog_words()

    def worded(language: str, asked: str) -> str:
        def value(share: float | None) -> str:
            return _NOT_SET[language] if share is None else exactly(share)

        lines = [
            catalog["owner_limits.change"][language].format(
                limit=catalog[f"owner_limits.{limit}"][language],
                value=value(share),
                was=value(getattr(before, limit)),
            )
            for limit, share in changes.items()
        ]
        last = catalog["owner_limits.how_they_hold"][language]
        return (" " if language == "en" else "").join((asked, *lines, last))

    return question | {
        "words": worded("en", question["words"]),
        "words_zh": worded("zh-CN", question["words_zh"]),
    }


def _open_question(name: str, fall: Fall, limits: OwnerLimits) -> dict[str, Any]:
    question, catalog = person_question(OPEN_AGAIN_QUESTION), catalog_words()
    assert limits.deepest_fall is not None  # a strategy stops under this limit alone
    said = {
        "name": name,
        "fall": percent(fall.share),
        "since": fall.since.isoformat(),
        "through": fall.through.isoformat(),
        "limit": exactly(limits.deepest_fall),
    }

    def worded(language: str, asked: str) -> str:
        return (" " if language == "en" else "").join(
            (asked, catalog["owner_limits.fell"][language].format(**said))
        )

    return question | {
        "words": worded("en", question["words"]),
        "words_zh": worded("zh-CN", question["words_zh"]),
    }


__all__ = ["NOTHING_SET", "Bound", "bound_now", "day_rules", "limits_now", "moved_since", "route"]
