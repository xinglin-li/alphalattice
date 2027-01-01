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
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any, Final

from alphalattice.capabilities.validation.chance import TOGETHER, bar, spoken_from
from alphalattice.foundation.data_layer.history_studies import Study, StudyMeasure
from alphalattice.investment.alpha_research.evaluation.metrics import HELD_NAMES
from alphalattice.investment.portfolio_strategy_lab.reporting.strategy_lead import Lead, Word, word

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


def in_words(
    lines: Iterable[Mapping[str, Any]], say: Callable[[str, Mapping[str, object]], str]
) -> list[str]:
    """What came of a study, as a person asks it: whether each score it tried says anything of
    what the names did next, as its line of a research reads today. One that did not
    record its count of sessions and how many its error kept together has no sentence.

    Args:
        lines: The study's lines, of `read_studies`.
        say: The words of a message by its key and what fills it.
    """
    said = []
    for line in lines:
        measure = line.get("measure", {})
        if "sessions" not in measure:
            continue
        now, ahead = Word(line["word_today"]), (measure["value"] or 0.0) > 0
        key = now.name.lower() if now is not Word.LUCK or ahead else "no_better"
        read = f"{measure['sessions']['read']:,}"
        sentences = [say(f"report.strategy.model_{key}", {"sessions": read})]
        if ahead and measure.get("first_names", 0.0) < 0:
            sentences.append(say("report.strategy.model_first_less", {"names": HELD_NAMES}))
        named = f"{line['candidate']}: " if "candidate" in line else ""
        said.append(named + " ".join(sentences))
    return said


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
    kept = measured["ic_t", ""].dims.get("sessions_together")
    together = TOGETHER if kept is None else int(kept)  # an old study keeps the bar it had
    missing = spoken_from(together) - sessions
    if t is not None and missing <= 0:
        then, now = (bar(count, sessions, together=together) for count in (tried, today))
        shown |= {"t": t, "mark": then, "mark_today": now}
    lead = Lead(0.0, None) if t is None else Lead(t, 1.0)
    said, says = (
        word(lead, count, sessions, adds=None, todays_members=True, together=together).value
        for count in (tried, today)
    )
    line: dict[str, Any] = {"word": said, "word_today": says, "measure": shown}
    if kept is None or counted is None:
        return line
    scored = measured.get(("n_obs", "scored"))
    shown["sessions"] = {
        "read": sessions,
        "of": None if scored is None or scored.value is None else int(scored.value),
        "names_at_least": counted.dims.get("names_at_least"),
        "together": together,
    }
    if (held := measured.get(("held_excess", ""))) is not None and held.value is not None:
        shown["first_names"] = held.value
    return line | ({"sessions_missing": missing} if missing > 0 else {})


__all__ = ["NOT_MEASURED", "in_words", "read_studies"]
