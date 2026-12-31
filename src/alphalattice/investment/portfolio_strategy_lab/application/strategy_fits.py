"""What a file has learned: its fits in their order, and the one in use on a day.

`make_fit` is the one road to a fit, for a judged run and for a live day alike: the same past days
in a child of its own give the same bytes. What it returned is never opened here. It is bytes with
a hash, and the later children of the same file are the only ones that read them.

A fit is due on the first day a file is asked for, and then at the pace the file names, each made
on its own day with what that day reads (`strategy_training`), the missed ones too. One that fails
for the file's own reasons keeps the last result in use, and is tried again on the next day a fit
is due: the same past days would fail again before that. With no earlier result there is nothing to
hold, and the file is refused. A want of this computer's is no failed fit: it stops the run, and
the fit is still due when the run goes on.
"""

from __future__ import annotations

import base64
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any, Final

from alphalattice.capabilities.domain_contracts.environment import recorded_environment
from alphalattice.capabilities.domain_contracts.host_stop import checkpoint
from alphalattice.control.task_control.authored_file import AuthoredFile, refusal_words
from alphalattice.control.task_control.file_exam import Asked
from alphalattice.control.task_control.strategy_child import NO_ROOM, UNHELD
from alphalattice.control.task_control.strategy_guard import FIT, StrategyRefused
from alphalattice.control.task_control.strategy_learning import PastDays
from alphalattice.control.workspace_runtime.verified_facts import verified_body
from alphalattice.foundation.feature_engine.runtime.strategy_days import StrategyDay
from alphalattice.kernel.identity import (
    blake3_digest,
    canonical_json,
    identity_blake3,
    tagged_blake3,
)

_LIBRARIES: Final = ("numpy", "pandas", "scikit-learn", "scipy", "statsmodels")
WANTS: Final = frozenset({NO_ROOM, UNHELD})
"""Refusals that say what this computer lacks and nothing of the file."""


@dataclass(frozen=True, slots=True)
class Fit:
    """One fit that was due, and what came of it."""

    due: date
    model: str | None = None
    """What it returned, by its hash; None when it failed."""
    key: str | None = None
    """Everything it follows from: the file, the runtime, the day, its past days' bytes, and which
    version of each input they were read from."""
    first: date | None = None
    last: date | None = None
    """The past days it learned from."""
    rows: int = 0
    left_out: int = 0
    """The names, day by day, whose return was not known by then, or never came."""
    failed: Mapping[str, str] | None = None
    """What the file did wrong, as a refusal says it."""
    tuning: Mapping[str, Any] | None = None
    """The fit's own validation results, kept only for a file that reports them."""
    tuned_on: date | None = None
    """When those settings were chosen, including for a refit that uses them again."""

    def document(self) -> dict[str, Any]:
        """The fit as JSON keeps it."""
        return {
            name: value.isoformat() if isinstance(value, date) else value
            for name, value in asdict(self).items()
            if value is not None or name not in {"tuning", "tuned_on"}
        }

    @classmethod
    def read(cls, document: Mapping[str, Any]) -> Fit:
        """The fit a document holds."""
        days = {name: document[name] for name in ("due", "first", "last")}
        if "tuned_on" in document:
            days["tuned_on"] = document["tuned_on"]
        read = {name: day and date.fromisoformat(day) for name, day in days.items()}
        return cls(**(dict(document) | read))


@dataclass(frozen=True, slots=True)
class Learned:
    """What an earlier run of the same file ended with, for the next to go on from."""

    due: date
    """The last day a fit was due, made or failed: the next is counted from it."""
    fit: Fit
    """The one in use."""
    model: bytes

    def document(self) -> dict[str, Any]:
        """It as JSON keeps it, what the fit returned in letters."""
        model = base64.b64encode(self.model).decode()
        return {"due": self.due.isoformat(), "fit": self.fit.document(), "model": model}

    @classmethod
    def read(cls, document: Mapping[str, Any]) -> Learned:
        """What a document holds.

        Raises:
            ValueError: Its bytes are not the ones the fit returned.
        """
        fit, given = Fit.read(document["fit"]), base64.b64decode(document["model"], validate=True)
        model = verified_body(given, fit.model, form="raw")
        if model is None:
            raise ValueError("strategy_judge.kept_fit_changed")
        return cls(date.fromisoformat(document["due"]), fit, model)


@dataclass(frozen=True, slots=True)
class Learning:
    """What a run of a file that learns needs besides its days."""

    due: Sequence[date]
    """Every day a fit is due in the run, in order."""
    past: Callable[[Sequence[date]], Iterator[tuple[StrategyDay, PastDays]]]
    """Reads each due day it is given, with what its fit learns from."""
    before: Learned | None = None
    held_from: date | None = None
    """The first session of a tuned judgement, which holds its settings for the whole span."""


def runtime() -> dict[str, object]:
    """What gives equal fits equal bytes: this Python, these libraries and this machine's kind."""
    return recorded_environment(_LIBRARIES)


