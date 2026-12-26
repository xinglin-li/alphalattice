"""Each native gate's verdict comes from one leg's own graded results, by the lane's rules."""

import hashlib
import json

import pytest

from devtools.evaluation.leg_report import GRADES, day_table, gate_verdicts

TEST_SOURCE = "src/devtools/evaluation/leg_report.py"
pytestmark = pytest.mark.proves("evaluation.native_gate_verdicts_follow_the_release_lane_rules")
SHA = "a" * 40


@pytest.mark.proves("evaluation.a_real_uses_report_reads_its_days_own_records")
@pytest.mark.parametrize("close", ["Host proved stopped: True", "Host proved stopped: False"])
def test_a_real_uses_table_reads_each_days_own_report_whatever_its_close(tmp_path, close):
    report = {
        "minutes_to_report": 51.4, "wall_minutes": 54.3, "alphalattice_minutes": 37.6,
        "agent_only_minutes": 16.6, "span": {"turns": [[], [], []]}, "journey_status": "COMPLETE",
        "cost": {"usd_total": 0.3005, "unpriced_models": [], "incomplete_usage_records": 0},
    }  # fmt: skip
    partial = report | {
        "minutes_to_report": None,
        "span": {"turns": []},
        "cost": {"usd_total": 0.1, "unpriced_models": ["new"], "incomplete_usage_records": 0},
    }
    for day, kept in (("first-day", report), ("next-day", partial)):
        (tmp_path / day / "report").mkdir(parents=True)
        (tmp_path / day / "report/report.json").write_text(json.dumps(kept), encoding="utf-8")
    table = day_table(tmp_path, ["first-day", "next-day", "next-day-2"], close)
    assert table[2:6] == [
        "| first-day | 51.4 | 54.3 | 37.6 | 16.6 | 0.3005 | 3 | COMPLETE |",
        "| next-day | unmeasured | 54.3 | 37.6 | 16.6 | 0.1 (partial) | 0 | COMPLETE |",
        "| next-day-2 | unmeasured | unmeasured | unmeasured | unmeasured | unmeasured "
        "| unmeasured | unmeasured |",
        f"| close | {close} | | | | | | |",
    ]
    assert "not audited" in table[-1]  # its Hosts were never proved stopped, so nothing was read


def leg(
    run,
    *,
    state="DONE",
    host="claude-code",
    previous="0.2.3",
    budget="COMPLETE",
    upgrade="ALL EQUAL",
    cancel=True,
    walked=True,
    research=True,
):
    grades = {}
    for name in (*GRADES, "fresh/budget.json", "fresh/fault-walk.json"):
        (run / name).parent.mkdir(parents=True, exist_ok=True)
        held = walked if name == "fresh/fault-walk.json" else research if name in GRADES else True
        (run / name).write_text(json.dumps(dict(held=held, status=budget)), encoding="utf-8")
        grades[name] = hashlib.sha256((run / name).read_bytes()).hexdigest()
    row = dict(state=state, source=SHA, host=host, stop=None, previous=previous, grades=grades)
    (run / "leg.json").write_text(json.dumps(row), encoding="utf-8")
    released_cancel = dict(held=cancel, task="t")
    summary = dict(
        candidate_sha=SHA,
        held=cancel,  # acceptance's whole verdict: the upgrade and the released cancel
        upgrade=dict(held=True, book_verdict=upgrade, released_cancel=released_cancel),
    )
    (run / "acceptance-summary.json").write_text(json.dumps(summary), encoding="utf-8")


@pytest.mark.parametrize(
    ("change", "verdicts"),
    [
        ({}, {"native-claude-code": True, "resource-budget": True, "upgrade-axis": True}),
        ({"host": "codex", "previous": None}, {"native-codex": True, "resource-budget": True}),
        (
            {"state": "STOPPED"},
            {"native-claude-code": False, "resource-budget": False, "upgrade-axis": True},
        ),
        (
            {"budget": "INCOMPLETE"},
            {"native-claude-code": True, "resource-budget": False, "upgrade-axis": True},
        ),
        (
            {"upgrade": "DIFFERENT"},
            {"native-claude-code": True, "resource-budget": True, "upgrade-axis": False},
        ),
        (  # the upgrade held and its book matched, but the released cancel failed
            {"cancel": False},
            {"native-claude-code": True, "resource-budget": True, "upgrade-axis": False},
        ),
        (  # the fault walk's Host stop did not hold: that gate alone fails
            {"walked": False},
            {"native-claude-code": True, "resource-budget": True, "upgrade-axis": True},
        ),
        (  # a red research grade is native's alone: the held walk keeps its own gate
            {"research": False},
            {"native-claude-code": False, "resource-budget": False, "upgrade-axis": True},
        ),
    ],
    ids=[
        "held",
        "codex",
        "stopped",
        "budget-incomplete",
        "upgrade-differs",
        "cancel-failed",
        "walk-red",
        "research-red-walk-held",
    ],
)
def test_each_gate_reads_its_own_result_from_the_leg(tmp_path, change, verdicts):
    leg(tmp_path, **change)
    walked = change.get("walked", True) and change.get("state", "DONE") == "DONE"
    assert gate_verdicts(tmp_path, SHA) == {**verdicts, "fault-walk": walked}


@pytest.mark.parametrize("fault", ["ungraded", "absent", "other-source"])
def test_a_result_the_leg_did_not_grade_is_a_failed_gate(tmp_path, fault):
    leg(tmp_path)
    target = tmp_path / "fresh/summary.json"
    if fault == "ungraded":  # a result beside the leg proves nothing unless the leg graded it
        row = json.loads((tmp_path / "leg.json").read_text(encoding="utf-8"))
        del row["grades"]["fresh/summary.json"]
        (tmp_path / "leg.json").write_text(json.dumps(row), encoding="utf-8")
    elif fault == "absent":
        target.unlink()
    found = gate_verdicts(tmp_path, SHA if fault != "other-source" else "b" * 40)
    assert found["native-claude-code"] is False and found["resource-budget"] is False
    assert found["upgrade-axis"] is (fault != "other-source")
