"""How a dated book could lose, and how much: from the model of its day, the prices the workspace
holds and the record of the study it goes on from."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from itertools import pairwise
from math import ceil, sqrt
from typing import Any, Final, NamedTuple
from uuid import UUID

import numpy as np
from numpy.typing import NDArray

from alphalattice.capabilities.portfolio_backtesting.active_metrics import (
    TRADING_SESSIONS_PER_YEAR,
    beta,
)
from alphalattice.capabilities.quant.level_paths import YEAR_OF_SESSIONS
from alphalattice.capabilities.validation.screening_statistics import counted_pairwise_correlations
from alphalattice.investment.risk_research import front as risk_desk
from alphalattice.protocols.plugin_contract.readers import (
    BookDay,
    DayRanks,
    FundDays,
    NotHeld,
    PriceHistory,
    StudyRecord,
)

type Array = NDArray[np.float64]

ONE_IN_TWENTY: Final = 1.6448536269514722
"""How many of its volatilities a normal return falls below on one day in twenty."""
NORMAL_TAIL_MEAN: Final = 2.0627128075074257
"""Mean loss in a standard normal tail, scipy.stats.norm.pdf(ONE_IN_TWENTY) / 0.05."""
TAIL_SESSIONS_DIVISOR: Final = 20
TILTS: Final = {
    "momentum": "mom_252_21",
    "reversal": "rev_21",
    "volatility": "vol_252",
    "liquidity": "dollar_volume_252",
}
"""What a book is told to lean on, each by the factor that measures it."""
FALL: Final = -0.10
"""How far the index falls from a high for the stretch to be one worth telling."""
ALIKE: Final = 0.4
"""The mean correlation from which two groups of holdings are told as one. Half of all pairs of
a book lie below 0.1 and one in twenty above 0.5."""
APART: Final = 3
"""The sessions between the starts of two stretches of the year the last quarter is set beside."""
CLEAR_OF: Final = 18
"""The sessions by which such a stretch starts before or after the last quarter does, or more: one
that shares nearly all of its days shows the same change and would hide it."""
LOOKED_AT: Final = 100
"""The most holdings whose pairs are looked at for a late change, those of the largest weight."""
SAME_ROOT: Final = 0.99
"""The part of the largest eigenvalue of its group from which another belongs to it."""
COVERED: Final = (
    "volatility_per_session",
    "volatility_annualized",
    "loss_one_day_in_twenty",
    "expected_shortfall_one_day_in_twenty",
    "shared_share",
    "companies",
    "as_many_as",
    "sectors",
    "holdings",
    "groups",
    "closest",
)
"""The parts told of the holdings the day's model covers, and of no other."""
PRICED: Final = ("beside_index", "groups", "past_falls")
"""The parts told from the prices."""
YEAR: Final = YEAR_OF_SESSIONS
MONTH: Final = 21
QUARTER: Final = 63
HISTORY: Final = 2520
WHY: Final = {
    "book_risk.ranks_not_known": "The ranks of that day cannot be told: no record of the book's "
    "own holds the moment it was made at or the factors it was made with, or those factors are no "
    "longer kept here. Today's would be no answer of that day, so none are given."
}
"""What a part left out says of itself, by its reason."""


