"""Integration only by the layer contract on composition modules: no process, database or I/O."""

from __future__ import annotations

import pytest

from alphalattice.control.product_host.composition import application_session as session

TEST_SOURCE = "src/alphalattice/control/product_host/composition/application_session.py"


@pytest.mark.proves("composition.no_task_left_releases_parsed_trees")
def test_no_task_left_releases_the_parsed_trees(monkeypatch: pytest.MonkeyPatch) -> None:
    """With no Task left, the Host lets go of its parsed source trees beside its idle readers."""
    released: list[str] = []
    monkeypatch.setattr(session.TASK_LEASES, "widest", lambda: None)
    monkeypatch.setattr(session, "clear_reader_threads", lambda: None)
    monkeypatch.setattr(session, "release_idle_workspace_databases", lambda: None)
    monkeypatch.setattr(session, "release_parsed_trees", lambda: released.append(""))
    session._apply_task_reader_policy()
    assert released == [""]
