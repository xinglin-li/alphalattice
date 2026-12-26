"""A research's studies as its tries: each with its own measure and the mark that had to pass.

A study's score is measured by how it ranked the returns that followed. Its `t` is that measure in
errors above zero, and the mark it must pass rises with the tries of its own question: the idea it
was run for, else its method on its list. A judged file's mark counts the files of the whole store
(`strategy_scorecard.read_try`), so neither count ever raises the other's.

A study ranks the past days of today's list, and its log says nothing else, so none is called
better (`strategy_lead`).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Final

from alphalattice.foundation.data_layer.history_studies import Study, StudyMeasure
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import (
    SPOKEN_FROM,
    Lead,
    Word,
    bar,
    word,
)

NOT_MEASURED: Final = "not measured"
"""What stands for a word where a study that ended kept no measure."""
_ENDED: Final = frozenset({"completed", "failed"})


def read_studies(studies: Sequence[Study]) -> list[dict[str, Any]]:
    """Each study as lines of a research, in the order asked: one a candidate it studied.

    A study that has not ended, or that a person stopped, has its state and no word, and raises no
    mark. One that ended has the word it earned then and the one it has today, now that its
    question has all its tries.
    """
    tried: Counter[tuple[str | None, ...]] = Counter()
    today: Counter[tuple[str | None, ...]] = Counter()
    for study in studies:
        if study.state in _ENDED:
            today[_question(study)] += max(1, len(_ranked(study.measures)))
    lines = []
    for study in studies:
        said = {
            "trial": study.trial_id,
            "method": study.method,
            "list": study.universe,
            "from": study.valid_from,
            "to": study.valid_to,
            "idea": study.idea,
            "state": study.state,
        }
        if study.state not in _ENDED:
            lines.append(said)
            continue
        question = _question(study)
        ranked = _ranked(study.measures)
        for candidate in sorted(ranked) or [""]:
            measured = ranked.get(candidate)
            tried[question] += 1
            line = said | ({"candidate": candidate} if candidate else {})
            if study.state == "failed":
                failed = Word.DID_NOT_RUN.value
                lines.append(line | {"word": failed, "word_today": failed})
            elif measured is None:
                lines.append(line | {"word": NOT_MEASURED, "word_today": NOT_MEASURED})
            else:
                lines.append(line | _measured(measured, tried[question], today[question]))
    return lines


def measured(tries: Iterable[Mapping[str, Any]]) -> int:
    """How many lines of a research came to a result this folder can read. One still open, one
    that did not run and one whose scorecard is in another folder have none."""
    return sum(one.get("word") not in {None, Word.DID_NOT_RUN, NOT_MEASURED} for one in tries)


def _question(study: Study) -> tuple[str | None, ...]:
    return (study.question,) if study.question else (study.method, study.universe)


def _ranked(
    measures: Iterable[StudyMeasure],
) -> dict[str, dict[tuple[str, str], StudyMeasure]]:
    """The measures of the names each candidate's score chose from, by the measure and the
    sessions it counts; a candidate whose ranking was not measured is not there."""
    found: dict[str, dict[tuple[str, str], StudyMeasure]] = {}
    for one in measures:
        if one.dims.get("names") == "ranked":
            studied = found.setdefault(str(one.dims.get("candidate", "")), {})
            studied[one.metric, str(one.dims.get("sessions", ""))] = one
    return {name: of for name, of in found.items() if {("ic_mean", ""), ("ic_t", "")} <= of.keys()}


def _measured(
    measured: Mapping[tuple[str, str], StudyMeasure], tried: int, today: int
) -> dict[str, Any]:
    """A study's measure and words as try number `tried` of its question, of `today` in all."""
    mean, t = measured["ic_mean", ""], measured["ic_t", ""].value
    counted = measured.get(("n_obs", "counted"))
    sessions = 0 if counted is None or counted.value is None else int(counted.value)
    shown = {
        "metric": mean.metric,
        "value": mean.value,
        "horizon_sessions": mean.dims["horizon_sessions"],
    }
    if t is not None and sessions >= SPOKEN_FROM:
        shown |= {"t": t, "mark": bar(tried, sessions), "mark_today": bar(today, sessions)}
    lead = Lead(0.0, None) if t is None else Lead(t, 1.0)
    then, now = (word(lead, count, sessions, todays_members=True).value for count in (tried, today))
    return {"word": then, "word_today": now, "measure": shown}


__all__ = ["NOT_MEASURED", "read_studies"]