def answer(
    *,
    task_id: UUID | str,
    book_day: Callable[[UUID | str, str | None], BookDay],
    price_history: Callable[[Sequence[str], date], PriceHistory],
    day_ranks: Callable[[date, Sequence[str], int | None, str | None], DayRanks],
    study_record: Callable[[str | None], StudyRecord],
    update_publication_hash: str | None = None,
) -> dict[str, object]:
    """The book's risk on its day. A part whose reader holds nothing, or too little, is left out
    and named in `not_held` with the code that says why.

    Args:
        task_id: The dated update whose positions are weighed.
        update_publication_hash: The particular publication of that update to weigh.
        book_day: The Host's reader of that book beside its day's model.
        price_history: What a dollar in each listing came to.
        day_ranks: Where each name of the book's own list stood on each factor.
        study_record: What the study's model expected, and what came.
    """
    book = book_day(task_id, update_publication_hash)
    at = np.flatnonzero(book.weights)
    held, whole = _held(book, at), risk_desk.book_risk(book.model, book.weights)
    # every published position: those the model covers, then those it does not
    names = (*held.names, *(book.names[listing] for listing in book.uncovered))
    weights = np.r_[held.weights, np.array([*book.uncovered.values()], dtype=np.float64)]

    parts: dict[str, Callable[[], dict[str, object]]] = {
        "tilts": lambda: {
            "tilts": tilts(
                day_ranks(book.decided, book.listed, book.known_us, book.factors),
                held.listings,
                held.weights,
            ),
            **({} if book.decided == book.formation else {"tilts_as_of": book.decided.isoformat()}),
        },
        "model_record": lambda: {"model_record": model_record(study_record(book.study_task))},
    }
    said: dict[str, object] = {}
    not_held: list[dict[str, str]] = []
    try:  # one read for three parts, and one reason for all of them where it holds nothing
        prices = price_history((*held.listings, *book.uncovered), book.formation)
    except NotHeld as error:
        not_held = [{"part": part, "reason": str(error)} for part in PRICED]
        said["directions"] = {"status": "NOT_HELD", "reason": str(error)}
        said["historical_tail_loss"] = {"status": "NOT_HELD", "reason": str(error)}
    else:
        daily, known = _daily(prices.worth[-(YEAR + 1) :], weights)
        pairs = _session_pairs(prices)
        complete = known.all(axis=0, where=pairs[:, None])
        tail = _historical_tail(daily[pairs], complete, weights, names)
        said["historical_tail_loss"] = tail
        given = {"without_a_price": bare} if (bare := tail["without_a_price"]) else {}
        parts = {
            "beside_index": lambda: {"beside_index": beside_index(prices, daily) | given},
            "groups": lambda: _together(prices, held, whole.shares[at]),
            "past_falls": lambda: {"past_falls": past_falls(prices, weights, names)},
            "directions": lambda: {"directions": directions(prices, weights, names)},
        } | parts
    for part, told in parts.items():
        try:
            said |= told()
        except NotHeld as error:
            words = {"in_words": said_of} if (said_of := WHY.get(str(error))) else {}
            not_held.append({"part": part, "reason": str(error), **words})
    return {
        "status": "BOOK_RISK",
        "risk_as_of": book.formation.isoformat(),
        "positions_for": book.entry.isoformat(),
        **_of_the_covered(book),
        **_by_the_model(book, at, whole),
        **said,
        "industries_fitted_on": {
            "companies": len(book.listings),
            "both_lists": book.both_lists,
        },
        **_without_a_sector(book, held),
        "covered_weight": book.covered,
        "uncovered": [
            {"name": book.names[listing], "weight": weight}
            for listing, weight in book.uncovered.items()
        ],
        "not_held": not_held,
        "claim": "REPORT_ONLY_NEVER_USED_FOR_WEIGHTS",
    }


class Held(NamedTuple):
    """The names the model covers and the book holds, in the model's order."""

    listings: tuple[str, ...]
    names: tuple[str, ...]
    sectors: tuple[str, ...]
    weights: Array


def _held(book: BookDay, at: NDArray[np.intp]) -> Held:
    listings = tuple(book.listings[one] for one in at)
    return Held(
        listings,
        tuple(book.names[one] for one in listings),
        tuple(book.sectors[one] for one in listings),
        book.weights[at],
    )


def _of_the_covered(book: BookDay) -> dict[str, object]:
    """What is said of the figures that leave a holding out; nothing where the model covers all."""
    if not book.uncovered:
        return {}
    bare = ", ".join(f"{book.names[one]} ({part:.1%})" for one, part in book.uncovered.items())
    said = (
        f"The day's risk model covers {book.covered:.1%} of the holdings' weight. It leaves out "
        f"{bare}. The figures named in `figures` are of the covered holdings alone, so the whole "
        "book's are not known from them. The beta, the past year's losses and the past falls count "
        "every holding that has prices."
    )
    return {"covered_part": {"weight": book.covered, "figures": [*COVERED], "in_words": said}}


def _without_a_sector(book: BookDay, held: Held) -> dict[str, object]:
    """What is said where no Sector is held of some holdings; nothing where all have one."""
    bare = [name for name, sector in zip(held.names, held.sectors, strict=True) if not sector]
    if not bare:
        return {}
    grouped = sum(not book.sectors[one] for one in book.listings)
    said = (
        f"No sector is held here of {', '.join(bare)}. The risk is worked out all the same: the "
        f"{grouped} companies of the list without one count as one group that moves together, so "
        "the shares by sector and what the companies share are rougher. An update of the "
        "workspace's data asks for the sectors that are missing."
    )
    return {"without_a_sector": {"names": bare, "in_words": said}}


