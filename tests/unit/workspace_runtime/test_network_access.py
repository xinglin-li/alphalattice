"""The workspace network control reads closed on anything its writer does not write."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from alphalattice.control.workspace_runtime.network_access import (
    CONTROL_PATH,
    network_access,
    set_network_access,
    standing_access,
)

TEST_SOURCE = "src/alphalattice/control/workspace_runtime/network_access.py"


@pytest.mark.proves("workspace_runtime.network_control_obeys_the_operator_switch")
def test_the_written_control_opens_and_closes_the_network(tmp_path: Path) -> None:
    """The written network control obeys the operator's switch."""

    now = datetime.now(UTC)
    assert network_access(tmp_path, environment={}, now=now).decided_by == "DEFAULT"
    set_network_access(tmp_path, enabled=True, now=now)
    assert network_access(tmp_path, environment={}, now=now).allowed
    switch = {"ALPHALATTICE_NETWORK_DISABLED": "1"}
    assert not network_access(tmp_path, environment=switch, now=now).allowed
    set_network_access(tmp_path, enabled=False, now=now)
    assert not network_access(tmp_path, environment={}, now=now).allowed


@pytest.mark.proves("workspace_runtime.network_control_reads_closed_on_any_other_document")
@pytest.mark.parametrize(
    "document",
    [
        "[]",
        '"open"',
        "7",
        "null",
        json.dumps({"schema": "network-access", "version": 999, "network_enabled": True}),
        json.dumps({"schema": "network-access", "version": True, "network_enabled": True}),
        json.dumps({"schema": "network-access", "version": "1", "network_enabled": True}),
        json.dumps({"schema": "network-access", "network_enabled": True}),
        json.dumps({"schema": "network-access", "version": 1, "network_enabled": 1}),
        json.dumps({"schema": "other", "version": 1, "network_enabled": True}),
        json.dumps({"schema": "network-access", "version": 2, "network_enabled": True}),
        json.dumps(
            {
                "schema": "network-access",
                "version": 2,
                "network_enabled": True,
                "delegation": "first-use-goal:x",
                "until": "2999-01-01T00:00:00",
            }
        ),
        json.dumps(
            {"schema": "network-access", "version": 1, "network_enabled": True, "hosts": ["*"]}
        ),
        "{not json",
    ],
    ids=[
        "array",
        "string",
        "number",
        "null",
        "version-999",
        "version-bool",
        "version-string",
        "no-version",
        "enabled-not-bool",
        "other-schema",
        "version-2-undelegated",
        "version-2-delegated",
        "version-1-with-hosts",
        "not-json",
    ],
)
def test_anything_but_a_version_one_mapping_with_a_boolean_reads_closed(
    tmp_path: Path, document: str
) -> None:
    """regression (OP5): a JSON array raised AttributeError and version 999 with
    ``network_enabled: true`` opened the network; each reads as the control, closed."""

    path = tmp_path / CONTROL_PATH
    path.parent.mkdir(parents=True)
    path.write_text(document, encoding="utf-8")
    access = network_access(tmp_path, environment={}, now=datetime.now(UTC))
    assert access.decided_by == "WORKSPACE_CONTROL" and not access.allowed


@pytest.mark.proves("workspace_runtime.network_control_obeys_the_operator_switch")
def test_the_persons_standing_setting_is_compared_and_answered_from_one_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """regression: a repeated yes read the control once to compare it and again to answer."""

    now = datetime(2026, 9, 11, tzinfo=UTC)
    switch = {"ALPHALATTICE_NETWORK_DISABLED": "1"}
    set_network_access(tmp_path, enabled=True, now=now)
    reads: list[Path] = []
    read_text = Path.read_text

    def counted(path: Path, *args: Any, **kwargs: Any) -> str:
        reads.append(path)
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", counted)
    held = standing_access(tmp_path, enabled=True, now=now, environment=switch)
    assert reads == [tmp_path / CONTROL_PATH]
    # The setting stands, and the answer still names the switch that holds the network now.
    assert held is not None and held.decided_by == "OPERATOR_OFFLINE_SWITCH" and not held.allowed
    assert standing_access(tmp_path, enabled=False, now=now, environment={}) is None
    (tmp_path / CONTROL_PATH).unlink()
    set_network_access(
        tmp_path, enabled=True, delegation="first-use-goal:g", until=now + timedelta(1), now=now
    )
    assert standing_access(tmp_path, enabled=True, now=now, environment={}) is None


@pytest.mark.proves("workspace_runtime.network_delegation_holds_until_its_end")
def test_a_delegated_setting_holds_until_its_end_with_no_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """regression (a QA Host's past clock): a delegation holds until its end on the Host's clock."""

    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    end = datetime(2026, 9, 11, tzinfo=UTC)
    host = end - timedelta(hours=1)
    set_ = set_network_access(
        tmp_path, enabled=True, delegation="first-use-goal:g", until=end, now=host
    )
    before = network_access(tmp_path, environment={}, now=end - timedelta(seconds=1))
    after = network_access(tmp_path, environment={}, now=end + timedelta(hours=1))
    assert set_.allowed and before.allowed and not after.allowed
    with pytest.raises(TypeError):
        network_access(tmp_path, environment={})
    assert before.body()["set_by"] == {"delegation": "first-use-goal:g", "until": end.isoformat()}
    # The operator's switch decides, and who set the control is still named.
    held = network_access(tmp_path, environment={"ALPHALATTICE_NETWORK_DISABLED": "1"}, now=end)
    assert held.decided_by == "OPERATOR_OFFLINE_SWITCH" and held.body()["set_by"]
    set_network_access(tmp_path, enabled=True, now=host)
    assert network_access(tmp_path, environment={}, now=end + timedelta(days=9)).allowed
    assert "set_by" not in network_access(tmp_path, environment={}, now=host).body()
