"""Separate the dates a declared language model could have read from the dates that can judge it."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
from numpy.typing import NDArray

from alphalattice.capabilities.validation.chance import kept_together, spoken_from
from alphalattice.kernel.clock import utc_now
from alphalattice.protocols.plugin_contract.readers import ModelOrigin, NotHeld
from alphalattice.protocols.plugin_contract.tool import Say

from . import blocks
from .frame import Table

type Mask = NDArray[np.bool_]
type Result = Callable[[Mask], blocks.Told]


@dataclass(frozen=True, slots=True)
class Windows:
    """One cutoff, shared by the two result windows of a test or sort."""

    origin: ModelOrigin
    through: Mask
    sessions: NDArray[np.datetime64]
    session_after: Callable[[date, int], date]

    @classmethod
    def of(
        cls, found: Table, origin: ModelOrigin, session_after: Callable[[date, int], date]
    ) -> Windows:
        """Place the cutoff on the exact formation-session axis."""
        return cls(
            origin,
            found.sessions <= np.datetime64(origin.knowledge_ends),
            found.sessions,
            session_after,
        )

    def answer(
        self,
        before: blocks.Told,
        after: blocks.Told,
        usable: Mask,
        spans: int,
        *,
        say: Say,
        look: Callable[[int], int],
    ) -> Callable[[], dict[str, Any]]:
        """Only the later window can spend a look or return a verdict."""
        prior = int(np.count_nonzero(usable & self.through))
        later = int(np.count_nonzero(usable & ~self.through))
        needed = max(blocks.JUDGED_FROM, spoken_from(kept_together(spans)))
        missing = max(0, needed - later)
        retry_on = (
            self.session_after(
                max(utc_now().date(), self.sessions[-1].item(), self.origin.knowledge_ends),
                missing + spans,
            )
            if missing
            else None
        )

        def told() -> dict[str, Any]:
            historical = {
                "days": prior,
                "detail": say("model_through_knowledge"),
                **looked_back(before(1)),
            }
            clean = after(look(spans)) if not missing else looked_back(after(1))
            later_result = {
                "days": later,
                "detail": (
                    say("model_after_knowledge_short", missing=missing, retry_on=retry_on)
                    if missing
                    else say("model_after_knowledge")
                ),
                **clean,
            }
            if retry_on is not None:
                later_result |= {"missing_days": missing, "retry_on": retry_on}
            return {
                "made_by": self.origin.wire(),
                "through_knowledge": historical,
                "after_knowledge": later_result,
            }

        return told

    def prepare(
        self,
        result: Result,
        usable: Mask,
        spans: int,
        *,
        say: Say,
        look: Callable[[int], int],
    ) -> Callable[[], dict[str, Any]]:
        """Build the two measurements with the same rule before counting a look."""
        return self.answer(
            _available(result, self.through),
            _available(result, ~self.through),
            usable,
            spans,
            say=say,
            look=look,
        )


def masked(found: Table, names: Sequence[str], selected: Mask) -> Table:
    """Leave the axis and shape alone while restricting the inputs to these formation days."""
    return found.with_panels(
        {
            name: (np.where(selected[:, None], found.panel(name), np.nan), found.column(name))
            for name in dict.fromkeys(names)
        }
    )


def _available(result: Result, selected: Mask) -> blocks.Told:
    if selected.any():
        try:
            return result(selected)
        except NotHeld as error:
            if str(error) not in {"table.one_side", "table.too_short"}:
                raise
    return lambda _: {}


def looked_back(value: Mapping[str, Any]) -> dict[str, Any]:
    """A block's figures without a verdict, or the bar one would be given by."""

    def plain(one: Any) -> Any:
        if isinstance(one, blocks.Mean):
            told = {"value": one.value, "error": one.error, "days": one.days}
            return told if one.names is None else told | {"names_a_day": one.names}
        if isinstance(one, Mapping):
            return {
                key: plain(item)
                for key, item in one.items()
                if key not in {"stands", "bar", "would_have_seen"}
            }
        if isinstance(one, (list, tuple)):
            return [plain(item) for item in one]
        return one

    told: dict[str, Any] = plain(value)
    return told
