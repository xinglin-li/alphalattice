"""What each committee member is given to judge a date's positions.

Its questions and the floor's facts, each sealed at the floor's open with the record it reads
and the reference it reads against, and a named absence where no record holds one (PENDING
for live data, UNAVAILABLE otherwise). The floor's admission of messages is `committee`'s;
this composes the material only, by reading the sealed records and taking differences.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from typing import Any, Final

import numpy as np

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.protocols.actor_execution.bundles import moment_text as when
from alphalattice.protocols.research_authoring.contracts import AuthoringError

AGENDA_LIMIT: Final = 12
AGENDA_RANKING: Final = "Affected holding weight, then adverse count, then original alias."


def holdings(readback: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The date's held and exited names by weight (H1 the largest).

    Each carries its component scores at formation from the publication's sealed input.
    """
    from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
        PortfolioUpdatePublication as Publication,
    )
    from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
        portfolio_update_positions,
    )

    value = Publication.model_validate(readback["publication"])
    history = tuple(Publication.model_validate(v) for v in readback.get("history", []))
    positions = portfolio_update_positions(value, history)
    previous = positions.preceding or positions.weights
    components = _parts(getattr(value.pending_proposal, "input", None))
    names = [f"C{n}" for n in range(1, len(components) + 1)]  # a component's floor alias
    scores: dict[str, dict[str, float]] = {}
    for name, component in zip(names, components, strict=False):
        for listing, score in _scores(component).items():
            scores.setdefault(listing, {})[str(name)] = score
    rows = [
        {
            "listing_id": listing,
            "name": label,
            "weight": weight,
            "change": weight - previous[i],
            "scores": scores.get(listing, {}),
        }
        for i, ((listing, label), weight) in enumerate(
            zip(readback["listing_labels"].items(), positions.weights, strict=True)
        )
        if weight > 0 or previous[i] > 0
    ]
    rows.sort(key=lambda r: (-r["weight"], -abs(r["change"]), r["name"]))
    return [{"alias": f"H{n}", **row} for n, row in enumerate(rows, 1)]


def agenda(
    points: Sequence[Mapping[str, Any]], held: Sequence[Mapping[str, Any]], limit: int
) -> dict[str, Any]:
    """A bounded, identity-bearing agenda; a small floor keeps its original record exactly."""
    if len(points) <= limit:
        return {}
    weights = {h["alias"]: h["weight"] for h in held}
    ranked = sorted(
        points,
        key=lambda p: (
            -sum(weights.get(a, 0) for a in p["targets"])
            if p["targets"]
            else -sum(weights.values()),
            -p.get("words", {}).get("n", 0),
            int(p["alias"][1:]),
        ),
    )
    policy = {
        "rule_version": 1,
        "limit": limit,
        "rank_keys": (
            ("affected_holding_weight", "desc"),
            ("adverse_count", "desc"),
            ("original_alias_number", "asc"),
        ),
    }
    return {
        "agenda": {
            **policy,
            "ranking": AGENDA_RANKING,
            "rule_hash": canonical_hash(policy),
            "aliases": [p["alias"] for p in ranked[:limit]],
            "below": [p["alias"] for p in ranked[limit:]],
        }
    }


QUESTIONS: Final = {
    "PM": {
        "PM.change": "What changed, and what did it cost?",
        "PM.envelope": "Is the book inside its research envelope?",
        "PM.feasibility": "Can it be carried out?",
        "PM.synthesis": "What does the committee hand on?",
    },
    "ALPHA": {
        "ALPHA.clean": "Is the signal clean?",
        "ALPHA.held": "Why is each name held?",
        "ALPHA.cost": "Was today's change worth its cost?",
        "ALPHA.bet": "Is it one bet?",
        "ALPHA.strength": "How strong is today's signal?",
    },
    "RISK": {
        "RISK.volatility": "How volatile is the book against its own history?",
        "RISK.decomposition": "Where does its risk come from?",
        "RISK.concentration": "Is it concentrated beyond its caps?",
        "RISK.correlation": "Do its names move together?",
        "RISK.liquidity": "Can it be traded at its size?",
        "RISK.reliability": "Can the risk read be trusted?",
    },
    "CRO": {
        "CRO.evidence": "What is wrong with the names held?",
        "CRO.coverage": "What did the review not see?",
        "CRO.process": "Did the update run by its declared method?",
        "CRO.rules": "Are the positions within the declared rules?",
        "CRO.dissents": "What stands against the book, and what goes to the person?",
    },
}
"""Each member's questions; the floor answers every one with a fact or a named absence."""

_ASKED: Final = {q: words for qs in QUESTIONS.values() for q, words in qs.items()}

_ABSENT: Final = (
    ("PM.envelope", "PENDING", "the replay baseline and live against expected need live sessions."),
    ("ALPHA.clean", "UNAVAILABLE", "data decisions on held names need the data platform's join."),
    ("ALPHA.bet", "UNAVAILABLE", "sector and style concentration are in no record yet."),
    (
        "ALPHA.strength",
        "UNAVAILABLE",
        "score dispersion needs raw pre-rank scores; hit rate pending.",
    ),
    (
        "RISK.volatility",
        "UNAVAILABLE",
        "volatility history needs the date's Risk kept each session.",
    ),
    ("RISK.correlation", "UNAVAILABLE", "pairwise correlation and clusters are in no record."),
    ("RISK.liquidity", "UNAVAILABLE", "position against ADV needs a declared capital."),
    ("CRO.process", "UNAVAILABLE", "repairs and data decisions need the data platform's join."),
)
"""What no record holds yet, said as a fact: PENDING for live data, UNAVAILABLE otherwise."""