def _by_the_model(
    book: BookDay, held: NDArray[np.intp], whole: risk_desk.BookRisk
) -> dict[str, object]:
    session = sqrt(whole.variance)
    of = np.array([book.sectors[listing] for listing in book.listings])
    alone = np.sqrt(book.variances[held])
    order = held[np.argsort(-whole.shares[held], kind="stable")]
    sectors = sorted({of[at] for at in held}, key=lambda one: -float(whole.shares[of == one].sum()))
    return {
        "volatility_per_session": session,
        "volatility_annualized": sqrt(whole.variance * TRADING_SESSIONS_PER_YEAR),
        "loss_one_day_in_twenty": ONE_IN_TWENTY * session,
        "expected_shortfall_one_day_in_twenty": NORMAL_TAIL_MEAN * session,
        "shared_share": whole.systematic / whole.variance,
        "companies": len(held),
        "as_many_as": (float(np.abs(book.weights[held]) @ alone) / session) ** 2,
        "sectors": [
            {
                "sector": one or None,
                "weight": float(book.weights[of == one].sum()),
                "share": float(whole.shares[of == one].sum()),
            }
            for one in sectors
        ],
        "holdings": [
            {
                "listing_id": book.listings[at],
                "name": book.names[book.listings[at]],
                "sector": str(of[at]) or None,
                "weight": float(book.weights[at]),
                "share": float(whole.shares[at]),
            }
            for at in order
        ],
    }


def _last_year(prices: PriceHistory) -> slice:
    """The sessions of the last year, where there are more than a month of them."""
    if len(prices.sessions) <= MONTH:
        raise NotHeld("book_risk.prices_too_few")
    return slice(-(YEAR + 1), None)


def directions(prices: PriceHistory, weights: Array, names: Sequence[str]) -> dict[str, Any]:
    """Shares of today's weighted variance over one aligned history and its two halves."""
    wanted = weights != 0
    weights = weights[wanted]
    if prices.calendar is None:
        worth = prices.worth[-(HISTORY + 1) :, wanted]
    else:
        sessions = prices.calendar[-(HISTORY + 1) :]
        worth = np.full((len(sessions), len(weights)), np.nan)
        _, destination, source = np.intersect1d(
            sessions, np.asarray(prices.sessions, dtype="datetime64[D]"), return_indices=True
        )
        worth[destination] = prices.worth[np.ix_(source, wanted)]
    with np.errstate(divide="ignore", invalid="ignore"):
        daily = worth[1:] / worth[:-1] - 1.0
    available = np.isfinite(daily)
    missing = [
        {"name": name, "weight": float(weight)}
        for name, weight, has in zip(
            (name for name, used in zip(names, wanted, strict=True) if used),
            weights,
            np.isfinite(worth).any(axis=0),
            strict=True,
        )
        if not has
    ]
    cash = 1.0 - float(weights.sum())
    if missing:
        return {
            "status": "NOT_HELD",
            "reason": "NO_PRICES",
            "missing": missing,
            "cash_weight": cash,
        }
    complete = available.all(axis=1)
    needs, have = max(YEAR, 2 * len(weights)), int(complete.sum())
    details: dict[str, Any] = {"sessions": have, "needed": needs, "cash_weight": cash}
    if len(weights) < 2 or have < needs:
        return details | {"status": "NOT_HELD", "reason": "TOO_LITTLE_HISTORY"}
    sample = daily[complete]
    if np.count_nonzero(np.ptp(sample, axis=0)) < 2:
        return details | {"status": "NOT_HELD", "reason": "TOO_FEW_MOVING_HOLDINGS"}
    full = _direction_shares(sample, weights)
    if full is None:
        return details | {"status": "NOT_HELD", "reason": "NEAR_ZERO_VARIANCE"}
    middle = len(daily) // 2
    halves = (
        daily[:middle][complete[:middle]],
        daily[middle:][complete[middle:]],
    )
    return details | {
        "status": "HELD",
        **full,
        "before": _direction_shares(halves[0], weights) if len(halves[0]) >= needs else None,
        "after": _direction_shares(halves[1], weights) if len(halves[1]) >= needs else None,
    }


def _direction_shares(daily: Array, weights: Array) -> dict[str, float | int] | None:
    """Merge eigenvalues within 1% of a group's largest before adding its variance shares."""
    from sklearn.decomposition import PCA  # lazy: only the directions calculation

    if not np.any(np.ptp(daily, axis=0)):
        return None
    fitted = PCA(n_components=None, svd_solver="full", whiten=False, copy=True).fit(daily)
    roots = fitted.explained_variance_
    variance = roots * np.square(fitted.components_ @ weights)
    total = float(variance.sum())
    if total <= np.finfo(np.float64).eps * float(roots[0]) * float(weights @ weights):
        return None
    starts = [0]
    for index in range(1, len(roots)):
        if roots[index] < SAME_ROOT * roots[starts[-1]]:
            starts.append(index)
    shares = np.add.reduceat(variance, starts) / total
    return {
        "effective_directions": float(1.0 / (shares @ shares)),
        "largest_share": float(shares.max()),
        "weighted_daily_variance": total,
        "sessions": len(daily),
    }


