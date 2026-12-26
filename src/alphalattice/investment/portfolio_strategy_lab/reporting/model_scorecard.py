"""A model file's scorecard as it is read: its kept facts, with what they mean today.

Its word is of how its scores ranked the returns that followed, on average over the days read. The
bar is the one every file has to pass (`strategy_lead`), over runs of days as long as the returns
of neighbouring days share sessions (`kept_together`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

import numpy as np

from alphalattice.capabilities.portfolio_backtesting.contracts import FloatArray
from alphalattice.foundation.data_layer.history_file_results import StandingResult, TryResult
from alphalattice.investment.alpha_research.evaluation.record import CHANCE, by_month
from alphalattice.investment.portfolio_strategy_lab.reporting.beside_a_word import (
    Since,
    judged_since,
    since_words,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import (
    UNTOLD_SAID,
    Lead,
    Word,
    bar,
    error_of,
    spoken_from,
    word,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_scorecard import (
    ONE_LIST,
    KeptShut,
    common,
    counted_as,
    learned_words,
    on_todays_members,
    read_words,
)

LATELY: Final = 126
"""The last days read by themselves: six months of sessions."""


def read_scorecard(
    scorecard: Mapping[str, Any], standing: StandingResult, shut: KeptShut, since: Since
) -> dict[str, Any]:
    """What a person or an agent is shown of a judged model.

    Args:
        scorecard: The document kept when it was judged.
        standing: Its ranking and the files tried, as the log holds them.
        shut: How the prices kept from it stand today.
        since: The days since its bytes are first known to have stood as they are.
    """
    then = _read(scorecard, standing.lead, standing.error, standing.files_then)
    now = _read(scorecard, standing.lead, standing.error, standing.files_now)
    said: dict[str, Any] = {
        "word": then["word"],
        "in_words": _in_words(scorecard, standing, then, now),
    }
    if then["word"] == Word.BETTER.value:
        said["only"] = ONE_LIST
    if standing.lead is not None:
        beside = stands_beside(scorecard, since)["since_written"]
        own = beside.get("ranking")
        came = own and f"it ranked by {own['mean']:.3f}, give or take {own['error']:.3f}"
        said["in_words"][-1:-1] = [since_words(beside, came)]
        said |= {"since_written": beside, "word_today": now["word"], "ranking": then["ranking"]}
        if "needed_to_be_better" in then["ranking"]:
            said["ranking"]["needed_today"] = now["ranking"]["needed_to_be_better"]
        else:
            missing = _spoken(scorecard) - scorecard["span"]["sessions"]
            said["sessions_missing"] = max(0, missing)
    return said | common(scorecard, standing, shut, apart=("ranking",))


def stands_beside(scorecard: Mapping[str, Any], since: Since) -> dict[str, Any]:
    """What stands beside a model's word and never moves it: the days `since_written`, and from
    enough of them on how it ranked what followed on those it was judged on, with the error."""
    together = scorecard["ranking"]["sessions_together"]
    daily = scorecard["daily"]
    days = {
        day: ranked
        for day, ranked in zip(daily["sessions"], daily["ranking"], strict=True)
        if ranked is not None
    }
    said, own = judged_since(since, list(days), needed=spoken_from(together))
    if said["judged"] >= said["needed"]:
        ranked = np.asarray(list(days.values())[own], dtype=np.float64)
        error = error_of(ranked, together=together)
        said |= {"ranking": {"mean": float(ranked.mean()), "error": error}}
    return {"since_written": said}


def line_of(scorecard: Mapping[str, Any]) -> dict[str, Any]:
    """What `read_try` and `read_model` read of a scorecard: its name and its figures, and the
    readings of its days as months, with how the last six stand beside the days before them."""
    daily = scorecard["daily"]
    lanes = zip(daily["sessions"], daily["ranking"], daily["first_names"], strict=True)
    days = {day: (ic, np.nan if up is None else up) for day, ic, up in lanes if ic is not None}
    ranked = np.array([ic for ic, _ in days.values()], dtype=np.float64)
    before = ranked[:-LATELY]
    made = [fit["due"] for fit in scorecard.get("learned", {}).get("fits", ()) if fit["model"]]
    as_kept = ("name", "span", "ahead", "ranking", "lately", "first_names")
    return {part: scorecard[part] for part in as_kept} | {
        "names": scorecard["names_read"]["middle"],
        "days": len(days),
        "before": float(before.mean()) if before.size else None,
        "fades": _fades(ranked, scorecard["ranking"]["sessions_together"]),
        "trained": made[-1][:7] if made else None,
        "months": by_month(days),
    }


def read_try(
    scorecard: Mapping[str, Any], result: TryResult, *, files_then: int, files_now: int
) -> dict[str, Any]:
    """One line of a research, in the form a study's has (`study_tries`): the span a model was read
    on, the word it had when it was judged and the one it has today, and its `measure`, how its
    scores ranked what followed, with that in errors as `t` beside the mark it had to pass then
    and the one of today; and the ranking of its last six months. For one that did not run, what
    to change."""
    then = _read(scorecard, result.lead, result.error, files_then)
    span = scorecard["span"]
    said = {
        "kind": "model",
        "from": span["first"],
        "to": span["last"],
        "todays_members": on_todays_members(scorecard),
        "word": then["word"],
        "word_today": _read(scorecard, result.lead, result.error, files_now)["word"],
    }
    if result.lead is None:
        return said | {"failed": scorecard["failed"]}
    measure = {
        "metric": "ic_mean",
        "value": result.lead,
        "horizon_sessions": scorecard["ahead"],
    }
    if "needed_to_be_better" in then["ranking"]:
        measure |= {"mark": _bar(scorecard, files_then), "mark_today": _bar(scorecard, files_now)}
        if result.error:
            measure["t"] = result.lead / result.error
    return said | {"measure": measure, "lately": scorecard["lately"]["mean"]}


def read_model(line: Mapping[str, Any], *, files_now: int) -> dict[str, Any]:
    """A judged model, by its line (`line_of`), as a row of the page of models, in the form a
    trained one has there: how it ranked, what its first names earned, month by month, and whether
    it `holds`: better than luck by the files tried until today, and its last six months no worse
    than before by more than chance; on today's members nobody can tell, and it is
    `untold`. Its t is its ranking in the errors its own word is worked out from."""
    ranking, first, span = line["ranking"], line["first_names"], line["span"]
    said = Word(_read(line, ranking["mean"], ranking["error"], files_now)["word"])
    stands = {Word.BETTER: "holds", Word.UNTOLD: "untold"}.get(said)
    figures = {
        "ic": ranking["mean"],
        "ic_t": _in_errors(ranking["mean"], ranking["error"]),
        "excess": None if first is None else first["above_the_rest"],
        "excess_t": None if first is None else _in_errors(first["above_the_rest"], first["error"]),
        "standing": "unproven" if stands is None else "fading" if line["fades"] else stands,
    }
    return figures | {
        "name": line["name"],
        "start": span["first"],
        "end": span["last"],
        "record": figures
        | {part: line[part] for part in ("days", "names", "before", "trained", "months")}
        | {
            "horizon": line["ahead"],
            "start": span["first"],
            "end": span["last"],
            "recent": line["lately"]["mean"],
            "offered": None,
            "next": None,
            "tenths": [],
        },
    }


def _in_errors(mean: float, error: float | None) -> float | None:
    return mean / error if error else None


def _fades(ranked: FloatArray, together: int) -> bool:
    """Whether its last six months ranked worse than the days before by more than chance; never
    over too few of those, which no ranking called better has."""
    recent, before = ranked[-LATELY:], ranked[:-LATELY]
    if (error := error_of(before, together=together)) is None:
        return False
    # Six months hold too few runs for an error of their own: by it, luck alone called one model
    # in seven fading at 21 sessions ahead; by that of the days before, one in thirty.
    luck = error * float(np.sqrt(1 + before.size / recent.size))
    return bool(before.mean() - recent.mean() > CHANCE * luck)


def _spoken(scorecard: Mapping[str, Any]) -> int:
    return spoken_from(scorecard["ranking"]["sessions_together"])


def _bar(scorecard: Mapping[str, Any], files: int) -> float:
    together: int = scorecard["ranking"]["sessions_together"]
    return bar(files, scorecard["span"]["sessions"], together=together)


def _read(
    scorecard: Mapping[str, Any], mean: float | None, error: float | None, files: int
) -> dict[str, Any]:
    """The word a ranking gets once `files` were tried, and the ranking with the bar it stands
    against; alone where the span is too short to tell."""
    if mean is None:
        return {"word": Word.DID_NOT_RUN.value}
    sessions, together = scorecard["span"]["sessions"], scorecard["ranking"]["sessions_together"]
    todays = on_todays_members(scorecard)
    said = word(Lead(mean, error), files, sessions, todays_members=todays, together=together)
    shown = {"mean": mean}
    if said is not Word.TOO_SHORT and error is not None:
        shown |= {
            "error": error,
            "needed_to_be_better": _bar(scorecard, files) * error,
        }
    return {"word": said.value, "ranking": shown}


def _in_words(
    scorecard: Mapping[str, Any],
    standing: StandingResult,
    then: Mapping[str, Any],
    now: Mapping[str, Any],
) -> list[str]:
    """The scorecard in a few sentences, what a person asks first said first."""
    if standing.lead is None:
        failed = scorecard["failed"]
        return [f"It did not run: {failed['what']}. {failed['change']}."]
    span, ahead, names = scorecard["span"], scorecard["ahead"], scorecard["names_read"]
    needed = (
        f"as {counted_as(standing.files_then)} it needed"
        f" {then['ranking']['needed_to_be_better']:.3f}"
        if "needed_to_be_better" in then["ranking"]
        else ""
    )
    meant = {
        Word.BETTER: f"{needed}, so they say more than luck gives, {ONE_LIST}",
        Word.UNTOLD: f"{needed}, and they have that. {UNTOLD_SAID}"[:-1],
        Word.WORSE: "they pointed the wrong way by more than luck gives",
        Word.LUCK: f"{needed}, so they cannot be told from luck",
        Word.TOO_SHORT: "the span is too short to tell what that means",
    }[Word(then["word"])]
    chance = standing.chance
    foretold = (
        f"Before it ran it was given a {chance.given:.0%} chance to rank above zero, and it"
        f" {'did' if chance.came_true else 'did not'}."
    )
    first = scorecard["first_names"]
    of_names = " to ".join(str(count) for count in sorted({names["fewest"], names["most"]}))
    left_out = sum(scorecard["days_left_out"].values())
    sentences = [
        f"On {span['sessions']:,} days from {span['first']} to {span['last']} its scores were set"
        f" against what each name earned over the next {_sessions(ahead)}.",
        f"They ranked it by {standing.lead:.3f} on average, where 0 is no order and 1 a perfect"
        f" one: {meant}.",
        *([] if chance.score is None else [foretold]),
        *(
            []
            if first is None
            else [
                f"The {first['names']} names it put first earned"
                f" {100 * abs(first['above_the_rest']):.2f} points"
                f" {'more' if first['above_the_rest'] >= 0 else 'less'} than the rest over those"
                " sessions, before costs."
            ]
        ),
        f"Over its last {scorecard['lately']['sessions']} days the ranking was"
        f" {scorecard['lately']['mean']:.3f}.",
        *learned_words(scorecard),
        *read_words(scorecard),
        f"A day was read on {of_names} names; {left_out or 'no'} days were left out.",
        f"The prices after {span['prices_through']} were not used.",
    ]
    if now["word"] != then["word"]:
        sentences.insert(
            2,
            f"Now that {standing.files_now:,} files were tried, the same ranking reads:"
            f" {now['word']}.",
        )
    return sentences


def _sessions(ahead: int) -> str:
    return "session" if ahead == 1 else f"{ahead} sessions"


__all__ = ["LATELY", "line_of", "read_model", "read_scorecard", "read_try", "stands_beside"]
