from types import SimpleNamespace
from typing import Any, cast

import pytest

from alphalattice.foundation.feature_engine.publication.persistence import (
    group_admitted,
    group_complete,
)

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/publication/persistence.py"

_WIDTH = 466


def _writes(listings: int, sessions: int, factor_ids: tuple[str, ...] | None = None) -> list[Any]:
    rows = [{} for _ in range(sessions)]
    return [cast(Any, SimpleNamespace(rows=rows, factor_ids=factor_ids)) for _ in range(listings)]


@pytest.mark.proves("feature_engine.a_build_publishes_its_closure_once_per_bounded_group")
def test_a_daily_build_publishes_once_and_a_first_build_at_its_count_bound() -> None:
    """A Daily's group of new sessions holds every listing; a first build's full histories
    publish at eight listings, and a group past both bounds is refused."""
    daily = _writes(518, 1)
    assert not any(group_complete(daily[: n + 1], _WIDTH) for n in range(len(daily)))
    assert group_admitted(daily, _WIDTH)
    first = _writes(9, 504)  # two years of sessions per listing
    assert [group_complete(first[: n + 1], _WIDTH) for n in range(8)] == [False] * 7 + [True]
    assert group_admitted(first[:8], _WIDTH)
    assert not group_admitted(first, _WIDTH)
    # A subset rebuild's frames still hold the full axis, so they count at full width.
    assert group_complete(_writes(8, 504, factor_ids=("one",)), _WIDTH)
    # The group a build emits is admitted in whatever order an admitter sorts it.
    emitted = _writes(8, 240) + _writes(1, 400)
    assert not group_complete(emitted[:-1], _WIDTH)
    assert group_complete(emitted, _WIDTH)
    assert group_admitted(emitted, _WIDTH)
    assert group_admitted(emitted[::-1], _WIDTH)
    assert not group_admitted(_writes(1, 400) + _writes(9, 240), _WIDTH)