def beside_index(prices: PriceHistory, ours: Array) -> dict[str, object]:
    """How the holdings moved beside the index over the last year, from each session both have to
    the next, and how far the index swung over its own sessions of that year.

    Args:
        prices: What a dollar in each listing, and in the index, came to.
        ours: The holdings' return in each session of the last year.
    """
    if not np.isfinite(prices.index).any():
        raise NotHeld("book_risk.index_prices_not_held")
    year = _last_year(prices)
    sessions, held = prices.sessions[year], prices.index[year]
    shared = np.flatnonzero(np.isfinite(held))
    spans = list(pairwise(shared.tolist()))
    index = np.array([held[end] / held[start] - 1.0 for start, end in spans])
    own = np.array(
        [
            # a session the index's exchange was closed on goes with the next both have
            ours[start] if end == start + 1 else np.prod(1.0 + ours[start:end]) - 1.0
            for start, end in spans
        ]
    )
    both = np.isfinite(own)
    moved = beta(own[both], index[both]) if both.sum() > MONTH else None
    if moved is None:
        raise NotHeld("book_risk.prices_too_few")
    fund = _fund_of(prices)
    alone = fund.worth[[day >= sessions[0] for day in fund.sessions]]
    swings = alone[1:] / alone[:-1] - 1.0
    return {
        "since": sessions[shared[0]].isoformat(),
        "through": sessions[shared[-1]].isoformat(),
        "beta": moved,
        "index_volatility_annualized": float(
            np.std(swings[np.isfinite(swings)], ddof=1) * sqrt(TRADING_SESSIONS_PER_YEAR)
        ),
    }


def _fund_of(prices: PriceHistory) -> FundDays:
    """The index on its own exchange's sessions; on those of the listings where nothing says which
    its own are."""
    return FundDays(prices.sessions, prices.index) if prices.fund is None else prices.fund


def _together(prices: PriceHistory, held: Held, shares: Array) -> dict[str, object]:
    worth = prices.worth[_last_year(prices)][:, : len(held.listings)]
    known, tie = _ties(worth)
    return {
        "groups": groups(known, tie, held, shares),
        "closest": _closest(known, tie, held.names),
        **_without_a_group(worth, known, tie, held),
        **_over_fewer(worth, known, held),
        **together_lately(worth, held, known, tie),
    }


def _over_fewer(worth: Array, known: NDArray[np.intp], held: Held) -> dict[str, dict[str, object]]:
    """The holdings compared over fewer sessions than the others; nothing where none was."""
    had = np.isfinite(_came(worth)).sum(axis=0)
    rows = [
        {"name": held.names[at], "weight": float(held.weights[at]), "sessions": int(had[at])}
        for at in known
        if had[at] < len(worth) - 1
    ]
    if not rows:
        return {}
    named = ", ".join(f"{one['name']} ({one['sessions']} sessions)" for one in rows)
    said = (
        f"{named}: compared with each other holding over the sessions both have a price for, "
        f"fewer than the last {len(worth) - 1}."
    )
    return {"over_fewer_sessions": {"names": rows, "in_words": said}}


def _risen(stretch: Array, year: Array) -> tuple[Array, Array]:
    """How many standard errors each pair's correlation over a stretch lies above the year's, above
    the diagonal; 0 where it is under `ALIKE`, or not known of half of the stretch and the year.
    Beside it the correlation over the stretch."""
    now, shared = counted_pairwise_correlations(stretch)
    fisher = [np.arctanh(np.clip(one, -0.999, 0.999)) for one in (now, year)]
    gap = (fisher[0] - fisher[1]) * np.sqrt(np.maximum(shared - 3, 0))
    told = (gap > 0) & (now >= ALIKE) & (shared >= len(stretch) / 2)
    return np.triu(np.where(told, gap, 0.0), 1), now


