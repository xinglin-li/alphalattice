"""A goal's entries are read once a process, and one that changed since is read again."""

from pathlib import Path
from uuid import UUID

import pytest

from alphalattice.control.product_host.publication.goals import GoalStore

TEST_SOURCE = "src/alphalattice/control/product_host/publication/goals.py"


@pytest.mark.proves("product_host.a_goals_entry_is_read_once")
def test_an_entry_is_read_once_and_what_changed_since_is_seen(tmp_path, monkeypatch):
    """Whichever store asks: only an entry not read before is opened, one that is gone, restored
    or damaged is noticed, and no answer shares what another may change. It crosses the store's own
    folder, whose module a unit case may not bring."""
    goal, opened, read = UUID(int=1), [], Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda path: opened.append(path.name) or read(path))
    stores = [GoalStore(tmp_path / "artifacts", "workspace") for _ in range(2)]

    def asked(store=0, goal=goal):
        opened.clear()
        return list(stores[store].attributed(goal)), sorted(opened)

    assert asked() == ([], [])
    entries = [{"n": 0, "held": ["a"]}, {"n": 1, "said": "\u590d\u6838"}]
    for entry in entries:
        stores[0].attribute(goal, entry)
    names = [f"{place:08d}.json" for place in range(4)]
    assert asked() == (entries, names[:2])
    asked()[0][0]["held"].append("changed by its reader")
    assert asked(store=1) == (entries, []), "another store of the workspace has them too"
    stores[1].attribute(goal, {"n": 2})
    assert asked() == ([*entries, {"n": 2}], names[2:3])
    assert asked(goal=UUID(int=2)) == ([], [])
    elsewhere = GoalStore(tmp_path / "another", "workspace")
    elsewhere.attribute(goal, {"n": 9})
    assert elsewhere.attributed(goal) == ({"n": 9},), "a goal's entries are its workspace's own"

    folder = stores[0].content.root / "attribution" / str(goal)
    (folder / names[0]).unlink()
    assert asked() == ([entries[1], {"n": 2}], [])
    (folder / names[1]).write_text('{"n": "restored"}', encoding="utf-8")
    assert asked() == ([{"n": "restored"}, {"n": 2}], names[1:2])
    for damaged in ('{"n": 1', "[]", '{"n": 1}, {"n": 2}'):
        (folder / names[1]).write_text(damaged, encoding="utf-8")
        for _ in range(2):
            with pytest.raises(ValueError, match=r"^goal\.attribution_invalid$"):
                asked()