_WORDS: Final = {
    "PENDING": "pending",
    "UNAVAILABLE": "not available",
    "EVALUATED": "evaluated",
    "NOT_EVALUATED": "not evaluated",
    "NOT_EVALUATED_FOR_THIS_PROPOSAL": "not evaluated for this proposal",
    "REVIEWED": "reviewed",
    "NOT_REVIEWED": "not reviewed",
    "NOT_REVIEWED_FOR_THIS_PROPOSAL": "not reviewed for this proposal",
    "NO_MATERIAL_OBJECTION": "no material objection",
    "ACCEPT_WITH_LIMITS": "accepted with limits",
    "REQUEST_EVIDENCE_REFRESH": "evidence refresh requested",
    "HUMAN_REVIEW_REQUIRED": "human review required",
    "MATERIAL_OBJECTION": "material objection",
}
"""The floor's words for each status its facts and views name. The code stays in the records'
fields: an absence's `state`, the review standing, the date's Risk."""


def status_word(code: Any) -> str:
    """A status in the floor's words; one no table names reads as its code."""
    return _WORDS.get(str(code), str(code))


_FACTS: Final = {
    "turnover": (
        "PM.change",
        "positions",
        "Turnover {t:.1%}, settled median {median}; cost {c5:.3%} at 5, {c10:.3%} at 10 bps.",
    ),
    "delay": (
        "PM.change",
        "entry_night",
        "Delay, one part of implementation shortfall: the {formation} close to the {entry} open "
        "moved the entered book {cost:+.3%} over {n} names; largest {largest}; not measured: "
        "{unmeasured}. Its other parts, trading cost and the value of missed trades, are not "
        "measured.",
    ),
    "delay_unmeasured": (
        "PM.change",
        "entry_night",
        "Delay, one part of implementation shortfall: the {formation} close to the {entry} open "
        "is measured for no entered name; not measured: {unmeasured}. Its other parts, trading "
        "cost and the value of missed trades, are not measured.",
    ),
    "delay_absent": (
        "PM.change",
        "entry_night",
        "Delay, one part of implementation shortfall: not measured; the entered book cannot be "
        "read. Its other parts, trading cost and the value of missed trades, are not measured.",
    ),
    "cash": (
        "PM.feasibility",
        "publication",
        "Cash {cash:.2%}; missed executions settled so far: {missed}.",
    ),
    "floor": (
        "PM.synthesis",
        "floor",
        "The floor itself: stances, rulings and items for the person.",
    ),
    "moves": (
        "ALPHA.clean",
        "publication",
        "{c} score moves on the previous session: {moved}; excluded from score comparisons: "
        "{unscored}.",
    ),
    "rule": (
        "ALPHA.held",
        "publication",
        "{c} holds {n}, top {top} by rank; past the top {top}, inside the exit line at {out}: "
        "{kept}; past the exit line at {out}, held by tranches formed on earlier sessions until "
        "each rebalances: {tranche}.",
    ),
    "asked": (
        "ALPHA.held",
        "publication",
        "The strategy is a file, so no score ranks its names. At the {formation} close it asked "
        "for {n} names, {share:.0%} of the part due; held today and not asked for then: {other}.",
    ),
    "silent": (
        "ALPHA.held",
        "publication",
        "The strategy is a file, and at the {formation} close it gave no answer ({why}); the book "
        "keeps what it held.",
    ),
    "scoreless": (
        "ALPHA.cost",
        "publication",
        "A strategy file gives no scores, so none is set against the {cost:.3%} cost of today's "
        "change.",
    ),
    "spread": (
        "ALPHA.cost",
        "publication",
        "{c} entries and exits: score spread {spread:.2f} against a {cost:.3%} cost.",
    ),
    "curve": (
        "ALPHA.strength",
        "publication",
        "{c} matured return by rank: top fifth {top:.2%}, bottom {bottom:.2%}.",
    ),
    "shared": ("ALPHA.bet", "publication", "Held by two or more components: {shared}."),
    "study": (
        "ALPHA.strength",
        "study",
        "Study {task}, candidate {candidate}: mean rank IC {ic}, ICIR {icir}; out of sample in "
        "each of {n} walk-forward folds, positive in {positive}: {folds}; pooled out-of-sample "
        "R2 {r2}. In-sample and decay reads: none sealed.",
    ),
    "study_weak": (
        "ALPHA.strength",
        "study",
        "Weak evidence: walk-forward folds {reversed} reverse the sign of the mean rank IC.",
    ),
    "study_unread": (
        "ALPHA.strength",
        "study",
        "Not available: the book's study cannot be read: {reason}.",
    ),
    "risk": ("RISK.decomposition", "date_risk", "{view}"),
    "liquidity": (
        "RISK.liquidity",
        "tradability_decision",
        "Declared capital USD {capital:,.2f}; ADV20 at {session}; "
        "{share:.0%} of daily dollar volume. "
        "Estimated trading days to liquidate: {days}. Above one day: {above}. "
        "ADV20 unavailable: {missing}.",
    ),
    "weights": (
        "RISK.concentration",
        "positions",
        "Largest {w:.2%} against the {cap} cap; top ten {ten:.2%}; {spread}",
    ),
    "covered": ("RISK.reliability", "date_risk", "Covered weight {covered:.0%}, Risk as of {at}."),
    "card": ("CRO.evidence", "evidence", "{handle} affects {held}; not held here: {outside}."),
    "flagged": (
        "CRO.evidence",
        "evidence",
        "The holdings the issue cards affect hold {flagged:.2%} of the book, across {cards} cards.",
    ),
    "scope": (
        "CRO.coverage",
        "evidence",
        "Of the book's ending weight: filings read {read}; checked with nothing to read in "
        "{days} days {nothing}; not reached {unread}. Read and checked together {together}; "
        "the review's in-scope weight {reviewed}, against the minimum {minimum}.",
    ),
    "scope_total": (
        "CRO.coverage",
        "evidence",
        "The review's in-scope weight {reviewed}, against the minimum {minimum}; the split by "
        "part is not recorded for this review.",
    ),
    "review": ("CRO.coverage", "review_standing", "{now}"),
    "package": (
        "CRO.process",
        "publication",
        "Package hash {same} the installed book's; observed through {seen}; enters {entry} "
        "from the {formation} close; the update advanced its data through the {target} session.",
    ),
    "bytes": (
        "CRO.process",
        "publication",
        "The bytes that answered {same} those put to work; observed through {seen}; enters {entry} "
        "from the {formation} close; the update advanced its data through the {target} session.",
    ),
    "caps": (
        "CRO.rules",
        "publication",
        "Largest {w:.2%} against the {cap:.0%} cap; research positions only.",
    ),
    "dissents": (
        "CRO.dissents",
        "floor",
        "The floor itself: standing dissents and items for the person.",
    ),
}
"""Each fact's question, source record and the Host's words; a writer gives its values."""