def together_lately(
    worth: Array, held: Held, known: NDArray[np.intp], tie: Array, most: int = 10
) -> dict[str, dict[str, object]]:
    """The pairs that move together more of late than over the year. Nothing where no pair does, or
    where less than two quarters are held.

    A pair is told where its correlation of the last quarter lies more standard errors above the
    year's than that of any pair did in other stretches of a quarter's length: one from every
    `APART` sessions of the same year, its end joined to its start, but none that begins within
    `CLEAR_OF` of the last quarter. So the mark rises with the number of pairs, and with what the
    book's own days bring.

    Args:
        worth: What a dollar in each holding came to, over the last year.
        held: The holdings.
        known: Which holdings have a price at half of the year's sessions or more.
        tie: The year's correlation of each of those with each other.
        most: How many pairs are named, those of the largest weight first.
    """
    if len(worth) <= 2 * QUARTER:
        return {}
    if len(known) < 2:
        return {}
    looked = np.sort(np.argsort(-held.weights[known], kind="stable")[:LOOKED_AT])
    both, at = known[looked], np.ix_(looked, looked)
    came = _came(worth)[:, both]
    year, begun = tie[at], len(came) - QUARTER
    others = [
        _risen(np.take(came, range(start, start + QUARTER), axis=0, mode="wrap"), year)[0].max()
        for start in range(0, len(came), APART)
        if min((start - begun) % len(came), (begun - start) % len(came)) >= CLEAR_OF
    ]
    risen, last = _risen(came[begun:], year)
    pairs = sorted(
        zip(*np.nonzero(risen > max(others)), strict=True),
        key=lambda pair: -float(held.weights[both[list(pair)]].sum()),
    )
    if not pairs:
        return {}
    rows = [
        {
            "names": [held.names[both[one]], held.names[both[other]]],
            "last_quarter": float(last[one, other]),
            "year": float(year[one, other]),
        }
        for one, other in pairs[:most]
    ]
    said = "; ".join(
        f"{' with '.join(row['names'])}, {row['last_quarter']:.2f} over the last {QUARTER} "
        f"sessions and {row['year']:.2f} over the last {len(worth) - 1}"
        for row in rows
    )
    count = (
        "1 pair of holdings moves" if len(pairs) == 1 else f"{len(pairs)} pairs of holdings move"
    )
    return {
        "together_lately": {
            "pairs": rows,
            "count": len(pairs),
            "in_words": f"{count} together more of late: further above the year's correlation, in "
            f"standard errors, than any pair in {len(others)} other stretches of {QUARTER} "
            f"sessions taken from the year. Correlation: {said}.",
        }
    }


def _without_a_group(
    worth: Array, known: NDArray[np.intp], tie: Array, held: Held
) -> dict[str, dict[str, object]]:
    """The holdings that were compared with no other, and why; nothing where all were, or where one
    is all there is."""
    left = sorted(set(range(len(held.names))) - set(known.tolist()))
    alone = known[np.isfinite(tie).sum(axis=1) < 2].tolist() if len(held.names) > 1 else []
    if not left and not alone:
        return {}
    rows = [
        {
            "name": held.names[at],
            "weight": float(held.weights[at]),
            "sessions_without_a_price": int((~np.isfinite(worth[:, at])).sum()),
        }
        for at in sorted([*left, *alone])
    ]
    year = f"half of the last {len(worth) - 1} sessions"
    reasons = (
        (left, f"fewer than {year} have a price, or the price never changed"),
        (alone, f"it shares with none of them returns on {year} that vary enough to tell"),
    )
    said = " ".join(
        f"{', '.join(f'{held.names[at]} ({held.weights[at]:.1%})' for at in some)}: compared with "
        f"no other holding, because {why}."
        for some, why in reasons
        if some
    )
    said += " Whether it moves with another holding is not known from `groups` or `closest`."
    return {"without_a_group": {"names": rows, "in_words": said}}


def _came(worth: Array) -> Array:
    """Each session's return; NaN without a price at both its ends."""
    return np.asarray(worth[1:] / worth[:-1] - 1.0)


def _ties(worth: Array) -> tuple[NDArray[np.intp], Array]:
    """The columns with a return in half of the sessions or more that moved at all, and the
    correlation of each of them with each other over the sessions both have; not known (NaN) for a
    pair that shares less than half of the sessions."""
    came = _came(worth)
    had, least = np.isfinite(came), len(came) / 2
    flat = np.array(
        [not had[:, at].any() or np.ptp(came[had[:, at], at]) == 0 for at in range(had.shape[1])]
    )
    known = np.flatnonzero((had.sum(axis=0) >= least) & ~flat)
    tie, shared = counted_pairwise_correlations(came[:, known])
    return known, np.where(shared >= least, tie, np.nan)


def _closest(
    known: NDArray[np.intp], tie: Array, names: Sequence[str], few: int = 3
) -> dict[str, dict[str, float]]:
    """The few names each one moved closest with, each with its correlation, where that is known."""
    told = {}
    for row, at in enumerate(known):
        held = [other for other in np.flatnonzero(np.isfinite(tie[row])) if other != row]
        near = sorted(held, key=lambda other: -tie[row, other])[:few]
        told[names[at]] = {names[known[other]]: round(float(tie[row, other]), 3) for other in near}
    return told