def make_fit(
    file: AuthoredFile,
    day: StrategyDay,
    past: PastDays,
    scratch: Path,
    *,
    child: Callable[[bytes, Path], Asked],
    held_from: date | None = None,
    fixed: Fit | None = None,
) -> tuple[Fit, bytes]:
    """Ask a file what it learns by a day, in a child of its own.

    Args:
        file: The checked file.
        day: The day the fit is due, as it was known then.
        past: What it learns from.
        scratch: The folder the child keeps its own in.
        child: Runs the file, behind its guard (`strategy_child.StrategyChild`).
        held_from: The first session of a judgement that keeps its first search.
        fixed: The search whose settings this later judged fit uses.

    Returns:
        The fit, and what the file returned: bytes for a later child of the same file alone.

    Raises:
        StrategyRefused: What the file did wrong, with the day; or what this computer lacks.
    """
    try:
        with past.written(scratch) as table:
            key = {
                "file": file.hash,
                "runtime": runtime(),
                "day": blake3_digest(day.table.message(0, {})),
                "past": table.digest,
                "revisions": [asdict(day.revisions), past.revisions],
            }
            if fixed is not None:
                assert fixed.tuning is not None
                settings = fixed.tuning["chosen"]
                key["fixed_settings"] = settings
                table = replace(table, header=dict(table.header) | {"fixed_settings": settings})
            with child(file.source, scratch) as fitting:
                model = fitting.fit(day.table, table)
            tuning = fixed.tuning if fixed is not None else getattr(fitting, "fit_tuning", None)
            if held_from is not None and tuning is None:
                raise StrategyRefused(
                    FIT, "the first judged fit needs to report its chosen settings"
                )
    except StrategyRefused as refused:
        refused.day = day.table.day
        raise
    return (
        Fit(
            due=day.table.day,
            model=blake3_digest(model),
            key=tagged_blake3(identity_blake3(canonical_json(key).encode())),
            first=past.sessions[0],
            last=past.sessions[-1],
            rows=past.rows,
            left_out=past.left_out,
            tuning=tuning,
            tuned_on=None if tuning is None else fixed.due if fixed is not None else day.table.day,
        ),
        model,
    )


class RunFits:
    """The fits of one run, made in order before its first day is asked, and the one in use on
    each day."""

    def __init__(
        self,
        file: AuthoredFile,
        learning: Learning,
        fits: Sequence[Fit],
        read: Callable[[str], bytes],
        keep: Callable[[Fit, bytes | None], None],
    ) -> None:
        """Bind a run's fits.

        Args:
            file: The checked file.
            learning: When its fits are due, and what they learn from.
            fits: Those an earlier start of the run made.
            read: Reads what a kept fit returned, by its hash.
            keep: Keeps a fit, with what it returned, before the next is made.
        """
        self._file, self._learning = file, learning
        self.made = list(fits)
        """Every fit so far, the failed ones too."""
        self._read, self._keep = read, keep
        self._held: tuple[str, bytes] | None = None
        """The last result read."""

    def make(self, scratch: Path, child: Callable[[bytes, Path], Asked]) -> None:
        """Make every fit still due.

        Raises:
            StrategyRefused: The first fit failed, or this computer lacks what a fit needs.
            HostStopping: The Host stops; every fit made so far is kept.
        """
        owed = self._learning.due[len(self.made) :]
        if not owed:
            return
        for day, past in self._learning.past(owed):
            checkpoint()
            model: bytes | None = None
            try:
                held_from = self._learning.held_from
                fixed = self.made[0] if held_from is not None and self.made else None
                fit, model = make_fit(
                    self._file, day, past, scratch, child=child, held_from=held_from, fixed=fixed
                )
            except StrategyRefused as refused:
                if refused.code in WANTS or self._in_use(day.table.day) is None:
                    raise
                words = refusal_words(refused, f"{self._file.name}'s file", self._file.kind)
                fit = Fit(day.table.day, failed=words)
            self._keep(fit, model)
            self.made.append(fit)

    def on(self, day: date) -> bytes:
        """What the last fit made by a day returned."""
        fit = self._in_use(day)
        assert fit is not None and fit.model is not None  # the first fit is made before any day
        before = self._learning.before
        if before is not None and fit is before.fit:
            return before.model
        if self._held is None or self._held[0] != fit.model:
            self._held = fit.model, self._read(fit.model)
        return self._held[1]

    def _in_use(self, day: date) -> Fit | None:
        before = self._learning.before
        made = (fit for fit in reversed(self.made) if fit.model is not None and fit.due <= day)
        return next(made, None if before is None else before.fit)

    def learned(self) -> Learned:
        """What the run ends with, for the next to go on from."""
        before = self._learning.before
        last = self.made[-1].due if self.made or before is None else before.due
        in_use = self._in_use(last)
        assert in_use is not None
        return Learned(last, in_use, self.on(last))

    def document(self) -> dict[str, Any]:
        """The run's fits for its scorecard, and how the file learns."""
        learns = self._file.learns
        assert learns is not None
        return {
            "every": learns.every,
            "sessions": learns.sessions,
            "ahead": learns.ahead,
            "fits": [fit.document() for fit in self.made],
        }


__all__ = [
    "Fit",
    "Learned",
    "Learning",
    "RunFits",
    "make_fit",
    "runtime",
]
