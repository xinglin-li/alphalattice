import json
from pathlib import Path

import pytest

from alphalattice.kernel.execution.spawn import TreeMemory, TreeMemoryLimit

TEST_SOURCE = "src/alphalattice/kernel/execution/spawn.py"


@pytest.mark.proves("execution.an_ended_host_says_why_before_it_goes")
@pytest.mark.parametrize(
    ("mode", "measured", "recorded", "receipt_exhausted"),
    [
        ("enforce", 150, True, False),
        ("observe", 150, False, False),
        ("enforce", 100, False, False),
        ("enforce", 150, False, True),
    ],
    ids=("enforced-breach", "observed-breach", "at-the-budget", "receipt-out-of-memory"),
)
def test_an_enforced_breach_records_why_the_tree_ends(
    mode, measured, recorded, receipt_exhausted, tmp_path, monkeypatch
):
    """Only a breach that ends the tree writes the record its owner named, with the budget, the
    peak and the owner's fields, before the tree's end: a tree that holds its own process (the
    Host's) can answer nothing afterwards."""
    ended = tmp_path / "host.ended"
    memory = TreeMemory("host", 100, mode)
    memory.ended = (ended, {"pid": "4242"})
    if receipt_exhausted:

        def write_without_memory(*_args, **_kwargs):
            raise MemoryError

        with monkeypatch.context() as patches:
            patches.setattr(Path, "write_text", write_without_memory)
            assert memory.observe(measured)
        with pytest.raises(TreeMemoryLimit, match=r"spawn\.tree_memory_limit"):
            memory.check()
    else:
        assert memory.observe(measured) is recorded
    if not recorded:
        assert not ended.exists()
        return
    assert json.loads(ended.read_bytes()) == {
        "failure_code": "spawn.tree_memory_limit",
        "kind": "host",
        "budget_bytes": 100,
        "peak_bytes": 150,
        "pid": "4242",
    }
    assert [path.name for path in tmp_path.iterdir()] == ["host.ended"]  # whole, nothing partial