def groups(known: NDArray[np.intp], tie: Array, held: Held, shares: Array) -> list[dict[str, Any]]:
    """The holdings that moved together over a year, the largest share of risk first.

    Starting from each name alone, the two groups whose names move most alike, by the mean of
    their correlations, become one while that mean is `ALIKE` or more; a pair whose own is not known
    counts as 0 there, and in no mean that is told. A name with a price at fewer than half of the
    sessions, and one that moved with no other, is in none.

    Args:
        known: Which holdings have a price at half of the sessions or more.
        tie: The correlation of each of those with each other.
        held: The holdings.
        shares: Each holding's part of the book's risk.
    """
    members, size = [[at] for at in range(len(known))], np.ones(len(known))
    between = np.nan_to_num(tie)
    np.fill_diagonal(between, -np.inf)
    while len(members) > 1:
        mean = between / np.multiply.outer(size, size)
        one, other = sorted(np.unravel_index(int(np.argmax(mean)), mean.shape))
        if mean[one, other] < ALIKE:
            break
        members[one] += members.pop(int(other))
        size[one] += size[other]
        between[one] += between[other]
        between[:, one] = between[one]
        between[one, one] = -np.inf
        size = np.delete(size, other)
        between = np.delete(np.delete(between, other, axis=0), other, axis=1)
    told: list[dict[str, Any]] = []
    for group in members:
        if (many := len(group)) < 2:
            continue
        own, inner = known[group], tie[np.ix_(group, group)]
        own = own[np.argsort(-held.weights[own], kind="stable")]
        inside: dict[str, float] = {}
        for at in own:
            inside[held.sectors[at]] = inside.get(held.sectors[at], 0.0) + float(held.weights[at])
        told.append(
            {
                "names": [held.names[at] for at in own],
                "sectors": dict(sorted(inside.items(), key=lambda one: -one[1])),
                "weight": float(held.weights[own].sum()),
                "share": float(shares[own].sum()),
                "moves_alike": float((np.nansum(inner) - many) / (np.isfinite(inner).sum() - many)),
            }
        )
    return sorted(told, key=lambda one: -one["share"])


def _daily(worth: Array, weights: Array) -> tuple[Array, NDArray[np.bool_]]:
    """Each session's return of these weights, the rest in cash. A name without a price at both
    ends came to what the others did on average; NaN on a session none has."""
    came = worth[1:] / worth[:-1] - 1.0
    known = np.isfinite(came)
    priced = known @ weights
    ours = np.where(known, came, 0.0) @ weights * weights.sum()
    daily = np.divide(ours, priced, out=np.full(len(came), np.nan), where=priced > 0)
    return daily, known


def _session_pairs(prices: PriceHistory) -> NDArray[np.bool_]:
    """Select adjacent exchange sessions within the last year's calendar window."""
    sessions = prices.sessions[-(YEAR + 1) :]
    if prices.calendar is None or not len(prices.calendar):
        return np.zeros(max(0, len(sessions) - 1), dtype=np.bool_)
    calendar = prices.calendar[-(YEAR + 1) :]
    days = np.asarray(sessions, dtype="datetime64[D]")
    at = np.searchsorted(calendar, days)
    on_calendar = (at < len(calendar)) & (calendar[np.minimum(at, len(calendar) - 1)] == days)
    return on_calendar[:-1] & on_calendar[1:] & (np.diff(at) == 1)


def _historical_tail(
    daily: Array, complete: NDArray[np.bool_], weights: Array, names: Sequence[str]
) -> dict[str, object]:
    """Losses from the current holdings replayed over the available past sessions."""
    unpriced = [
        {"name": name, "weight": float(weight)}
        for name, weight, known in zip(names, weights, complete, strict=True)
        if not known and weight
    ]
    returns = daily[np.isfinite(daily)]
    if not len(returns):
        return {
            "status": "NOT_HELD",
            "reason": "book_risk.prices_too_few",
            "without_a_price": unpriced,
        }

    # At an exact boundary, VaR is the next smaller loss. ES takes only the
    # worst twentieth of the sample, including any fractional boundary day.
    mass = len(returns) / TAIL_SESSIONS_DIVISOR
    whole = int(mass)
    returns.partition(whole)
    edge = returns[whole]
    mean_loss = -(returns[:whole].sum() + (mass - whole) * edge) / mass
    return {
        "status": "ESTIMATED",
        "basis": "CURRENT_WEIGHTS_ON_PAST_RETURNS",
        "sessions": len(returns),
        "tail_sessions": ceil(mass),
        "loss_one_day_in_twenty": -float(edge),
        "expected_shortfall_one_day_in_twenty": float(mean_loss),
        "without_a_price": unpriced,
    }


