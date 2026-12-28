"""What a table's name stands for, from what the log holds of it (data_layer.tables)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import tables

TEST_SOURCE = "src/alphalattice/foundation/data_layer/tables.py"
STEPS = {"from": "SELECT * FROM price", "steps": [{"do": "sort", "by": "x"}]}


@pytest.mark.proves("data_layer.a_name_stands_for_the_steps_that_made_its_table")
def test_a_name_takes_the_same_steps_again_and_refuses_others(tmp_path):
    """Whatever order the steps' own parts come in, and with its body gone."""
    text = json.dumps({"steps": STEPS, "card": []})
    log = SimpleNamespace(
        read=lambda sql, _args: (
            [("a1", None, 3, "c", text, None, 1, False)] if "event_text" in sql else [("gone",)]
        )
    )
    assert tables.held(log, tmp_path, "w1", "gaps").body is None
    turned = {"steps": [{"by": "x", "do": "sort"}], "from": "SELECT * FROM price"}
    tables.require_name(log, tmp_path, "w1", "gaps", turned)
    with pytest.raises(DataError, match="made by other steps") as refused:
        tables.require_name(log, tmp_path, "w1", "gaps", STEPS | {"steps": []})
    assert refused.value.failure.code == "table.name_taken"
