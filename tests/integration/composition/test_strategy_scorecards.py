"""What each version of a research is called."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.control.product_host.composition import strategy_scorecards

TEST_SOURCE = "src/alphalattice/control/product_host/composition/strategy_scorecards.py"


@pytest.mark.proves("composition.versions_of_one_label_go_by_their_own_names")
def test_versions_that_share_a_label_go_by_what_tells_them_apart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """By the name each file gives itself, else by what was changed in it; one alone under its
    label keeps it. A line of ours is in words in each."""
    own = {"a": "Winners", "b": "Losers", "c": "Copied", "d": "Copied, HOLD 30"}

    def kept_file(workspace: Path, file: str | None, kind: object) -> object:
        return SimpleNamespace(name=own[file]) if file in own else None

    monkeypatch.setattr(strategy_scorecards, "kept_file", kept_file)

    def called(*versions: tuple[str, str]) -> list[str | None]:
        changes = [None, "HOLD: 20 → 30."][: len(versions)]
        return strategy_scorecards.version_names(Path(), versions, lambda: changes)

    assert called(("momentum", "a"), ("momentum", "b")) == ["Winners", "Losers"]
    assert called(("momentum", "c"), ("momentum", "c")) == ["Copied", "Names held: 20 → 30"]
    assert called(("momentum", "a"), ("HOLD 30", "d")) == ["momentum", "Holds 30"]
    assert called(("x", "c"), ("x", "d")) == ["Copied", "Copied, holds 30"]