def past_falls(
    prices: PriceHistory, weights: Array, names: Sequence[str]
) -> list[dict[str, object]]:
    """Today's holdings bought at the start of each bad stretch and held to its end, oldest first:
    each fall of the index from a high by a tenth or more, and the holdings' own worst month of
    the last year, which stands for a fall it shares days with. A fall is the index's own, by its
    own exchange's sessions; it is told beside the holdings from the last session both had by its
    high to the last by its low, and by its own days (`index_fall`) where those are others. The
    path of each stands on the days of its own exchange.

    Args:
        prices: What a dollar in each listing, and in the index, came to.
        weights: The holdings' weights, one for each of its columns; what is left of one is cash.
        names: Their names, in the same order.
    """
    fund, own, alone = _fund_of(prices), {}, []
    had = np.flatnonzero(np.isfinite(fund.worth))
    shared = np.flatnonzero(np.isfinite(prices.index))
    both = [prices.sessions[at] for at in shared]
    spans = []
    for high, low in _falls(fund.worth[had]):
        began, ended = (fund.sessions[had[at]] for at in (high, low))
        start, end = (bisect_right(both, day) - 1 for day in (began, ended))
        if end == start:  # the holdings' exchange was closed from its high through its low
            end += 1
        if start < 0:
            continue
        if end == len(both):  # nor has it opened since: the fall is the index's, beside no book
            alone.append(_alone(fund, int(had[high]), int(had[low])))
            continue
        spans.append((int(shared[start]), int(shared[end]), "INDEX_FALL"))
        own[spans[-1]] = _alone(fund, int(had[high]), int(had[low]))
    first = max(0, len(prices.sessions) - YEAR)
    month = [
        _held_through(prices.worth, weights, at, at + MONTH)[0]
        for at in range(first, len(prices.sessions) - MONTH)
    ]
    if month and np.isfinite(month).any():
        start = first + int(np.nanargmin(month))
        spans = [each for each in spans if each[1] < start or each[0] > start + MONTH]
        spans.append((start, start + MONTH, "WORST_MONTH_OF_THE_YEAR"))
    told = []
    for start, end, kind in sorted(spans):
        ours, priced = _held_through(prices.worth, weights, start, end)
        over = _shared_ends(prices, fund, start, end)
        if np.isfinite(ours):
            days, fell = (prices.sessions[start], prices.sessions[end]), own.get((start, end, kind))
            index = None if over is None else prices.index[over[1]] / prices.index[over[0]] - 1.0
            path = _path(prices, weights, start, end)
            if fell is not None:
                path = _each_on_its_days(path, fell["path"])
            elif over is not None:
                path = _each_on_its_days(path, _index_path(fund, prices.sessions[over[0]], days[1]))
            told.append(
                {
                    "kind": kind,
                    "from": days[0].isoformat(),
                    "to": days[1].isoformat(),
                    "book": ours,
                    "index": None if index is None else float(index),
                    **_over(prices, over, (start, end)),
                    **(
                        {}
                        if fell is None
                        or (fell["from"], fell["to"]) == (*map(date.isoformat, days),)
                        else {
                            "index_fall": {
                                "from": fell["from"],
                                "to": fell["to"],
                                "came": fell["index"],
                            }
                        }
                    ),
                    "path": path,
                    "without_a_price": [
                        {"name": name, "weight": float(weight)}
                        for name, weight, has in zip(names, weights, priced, strict=True)
                        if not has
                    ],
                }
            )
    return told + alone


def _each_on_its_days(ours: Mapping[str, Any], index: Mapping[str, Any]) -> dict[str, object]:
    """The holdings and the index, each on the days of its own exchange, from its first."""
    lines = {
        "book": dict(zip(ours["sessions"], ours["book"], strict=True)),
        "index": dict(zip(index["sessions"], index["index"], strict=True)),
    }
    days = sorted({*lines["book"], *lines["index"]})
    return {"sessions": days, **{name: [*map(line.get, days)] for name, line in lines.items()}}


def _alone(fund: FundDays, high: int, low: int) -> dict[str, Any]:
    """A fall of the index on the days of its own exchange, beside no book."""
    began, ended = fund.sessions[high], fund.sessions[low]
    return {
        "kind": "INDEX_FALL",
        "from": began.isoformat(),
        "to": ended.isoformat(),
        "book": None,
        "index": float(fund.worth[low] / fund.worth[high] - 1.0),
        "path": _index_path(fund, began, ended),
        "without_a_price": [],
    }


def _index_path(fund: FundDays, began: date, ended: date) -> dict[str, list[Any] | None]:
    """What the index had come to by each session of a stretch that it has a price on, from the
    first; it says nothing of a day its own exchange was closed."""
    at = [
        row
        for row in np.flatnonzero(np.isfinite(fund.worth))
        if began <= fund.sessions[row] <= ended
    ]
    return {
        "sessions": [fund.sessions[row].isoformat() for row in at],
        "book": None,
        "index": (fund.worth[at] / fund.worth[at[0]] - 1.0).round(5).tolist(),
    }


def _held_through(
    worth: Array, weights: Array, start: int, end: int
) -> tuple[float, NDArray[np.bool_]]:
    """What the book came to, and which names have a price at both ends. The others are given what
    these came to on average, and the book's cash nothing."""
    came = worth[end] / worth[start] - 1.0
    known = np.isfinite(came)
    share = float(weights[known].sum())
    ours = float(came[known] @ weights[known]) / share * float(weights.sum()) if share else np.nan
    return ours, known


