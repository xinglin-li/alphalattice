"""What is told of the scripts an agent ran, from the rows and the bodies that are left."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.foundation.data_layer import scripts

TEST_SOURCE = "src/alphalattice/foundation/data_layer/scripts.py"


@pytest.mark.proves("data_layer.a_run_whose_texts_were_let_go_is_still_told")
def test_a_run_whose_texts_were_let_go_still_says_how_it_ended(tmp_path: Path) -> None:
    """A body no one holds is gone and its run is told without it; the file's own text is told
    only where it is asked for."""
    (tmp_path / "blobs").mkdir()
    for name in ("code-a", "print-a"):
        (tmp_path / "blobs" / name).write_text(name, encoding="utf-8")
    rows = [
        ("a", "a.py", "code-a", 0, "print-a", 1, 2, 3),
        ("b", "b.py", "code-b", 1, "print-b", 4, 5, 0),
        ("c", "c.py", "code-a", None, None, 6, None, 1),
    ]
    log: Any = SimpleNamespace(read=lambda _asked, _named: rows)

    told = scripts.runs(log, tmp_path, "w1", ["a", "b", "c"], code=True)
    page = scripts.runs(log, tmp_path, "w1", ["a", "b", "c"], code=False)

    assert [(one["code"], one["printed"], one["exit_code"], one["calls"]) for one in told] == [
        ("code-a", "print-a", 0, 3),
        (None, None, 1, 0),
        ("code-a", None, None, 1),
    ]
    assert [one["printed"] for one in page] == ["print-a", None, None]
    assert not any("code" in one for one in page)
