"""An attached Host's library warnings go to its log, never the person's terminal."""

from __future__ import annotations

import warnings

import pytest

from alphalattice.capabilities.domain_contracts import spawn

TEST_SOURCE = "src/alphalattice/capabilities/domain_contracts/spawn.py"


@pytest.mark.proves("domain_contracts.host_warnings_go_to_its_log")
@pytest.mark.parametrize(
    ("category", "text"),
    [
        pytest.param(
            UserWarning,
            "Arrow output on a DB-API result makes an extra copy",
            id="duckdb's copy notice",
        ),
        pytest.param(RuntimeWarning, "Mean of empty slice", id="numpy's empty slice"),
        pytest.param(
            RuntimeWarning, "Degrees of freedom <= 0 for slice.", id="numpy's degrees of freedom"
        ),
    ],
)
def test_a_routed_warning_reaches_the_hosts_log_and_not_its_terminal(
    tmp_path, monkeypatch, capsys, category, text
):
    """While a Host routes them, a library warning is appended to its log and never printed;
    its pool workers are told the same log; as the Host ends, the display is given back."""
    monkeypatch.setattr(spawn.tempfile, "tempdir", str(tmp_path))
    shown = warnings.showwarning
    log = spawn.route_warnings()
    try:
        assert log is not None and log.parent == tmp_path
        warnings.showwarning(text, category, "library.py", 7)
        assert spawn._warnings_log == log
    finally:
        spawn.route_warnings(False)
    assert f"library.py:7: {category.__name__}: {text}" in log.read_text(encoding="utf-8")
    assert capsys.readouterr().err == ""
    assert warnings.showwarning is shown and spawn._warnings_log is None