def _shared_ends(
    prices: PriceHistory, fund: FundDays, start: int, end: int
) -> tuple[int, int] | None:
    """The last session by each end of a stretch that the index has a price on too; None where
    there is none, where both are one, and where a session of its own exchange since then is
    without a price: a price that is missing is no closed exchange."""
    found = []
    for row in (start, end):
        had = np.flatnonzero(np.isfinite(prices.index[: row + 1]))
        if not len(had):
            return None
        last, day = prices.sessions[had[-1]], prices.sessions[row]
        since = [last < one <= day for one in fund.sessions]
        if not np.isfinite(fund.worth[since]).all():
            return None
        found.append(int(had[-1]))
    return (found[0], found[1]) if found[0] < found[1] else None


def _over(
    prices: PriceHistory, over: tuple[int, int] | None, asked: tuple[int, int]
) -> dict[str, object]:
    """From when to when the index is told, where those are not the stretch's own days."""
    if over is None or over == asked:
        return {}
    began, ended = (prices.sessions[at].isoformat() for at in over)
    return {"index_over": {"from": began, "to": ended}}


def _last_known(worth: Array) -> Array:
    """Each column with a session it has no price on given its last one; NaN before its first."""
    rows = np.where(np.isfinite(worth), np.arange(len(worth))[:, None], 0)
    return np.take_along_axis(worth, np.maximum.accumulate(rows, axis=0), axis=0)


def _path(prices: PriceHistory, weights: Array, start: int, end: int) -> dict[str, Any]:
    """What the same names had come to by each session of a stretch. A session a name has no price
    on keeps its last one; None for the index, whose days are its own (`_index_path`)."""
    span = slice(start, end + 1)
    known = np.isfinite(prices.worth[start]) & np.isfinite(prices.worth[end])
    worth, held = prices.worth[span][:, known], weights[known]
    whole = _last_known(worth)
    ours = (whole / whole[0] - 1.0) @ held / held.sum() * weights.sum()
    return {
        "sessions": [day.isoformat() for day in prices.sessions[span]],
        "book": ours.round(5).tolist(),
        "index": None,
    }


def _falls(index: Array) -> list[tuple[int, int]]:
    """The high and the low of each fall by `FALL` or more, a fall ending where a high is met
    again."""
    found, high, low = [], 0, 0
    for at in range(1, len(index) + 1):
        if at == len(index) or index[at] >= index[high]:
            if index[low] / index[high] - 1.0 <= FALL:
                found.append((high, low))
            high = low = at
        elif index[at] < index[low]:
            low = at
    return found


def tilts(day: DayRanks, listings: Sequence[str], weights: Array) -> list[dict[str, Any]]:
    """The book's mean rank on each measure beside the list's plain mean, a rank being a name's
    place from 0 to 1 inside its own Sector."""
    place = {listing: at for at, listing in enumerate(day.listings)}
    rows = np.array([place.get(listing, -1) for listing in listings])
    told = []
    for measure, factor in TILTS.items():
        if factor not in day.factors:
            continue
        ranks = day.ranks[:, day.factors.index(factor)]
        own = np.where(rows >= 0, ranks[rows], np.nan)
        known = np.isfinite(own)
        if share := float(weights[known].sum()):
            told.append(
                {
                    "measure": measure,
                    "factor": factor,
                    "book": float(own[known] @ weights[known]) / share,
                    "list": float(np.nanmean(ranks)),
                }
            )
    return told


def model_record(record: StudyRecord) -> dict[str, object]:
    """What the model expected of the study's own book against what came, over its last 60 and
    250 sessions, and each session of the shorter one: what it came to, and the loss the model gave
    one day in twenty to pass."""
    line = -ONE_IN_TWENTY * record.expected
    beyond = record.came < line
    last = slice(-60, None)
    return {
        "through": record.sessions[-1].isoformat(),
        "spans": [
            {
                "sessions": len(record.came[-many:]),
                "expected_volatility_annualized": float(
                    np.sqrt(np.mean(record.expected[-many:] ** 2) * TRADING_SESSIONS_PER_YEAR)
                ),
                "came_volatility_annualized": float(
                    np.std(record.came[-many:], ddof=1) * sqrt(TRADING_SESSIONS_PER_YEAR)
                ),
                "days_beyond_the_loss": int(beyond[-many:].sum()),
                "days_beyond_expected": len(record.came[-many:]) / 20,
            }
            for many in (60, 250)
        ],
        "days": {
            "sessions": [day.isoformat() for day in record.sessions[last]],
            "came": record.came[last].round(5).tolist(),
            "loss_line": line[last].round(5).tolist(),
        },
    }
