"""What a request for a strategy's days is told when it cannot be given."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from alphalattice.control.product_host.composition import strategy_day_operations

TEST_SOURCE = "src/alphalattice/control/product_host/composition/strategy_day_operations.py"


@pytest.mark.proves("composition.a_refused_export_says_what_is_in_its_way")
@pytest.mark.parametrize(
    ("first", "code"),
    [
        pytest.param("2025-02-30", "strategy_days.day_invalid", id="no-such-day"),
        pytest.param("2025-02-03", "strategy_days.workspace_not_prepared", id="nothing-prepared"),
    ],
)
def test_a_refused_export_says_what_is_in_its_way(tmp_path: Path, first: str, code: str) -> None:
    call = SimpleNamespace(
        request=SimpleNamespace(first_day=first, last_day="2025-02-28"),
        operations=SimpleNamespace(workspace_session=SimpleNamespace(workspace=tmp_path)),
    )

    answer = strategy_day_operations.route(cast(Any, call))

    assert (answer["status"], answer["failure_code"]) == ("REFUSED", code)
    assert list(tmp_path.iterdir()) == []
    if code == "strategy_days.workspace_not_prepared":  # what brings a list, and the way without
        ways = answer["next_commands"]
        assert "first-use prepare" in ways["bring_a_list"]
        assert "strategy check returns.csv" in ways["or_test_your_own_returns"]
        assert "--tries 1" not in ways["or_test_your_own_returns"], "the count is the person's"
        assert all(f"next_commands.{way}" in answer["detail"] for way in ways)