def _traded(held: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """What the floor's own holdings say was traded and cost, whatever else can be read."""
    from alphalattice.capabilities.portfolio_backtesting.contracts import (  # lazy: on use
        PortfolioCostPolicy,
        PortfolioPerSideCostAssumption,
    )

    moved = np.asarray([0.5 * sum(abs(h["change"]) for h in held)])
    side = [
        PortfolioPerSideCostAssumption.from_bps_per_side(b).platform_cost_bps for b in ("5", "10")
    ]
    cost = [
        PortfolioCostPolicy().cost_fraction(one_way_turnover=moved, cost_bps=b)[0] for b in side
    ]
    return {"components": [], "settled": [], "turnover": moved[0], "cost": cost}


def _view(readback: Mapping[str, Any], held: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The book's sealed records as the facts read them, by reading and differencing only."""
    from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
        PortfolioUpdatePublication as Publication,
    )
    from alphalattice.investment.portfolio_strategy_lab.policies import (  # lazy: on use
        installed_strategies,
    )

    view = _traded(held)
    try:
        value = Publication.model_validate(readback["publication"])
        earlier = [Publication.model_validate(v) for v in readback.get("history", [])]
    except (KeyError, ValueError):
        return view
    events = {e.formation_session: e for v in (*earlier, value) for e in v.events}.values()
    proposal, package = value.pending_proposal, readback.get("strategy_package_id")
    before = _previous_proposal(proposal, earlier)
    return view | {
        "value": value,
        "proposal": proposal,
        "recipe": installed_strategies.research_book_controls(str(package)) if package else None,
        "components": _components(readback, proposal, before) if proposal else [],
        "settled": sorted(e.turnover for e in events if e.phase == "ENTRY_SETTLED"),
        "missed": sum(e.missed_executions for e in events),
    }


def _previous_proposal(proposal: Any, earlier: Sequence[Any]) -> Any:
    """The latest earlier proposal formed on a session before this one's: a history can hold this
    very publication, whose scores are today's, never the session before."""
    formed = getattr(getattr(proposal, "schedule", None), "formation_session", None)
    return next(
        (
            p.pending_proposal
            for p in reversed(earlier)
            if p.pending_proposal
            and formed is not None
            and p.pending_proposal.schedule.formation_session < formed
        ),
        None,
    )


def _components(readback: Mapping[str, Any], proposal: Any, before: Any) -> list[dict[str, Any]]:
    """Each component's held names, scores and ranks, and its scores the session before."""
    axis, sleeves = list(readback["listing_labels"]), proposal.book.sleeves
    counts, out, first = proposal.book.component_sleeve_counts or (len(sleeves),), [], 0
    for n, part in enumerate(_parts(proposal.input)):
        mine = {axis[i] for s in sleeves[first : first + counts[n]] for i, w in enumerate(s) if w}
        first += counts[n]
        old = _parts(before.input)[n : n + 1] if before else ()
        score = _scores(part)
        rank = {k: r for r, k in enumerate(sorted(score, key=lambda k: -score[k]), 1)}
        was = _scores(old[0]) if old else {}
        out.append({"alias": f"C{n + 1}", "mine": mine, "score": score, "rank": rank, "was": was})
        out[-1]["excluded"] = set(old[0].ordered_listing_ids) - was.keys() if old else set()
        out[-1]["curve"] = [v for v in part.bucket_means if v is not None]
    return out


def _scores(part: Any) -> dict[str, float]:
    """Only decision-eligible, present scores support comparisons, including signed scores."""
    return {
        k: score
        for k, score, eligible in zip(
            part.ordered_listing_ids, part.scores, part.decision_eligible, strict=True
        )
        if eligible and score is not None
    }


def _parts(book_input: Any) -> tuple[Any, ...]:
    """A book input's component inputs, one for a single-component book; none for a strategy
    file's answer, which no model scored, and none without an input."""
    if book_input is None or _files_answer(book_input) is not None:
        return ()
    return tuple(getattr(book_input, "components", None) or (book_input,))


def _files_answer(book_input: Any) -> Any | None:
    """A book input that is a strategy file's answer; None for a model's, or for none."""
    return book_input if getattr(book_input, "kind", None) == "FileDayAnswer" else None


def _listed(items: Iterable[str]) -> str:
    return ", ".join(items) or "none"


def facts(
    readback: Mapping[str, Any], evidence: Mapping[str, Any], held: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """The floor's facts: an S alias, the Host's words, its question and its source record.

    Each reads against a reference; a question no record answers gets a named absence.

    Args:
        readback: The update's readback, with its publication, history and date Risk.
        evidence: The Evidence projection on its positions.
        held: The floor's holdings.

    Returns:
        The facts in question order, each with its alias, question, words and source.
    """
    view = _book(readback, held)
    said = [*_read(_pm_values, readback, view), *_read(_alpha_values, held, view)]
    said += _read(_study_values, readback.get("study"))
    said += _read(_delay, readback.get("entry_night"), held) or [("delay_absent", {})]
    said += _read(_risk_values, readback, held, view)
    said += _read(_cro_values, readback, evidence, held, view)
    liquidity = readback.get("liquidity")
    if liquidity is not None:
        said.append(("liquidity", liquidity))
    rows = [(*_FACTS[k][:2], _FACTS[k][2].format(**v), None) for k, v in said if v is not None]
    rows += [
        (q, "absence", f"{status_word(c).capitalize()}: {text}", c)
        for q, c, text in _ABSENT
        if q != "RISK.liquidity" or liquidity is None
    ]
    clean = "no record that reads cleanly answers this"
    rows += [
        (q, "absence", f"{status_word('UNAVAILABLE').capitalize()}: {clean}: {w}", "UNAVAILABLE")
        for q, w in _ASKED.items()
        if all(r[0] != q for r in rows)
    ]
    rows.sort(key=lambda r: list(_ASKED).index(r[0]))
    return [
        {"alias": f"S{n}", "question": q, "text": t, "source": s} | ({"state": c} if c else {})
        for n, (q, s, t, c) in enumerate(rows, 1)
    ]


Said = list[tuple[str, dict[str, Any] | None]]


def _book(readback: Mapping[str, Any], held: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The book's view, or an empty one where its records cannot be read."""
    try:
        return _view(readback, held)
    except (ArithmeticError, LookupError, TypeError, ValueError, AttributeError):
        return _traded(held)


def _read(writer: Any, *records: Any) -> Said:
    """A writer's values, or none where a record cannot be read: its questions are then named
    absences, and the floor opens all the same."""
    try:
        return list(writer(*records))
    except (ArithmeticError, LookupError, TypeError, ValueError, AttributeError):
        return []


def _pm_values(readback: Mapping[str, Any], view: Mapping[str, Any]) -> Said:
    """What changed against its settled median, and the cash and misses."""
    past, proposal, (c5, c10) = view["settled"], view.get("proposal"), view["cost"]
    median = f"{past[len(past) // 2]:.1%} over {len(past)}" if past else "none settled"
    cash = dict(cash=proposal.book.cash, missed=view["missed"]) if proposal else None
    return [
        ("turnover", dict(t=view["turnover"], median=median, c5=c5, c10=c10)),
        ("cash", cash),
        ("floor", {}),
    ]


def entry_night(
    snapshot: Any, schedule: Mapping[str, Any], weights: Mapping[str, float]
) -> dict[str, Any]:
    """The entered book's weights and each listing's move from its formation close to its entry
    open, read from the update's own sealed observations: the record its decision was made on.

    A cash dividend going ex in the night is added back to the open and a split's open is scaled
    by its ratio; another action in the night, or a missing or nonpositive price, leaves the
    listing unmeasured (None), never a zero move. With no snapshot, every entered name is
    unmeasured.
    """
    formation = date.fromisoformat(str(schedule["formation_session"]))
    entry = date.fromisoformat(str(schedule["entry_session"]))
    bars = {(v.session_date, v.listing_id): v for v in getattr(snapshot, "bars", ())}
    night: dict[str, list[Any]] = {}
    for action in getattr(snapshot, "actions", ()):
        if formation < action.effective_date <= entry:
            night.setdefault(action.listing_id, []).append(action)
    moves: dict[str, float | None] = {}
    for listing in getattr(snapshot, "ordered_listing_ids", ()):
        close, opened = bars.get((formation, listing)), bars.get((entry, listing))
        move = None
        if close is not None and opened is not None and close.close > 0 and opened.open > 0:
            price = opened.open
            for action in night.get(listing, ()):
                if action.action_kind == "CASH_DIVIDEND" and (action.cash_amount or 0) > 0:
                    price += action.cash_amount
                elif action.action_kind == "SPLIT" and (action.new_shares_per_old_share or 0) > 0:
                    price *= action.new_shares_per_old_share
                else:
                    price = math.nan
            move = price / close.close - 1.0 if math.isfinite(price) else None
        moves[listing] = move
    entered = {listing: weight for listing, weight in weights.items() if weight > 0}
    return {
        "formation_session": str(formation),
        "entry_session": str(entry),
        "weights": entered,
        "moves": moves,
    }


def study_evidence(selected: Any, report: Any) -> dict[str, Any]:
    """The study a selected book was drawn from, as its sealed records hold it: the candidate's
    mean rank IC and ICIR, each walk-forward fold's rank IC and the pooled out-of-sample R2,
    from the development report its owner reads (`report(task, candidate, program)`) for the
    book's own Program, and never recomputed. A study whose Program is not the book's, or whose
    record cannot be read, is named by its reason as an absence, never read as a zero; a value
    its report marks unavailable stays None."""
    task, candidate = str(selected.alpha_task_id), selected.selection.candidate_id
    named = {"task": task, "candidate": candidate}
    try:
        sealed = report(selected.alpha_task_id, candidate, selected.alpha_program_hash)
    except AuthoringError as error:  # the owner's refusal, by its code
        return named | {"unread": f"study {task}: {error}"}
    except (OSError, LookupError, TypeError, ValueError) as error:
        return named | {"unread": f"study {task}'s sealed report: {type(error).__name__}"}
    metrics = sealed.metrics  # the owner bound the report to its study's batch and receipt
    if metrics is None:
        return named | {"unread": f"study {task}'s report seals no metrics"}
    return named | {
        "rank_ic": metrics.rank_ic_mean.value,
        "icir": metrics.icir.value,
        "oos_r2": metrics.zero_relative_oos_r2.value,
        "folds": [fold.rank_ic.value for fold in metrics.fold_metrics],
    }


def _shown(value: float | None) -> str:
    """A sealed value in the floor's words: unavailable where its record marks it so."""
    return "not available" if value is None else f"{value:+.3f}"


def _study_values(study: Mapping[str, Any] | None) -> Said:
    """The book's study beside the rank curve: none for a book no study chose, so its facts are
    the installed book's; a reversing fold is named as weak evidence."""
    if study is None:
        return []
    if "unread" in study:
        return [("study_unread", dict(reason=study["unread"]))]
    ic, folds = study["rank_ic"], study["folds"]
    known = [(n, v) for n, v in enumerate(folds, 1) if v is not None]
    reversed_ = [n for n, v in known if ic is not None and v * ic < 0]
    values = dict(task=study["task"], candidate=study["candidate"], ic=_shown(ic), n=len(folds))
    values |= dict(icir=_shown(study["icir"]), r2=_shown(study["oos_r2"]))
    values |= dict(positive=sum(v > 0 for _, v in known), folds=_listed(map(_shown, folds)))
    weak = dict(reversed=_listed(map(str, reversed_))) if reversed_ else None
    return [("study", values), ("study_weak", weak)]


DELAY_LARGEST: Final = 3
"""How many held names the delay fact names, by the size of their part of the book's move."""


def _delay(night: Mapping[str, Any] | None, held: Sequence[Mapping[str, Any]]) -> Said:
    """The entered book's move from its formation close to its entry open, by entered weight.

    `night` gives the entered weights and each listing's move over that night, or None where it is
    not measured; an entered name with no move is named as not measured and adds nothing, never a
    zero move. A name is called by its floor alias, or by its listing where the floor lists none.
    """
    if not night:
        return [("delay_absent", {})]
    moves, parts, unmeasured = night["moves"], [], []
    rows = {row["listing_id"]: row for row in held}
    for listing, weight in night["weights"].items():
        row = rows.get(listing) or {"alias": listing, "name": "", "listing_id": listing}
        move = moves.get(listing)
        if move is None:
            unmeasured.append(row["alias"])
        else:
            parts.append((weight * move, row))
    sessions = dict(formation=night["formation_session"], entry=night["entry_session"])
    if not parts:
        return [("delay_unmeasured", sessions | {"unmeasured": _listed(unmeasured)})]
    parts.sort(key=lambda p: (-abs(p[0]), p[1]["alias"]))
    largest = [
        " ".join(v for v in (r["alias"], r["name"], f"{part:+.3%}") if v)
        + f" ({moves[r['listing_id']]:+.2%})"
        for part, r in parts[:DELAY_LARGEST]
    ]
    values = sessions | dict(
        cost=sum(part for part, _ in parts),
        n=len(parts),
        largest=_listed(largest),
        unmeasured=_listed(unmeasured),
    )
    return [("delay", values)]


def _alpha_values(held: Sequence[Mapping[str, Any]], view: Mapping[str, Any]) -> Said:
    """Whether a clean, weak signal is carried out faithfully and cheaply, per component."""
    alias, recipe = {h["listing_id"]: h["alias"] for h in held}, view.get("recipe")
    top, out = (recipe.top_k, recipe.exit_rank) if recipe else (0, 0)
    moves = [h["listing_id"] for h in held if h["change"] and h["weight"] in (0, h["change"])]
    rules = (alias, top, out, moves, view["cost"][0])
    said = [s for c in view["components"] for s in _component_values(c, *rules)]
    names = [k for c in view["components"] for k in c["mine"]]
    shared = _listed(sorted({alias[k] for k in names if names.count(k) > 1}))
    said += _file_values(held, view)
    return [*said, ("shared", dict(shared=shared) if names else None)]


def _file_values(held: Sequence[Mapping[str, Any]], view: Mapping[str, Any]) -> Said:
    """What a strategy file asked for, or why it did not answer; nothing for a model's book."""
    answer = _files_answer(getattr(view.get("proposal"), "input", None))
    if answer is None:
        return []
    formation, why = answer.formation_session, answer.no_answer
    if why is not None:
        said = ("silent", dict(formation=formation, why=why.words))
    else:
        asked = dict(answer.asked)
        other = _listed(h["alias"] for h in _held(held) if h["listing_id"] not in asked)
        said = (
            "asked",
            dict(formation=formation, n=len(asked), share=sum(asked.values()), other=other),
        )
    return [said, ("scoreless", dict(cost=view["cost"][0]))]


def _component_values(
    c: Mapping[str, Any],
    alias: Mapping[str, str],
    top: int,
    out: int,
    moves: list[str],
    cost: float,
) -> Said:
    """One component's score moves, rule lines, entry-exit spread and rank curve."""
    score, was, rank, curve, name = c["score"], c["was"], c["rank"], c["curve"], c["alias"]
    # Every selection orders by its value, then by the listing: one source, one text.
    mine = sorted(c["mine"])
    both = [k for k in mine if None not in (was.get(k), score.get(k))]
    jumps = sorted(both, key=lambda k: (-abs(score[k] - was[k]), k))
    moved = _listed(f"{alias[k]} {was[k]:.2f}>{score[k]:.2f}" for k in jumps[:3])
    ties = sum(
        abs(score[k] - was[k]) == abs(score[j] - was[j]) for k in jumps[3:] for j in jumps[2:3]
    )
    moved += f", and {ties} others moved equally" if ties else ""
    unscored = _listed(
        alias.get(k, k)
        for k in sorted(set(mine) | set(moves))
        if k not in rank or k in c.get("excluded", ())
    )
    past = sorted((k for k in mine if top < rank.get(k, 0)), key=lambda k: (rank[k], k))
    kept = _listed(f"{alias.get(k, k)} {rank[k]}" for k in past if rank[k] <= out)
    tranche = _listed(f"{alias.get(k, k)} {rank[k]}" for k in past if rank[k] > out)
    gap = [score[k] for k in moves if k in score]
    ranks = dict(c=name, top=sum(curve[:4]) / 4, bottom=sum(curve[-4:]) / 4)
    return [
        ("moves", dict(c=name, moved=moved, unscored=unscored)),
        ("rule", dict(c=name, n=len(c["mine"]), top=top, out=out, kept=kept, tranche=tranche)),
        ("spread", dict(c=name, spread=max(gap) - min(gap), cost=cost) if gap else None),
        ("curve", ranks if len(curve) > 7 else None),
    ]


def _risk_values(
    readback: Mapping[str, Any], held: Sequence[Mapping[str, Any]], view: Mapping[str, Any]
) -> Said:
    """How the book can hurt today, each against its cap or its weight."""
    risk, most = readback.get("date_risk") or {}, _name_cap(readback, view)
    w = sorted((h["weight"] for h in held), reverse=True) or [0.0]
    cap = "undeclared name" if most is None else f"{most:.0%} name"
    view_ = dict(view=risk_view(risk, held)) if risk.get("risk_status") == "EVALUATED" else None
    covered = risk.get("covered_weight")
    return [
        ("risk", view_),
        ("weights", dict(w=w[0], cap=cap, ten=sum(w[:10]), spread=concentration(held))),
        ("covered", None if covered is None else dict(covered=covered, at=risk.get("risk_as_of"))),
    ]


def _name_cap(readback: Mapping[str, Any], view: Mapping[str, Any]) -> float | None:
    """The most of the book one name may be: the installed recipe's, or the strategy file's own."""
    if (recipe := view.get("recipe")) is not None:
        return float(recipe.aggregate_name_cap)
    declared = (readback.get("file") or {}).get("largest_name")
    return None if declared is None else float(declared)


def _cro_values(
    readback: Mapping[str, Any],
    evidence: Mapping[str, Any],
    held: Sequence[Mapping[str, Any]],
    view: Mapping[str, Any],
) -> Said:
    """What is wrong or undisclosed, each against the book, the minimum or the declaration."""
    scope, split, most, proposal = (
        evidence.get("scope_coverage") or {},
        evidence.get("coverage") or {},
        _name_cap(readback, view),
        view.get("proposal"),
    )
    weight = {h["alias"]: h["weight"] for h in held}
    cards = [
        (c.get("issue_handle"), *card_holdings(c, evidence, held))
        for c in evidence.get("issue_cards") or ()
    ]
    flagged = sum(weight[a] for a in {a for _, hit, _ in cards for a in hit})
    decided = getattr(proposal, "input", None)
    if (answer := _files_answer(decided)) is not None:
        fact, sealed = "bytes", (readback.get("file") or {}).get("file_hash")
        same = "match" if answer.file_hash == sealed else "cannot be shown to be"
    else:
        fact = "package"
        sealed = (readback.get("realized_performance") or {}).get("strategy_package_hash")
        used = getattr(decided, "strategy_package_hash", sealed)
        same = "matches" if not sealed or used == sealed else "differs from"
    largest = max((h["weight"] for h in held), default=0.0)
    when = getattr(proposal, "schedule", None)
    seen = getattr(view.get("value"), "observed_through", None)
    target = (readback.get("update") or {}).get("target_session")
    dates = dict(entry=when.entry_session, formation=when.formation_session) if when else {}
    return [
        *(
            ("card", dict(handle=h, held=_listed(hit), outside=_listed(out)))
            for h, hit, out in cards
        ),
        ("flagged", dict(flagged=flagged, cards=len(cards))),
        *_coverage(scope, split),
        ("review", dict(now=review_now(readback))),
        (fact, dict(same=same, seen=seen, target=target, **dates) if when else None),
        ("caps", None if most is None else dict(w=largest, cap=most)),
        ("dissents", {}),
    ]


def _coverage(scope: Mapping[str, Any], split: Mapping[str, Any]) -> Said:
    """The reviewed weight against its minimum, by part where the review recorded its split, else
    that the split is not recorded (a review published before it): never a missing part printed."""
    total = (
        {
            "reviewed": scope.get("whole_book_reviewed_weight"),
            "minimum": scope.get("minimum_required_weight"),
        }
        if scope
        else None
    )
    parts = {k: split.get(f"{f}_ending_weight") for k, f in _SPLIT}
    parts["days"] = split.get("nothing_filed_window_days")
    whole = total is not None and None not in parts.values()
    if whole:  # the total is its named parts, in the parts' own form
        read, nothing = (float(str(parts[k]).rstrip("%")) for k in ("read", "nothing"))
        parts["together"] = f"{read + nothing:.3f}%"
    return [
        ("scope", {**total, **parts} if total and whole else None),
        ("scope_total", None if whole else total),
    ]


_SPLIT: Final = (("read", "reviewed"), ("nothing", "nothing_filed"), ("unread", "unreached"))
"""Each part of the book's ending weight a review's coverage records, by the fact's word."""


def _held(held: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The names held at the date's positions, weight above zero; an exit is never held."""
    return [h for h in held if h["weight"] > 0]


def card_holdings(
    card: Mapping[str, Any], evidence: Mapping[str, Any], held: Sequence[Mapping[str, Any]]
) -> tuple[list[str], list[str]]:
    """The held aliases an issue card affects, and the entities it names that no holding is.

    Each affected entity reaches its listings through its issuer row's tickers, which name the
    floor's holdings; nothing is matched by company name.

    Args:
        card: One issue card of the Evidence projection.
        evidence: The projection, with its issuer rows.
        held: The floor's holdings.

    Returns:
        The affected held aliases in the floor's order, and the entities held by none.
    """
    tickers = {
        r.get("entity_id"): r.get("tickers") or () for r in evidence.get("issuer_rows") or ()
    }
    aliases = {h["name"]: h["alias"] for h in _held(held)}
    hit = {
        e: [aliases[t] for t in tickers.get(e, ()) if t in aliases]
        for e in card.get("affected_entities") or ()
    }
    order = [h["alias"] for h in held]
    return sorted({a for a_ in hit.values() for a in a_}, key=order.index), [
        e for e, a in hit.items() if not a
    ]


def below_findings(
    points: Sequence[Mapping[str, Any]],
    below: Sequence[str],
    evidence: Mapping[str, Any],
    held: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Each HIGH issue card on a holding whose Evidence point sits below the agenda line.

    No stance judges such a card, so the report carries it whole, as an appendix the person reads.

    Args:
        points: The floor's tension points.
        below: The aliases of the points below the agenda line.
        evidence: The Evidence projection, with its issue cards and issuer rows.
        held: The floor's holdings.

    Returns:
        Each such card's handle, its below-line holdings and the CRO's inference.
    """
    adverse = {
        t
        for p in points
        if p["alias"] in below and p["kind"] == "HELD_WITH_ADVERSE_EVIDENCE"
        for t in p["targets"]
    }
    found = []
    for card in evidence.get("issue_cards") or ():
        hit = [h for h in card_holdings(card, evidence, held)[0] if h in adverse]
        if card.get("severity_if_true") == "HIGH" and hit:
            text = str(card.get("cro_inference") or "")
            found.append({"handle": card.get("issue_handle"), "holdings": hit, "text": text})
    return found


def issue_lines(evidence: Mapping[str, Any], held: Sequence[Mapping[str, Any]]) -> list[str]:
    """The CRO view's issue cards, each with the held aliases it affects.

    Args:
        evidence: The Evidence projection on the positions.
        held: The floor's holdings.

    Returns:
        One line per issue card.
    """
    return [
        f"{c.get('issue_handle')} (affects {_listed(card_holdings(c, evidence, held)[0])}): "
        f"{c.get('cro_inference')} Severity if true: {c.get('severity_if_true')}."
        for c in evidence.get("issue_cards") or ()
    ]


def sufficiency(floor: Any) -> dict[str, list[str]]:
    """Each role's questions no fact on the floor answers; empty when every one has a fact."""
    asked = {f["question"] for f in floor.opened.get("facts", ())}
    return {
        r: missing for r, qs in QUESTIONS.items() if (missing := [q for q in qs if q not in asked])
    }


def _outliers(
    held: Sequence[Mapping[str, Any]], moved: list[str], view: Mapping[str, Any]
) -> list[tuple[str, str, dict[str, Any], list[str]]]:
    """The date's exceptions as points, from the facts' own records."""
    past, top = view.get("settled") or [], getattr(view.get("recipe"), "top_k", 0)
    ranks = [(c["rank"], c["mine"]) for c in view.get("components") or ()]
    kept = [
        h["alias"]
        for h in held[:5]
        if top
        and any(
            h["listing_id"] in mine and rank.get(h["listing_id"], top + 1) > top
            for rank, mine in ranks
        )
    ]
    points = [
        (
            "TURNOVER_ABOVE_MEDIAN",
            "Turnover is above its settled median; the largest changes: {holdings}.",
            {"holdings": ", ".join(moved)},
            moved,
            bool(past) and view["turnover"] > past[len(past) // 2],
        ),
        (
            "KEPT_BY_RULE",
            "{holdings} sit among the five largest weights though past the top of that formation "
            "session's ranking by score: the exit line or an earlier tranche holds them.",
            {"holdings": ", ".join(kept)},
            kept,
            bool(kept),
        ),
    ]
    largest = (
        "LARGEST_POSITION",
        "The largest position, {holding}, and the five largest together.",
        {"holding": "H1"},
        [h["alias"] for h in held[:5]],
    )
    return [p[:4] for p in points if p[4]] or [largest]


def evidence_gap(evidence: Mapping[str, Any]) -> str | None:
    """Why no Evidence stands for the positions (a refusal, or a state with no analysis)."""
    if evidence.get("status") == "REFUSED" or evidence.get("failure_code"):
        return str(evidence.get("failure_code") or "REFUSED")
    if evidence.get("evidence_as_of") is None:
        return str(evidence.get("state") or "NOT_PREPARED")
    return None


def review_now(readback: Mapping[str, Any]) -> str:
    """The review of this proposal as it stands now; the sealed status only when none stands."""
    standing = readback.get("review_standing") or {}
    route, published = (standing.get("cro") or {}).get("route"), standing.get("published_at")
    if standing.get("status"):
        return (
            f"Review of this proposal now: {status_word(standing['status'])}"
            + (f", published {when(published)}" if published else "")
            + (f"; CRO route {status_word(route)}" if route else "")
            + "."
            + "".join(f" {said}" for said in standing.get("cutoff_words") or ())
        )
    sealed = status_word(readback["publication"].get("cro_status"))
    return f"Review of this proposal at publication: {sealed}."


def risk_view(risk: Mapping[str, Any] | None, held: Sequence[Mapping[str, Any]]) -> str:
    """The date's predicted risk as the Host renders it, report only; members type no digit."""
    if not risk or risk.get("risk_status") != "EVALUATED":
        reason = (risk or {}).get("reason") or "risk_research.date_risk_unavailable"
        said = status_word("NOT_EVALUATED")
        return f"Dated positions Risk assessment: {said}; unavailable ({reason}); "
    alias = {h["listing_id"]: h["alias"] for h in held}
    top = ", ".join(
        f"{alias.get(c['listing_id'], c['listing_id'])} {c['share']:.0%}"
        for c in risk["top_contributors"]
    )
    later = risk["sessions_before_the_positions"]
    return (
        f"Dated positions Risk assessment: {status_word('EVALUATED')}. "
        f"Predicted risk at {risk['risk_as_of']}"
        + (f", {later} sessions before them" if later else "")
        + f" (the installed recipe, report only): volatility {risk['volatility_per_session']:.2%} "
        f"a session, {risk['volatility_annualized']:.1%} a year; systematic share "
        f"{risk['systematic_share']:.0%}; covered weight {risk['covered_weight']:.0%}; largest "
        f"contributors {top}; "
        + (
            f"no sector is held of {', '.join(bare)}, which are weighed together as one group; "
            if (bare := risk.get("without_a_sector"))
            else ""
        )
    )


def concentration(held: Sequence[Mapping[str, Any]]) -> str:
    """Concentration from the date's weights alone."""
    weights = sorted((h["weight"] for h in held if h["weight"] > 0), reverse=True)
    if not weights:
        return "the date's positions hold no name."
    hhi = sum(w * w for w in weights)
    return (
        f"concentration from the date's weights only: {len(weights)} holdings, largest "
        f"{weights[0]:.2%}, five largest {sum(weights[:5]):.2%}, Herfindahl {hhi:.4f}, effective "
        f"names {1 / hhi:.1f}."
    )


WHOLE_BOOK: Final = frozenset({"TURNOVER_ABOVE_MEDIAN", "EVIDENCE_GAP"})
"""The points about the whole book: a holding one names illustrates it, and a member's position
on it says nothing of that holding. Every other point is about the positions it names."""


def tension_points(
    held: Sequence[Mapping[str, Any]],
    evidence: Mapping[str, Any],
    risk: Mapping[str, Any] | None = None,
    readback: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """What the committee argues: this date's exceptions in its facts.

    Held names with Evidence flags; turnover above its settled median; large weights kept by
    the exit line rather than by score; the largest risk
    contributors (or why none stands); a gap in the Evidence. With no outlier, the largest
    position stands in for one.
    """
    adverse = {
        h["alias"]: int(row["adverse_issue_count"])
        for row in evidence.get("issuer_rows") or ()
        for h in _held(held)
        if h["name"] in (row.get("tickers") or ()) and int(row.get("adverse_issue_count") or 0)
    }
    moved = [h["alias"] for h in sorted(held, key=lambda h: -abs(h["change"]))[:5]]
    gap = evidence_gap(evidence)
    points = [
        *(
            (
                "HELD_WITH_ADVERSE_EVIDENCE",
                "{holding} is held while its Evidence names {n} major negative(s).",
                {"holding": a, "n": n},
                [a],
            )
            for a, n in adverse.items()
        ),
        *_outliers(held, moved, _book(readback, held) if readback else {}),
        *_risk_point(held, risk),
        *(
            [
                (
                    "EVIDENCE_GAP",
                    "No Evidence stands for these positions: {reason}.",
                    {"reason": gap},
                    [],
                )
            ]
            if gap
            else []
        ),
    ]
    liquidity = (readback or {}).get("liquidity") or {}
    if targets := liquidity.get("targets"):
        points.append(
            (
                "LIQUIDITY_ABOVE_PARTICIPATION",
                "At {share:.0%} of ADV20, {holdings} need more than one trading day to liquidate.",
                {"share": liquidity["share"], "holdings": liquidity["above"]},
                targets,
            )
        )
    return [
        {
            "alias": f"T{n}",
            "kind": kind,
            "text": word.format(**words),
            "word": word,
            "words": words,
            "targets": targets,
        }
        for n, (kind, word, words, targets) in enumerate(points, 1)
    ]


def _risk_point(
    held: Sequence[Mapping[str, Any]], risk: Mapping[str, Any] | None
) -> list[tuple[str, str, dict[str, Any], list[str]]]:
    """The date's largest risk contributors as a point, or the reason no predicted risk stands."""
    if risk is None:
        return []
    alias = {h["listing_id"]: h["alias"] for h in held}
    top = [
        alias[c["listing_id"]]
        for c in risk.get("top_contributors") or ()
        if c["listing_id"] in alias
    ]
    if risk.get("risk_status") == "EVALUATED" and top:
        return [
            (
                "TOP_RISK_CONTRIBUTORS",
                "The largest risk contributors: {holdings}.",
                {"holdings": ", ".join(top)},
                top,
            )
        ]
    reason = risk.get("reason") or "none of the held names contributes"
    return [
        (
            "RISK_GAP",
            "No predicted risk stands for these positions: {reason}.",
            {"reason": reason},
            [],
        )
    ]
