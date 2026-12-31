"""The native release gates run over each host's one prepared leg, both at once."""

import json
import sys

import pytest

from devtools.evaluation import gates

TEST_SOURCE = "src/devtools/evaluation/gates.py"
pytestmark = pytest.mark.proves("evaluation.release_gates_read_both_hosts_legs_at_once")
SHA = "a" * 40
LEG = r"""import hashlib, json, sys
from pathlib import Path
WALKED = True  # the fault walk's Host stop held
action, run = sys.argv[1], Path(sys.argv[3])
if action == "start":
    host, grades = sys.argv[sys.argv.index("--host") + 1], {}
    names = ("summary.json", "daily/summary.json", "chain-summary.json", "budget.json")
    for name in ("fresh/" + n for n in (*names, "fault-walk.json")):
        (run / name).parent.mkdir(parents=True, exist_ok=True)
        held = WALKED if name.endswith("fault-walk.json") else True
        (run / name).write_text(json.dumps(dict(held=held, status="COMPLETE")))
        grades[name] = hashlib.sha256((run / name).read_bytes()).hexdigest()
    previous = sys.argv[sys.argv.index("--previous") + 1] if "--previous" in sys.argv else None
    leg = dict(state="DONE", source=sys.argv[sys.argv.index("--source") + 1], host=host, stop=None,
               previous=previous, grades=grades)
    (run / "leg.json").write_text(json.dumps(leg))
    cancel = dict(held=True, task="t")
    upgrade = dict(held=True, book_verdict="ALL EQUAL", released_cancel=cancel)
    summary = dict(candidate_sha=leg["source"], held=True, upgrade=upgrade)
    (run / "acceptance-summary.json").write_text(json.dumps(summary))
    asked = dict(event="asked", id="q1", question="Should the report be in English?", code=None)
    (run / "fresh/questions.jsonl").write_text(json.dumps(asked) + "\n")
print(action, "done")
"""


DRIVEN = r"""import json, sys
from pathlib import Path
from types import SimpleNamespace
sys.path[:0] = [{root!r}, str(Path({root!r}) / "src")]
from scripts.agent_eval.environments import paths, preflight
from scripts.agent_eval.runners import native_leg as leg
leg.real.WINDOWS, leg.launch = True, lambda run, launch_id: 0  # Windows; it drives at the wait
leg.spawn.check_output, preflight.settled = lambda *a, **k: "a" * 40, lambda now: ["2026-11-05"]
paths.paths = lambda: SimpleNamespace(path=lambda name: Path({exports!r}))
def child(argv, **kwargs):  # a step's child: its export's record, a first use whose Goal ended
    fresh = Path(argv[argv.index("--run") + 1])
    fresh.mkdir(parents=True, exist_ok=True)
    if "export" in argv:
        tree = str(Path({exports!r}) / fresh.parent.name)
        (fresh / "preflight.json").write_text(json.dumps(dict(target=tree)))
    if "native" in argv:
        [root.mkdir(parents=True, exist_ok=True) for root in leg.stage_roots(fresh.parent)]
        (fresh / "workspace-records.json").write_text(json.dumps(dict(goal=dict(state="COMPLETE"))))
    return SimpleNamespace(returncode=0)
leg.spawn.run_root = child
if sys.argv[1] == "wait":
    leg.drive(Path(sys.argv[3]), leg.read(Path(sys.argv[3]))["launch_id"])
sys.exit(leg.main(sys.argv[1:]))
"""


def test_both_hosts_legs_give_every_native_gate_and_their_questions_join_the_log(
    tmp_path, monkeypatch, capsys
):
    script = tmp_path / "leg.py"
    script.write_text(LEG, encoding="utf-8")
    result = gates.run_gates(SHA, tmp_path / "run", leg=(sys.executable, str(script)))
    assert result["status"] == "success" and result["source"] == SHA
    assert result["hosts"]["claude-code"]["verdicts"] == {
        "native-claude-code": True,
        "resource-budget": True,
        "fault-walk": True,
        "upgrade-axis": True,
    }
    assert result["hosts"]["codex"]["verdicts"] == {
        "native-codex": True,
        "resource-budget": True,
        "fault-walk": True,
    }
    assert json.loads((tmp_path / "run/claude-code/leg.json").read_bytes())["previous"] == "0.2.9"
    assert json.loads((tmp_path / "run/codex/leg.json").read_bytes())["previous"] is None
    assert result["hosts"]["codex"]["asking"]["questions"] == 1
    assert json.loads((tmp_path / "run/gates.json").read_text()) == json.loads(
        json.dumps(result, default=str)
    )
    for found in result["hosts"].values():  # one question per host's leg, and both its steps
        assert [one["id"] for one in found["asked"]] == ["q1"]
        assert [(one["step"], one["exit"]) for one in found["native_leg"]] == [
            ("start", 0),
            ("wait", 0),
        ]

    # A refused host must not be hidden by the other host's passing gates.
    for hosts in (
        {**result["hosts"], "claude-code": {"verdicts": {}}},
        {"codex": result["hosts"]["codex"]},
        {
            **result["hosts"],
            "claude-code": {"verdicts": {"native-claude-code": True, "resource-budget": True}},
        },
    ):
        monkeypatch.setattr(
            gates, "run_gates", lambda *a, hosts=hosts, **k: {**result, "hosts": hosts}
        )
        assert gates.main(["--source", SHA, "--run", str(tmp_path / "run")]) == 1
    requested = []

    def run_with_previous(*args, previous, **options):
        requested.append(previous)
        return result

    monkeypatch.setattr(gates, "run_gates", run_with_previous)
    argv = ["--source", SHA, "--run", str(tmp_path / "run")]
    assert gates.main(argv) == 0
    assert gates.main([*argv, "--previous", "0.2.7"]) == 0
    assert requested == ["0.2.9", "0.2.7"]

    # A fault walk whose Host stop left its Task running fails that gate alone, and the run.
    monkeypatch.undo()
    monkeypatch.undo()
    script.write_text(LEG.replace("WALKED = True", "WALKED = False"), encoding="utf-8")
    red = gates.run_gates(SHA, tmp_path / "red", leg=(sys.executable, str(script)))
    for verdicts in (v["verdicts"] for v in red["hosts"].values()):
        assert [name for name, held in verdicts.items() if not held] == ["fault-walk"]
    monkeypatch.setattr(gates, "run_gates", lambda *a, **k: red)
    capsys.readouterr()
    assert gates.main(argv) == 1
    named = [line for line in capsys.readouterr().out.splitlines() if line.startswith("gates.red")]
    walked = str(tmp_path / "red" / "{}" / "fresh" / "fault-walk.json")
    assert named == [
        f"gates.red: {h} fault-walk {walked.format(h)}" for h in ("claude-code", "codex")
    ]

    # On Windows the gate's own start and wait reach the real leg: a Codex leg keeps its first
    # use and names its Daily, which runs in a release folder, unmeasured; its sample is scored.
    # The real leg is the private evaluation runner, which the public export does not carry.
    pytest.importorskip(
        "scripts.agent_eval.runners.native_leg",
        reason="the private native leg runner is not exported",
    )
    monkeypatch.undo()
    driven = tmp_path / "driven.py"
    driven.write_text(DRIVEN.format(root=str(gates.ROOT), exports=str(tmp_path / "exports")))
    run = tmp_path / "010300-release-gates-0a9aaadf" / "native"
    windows = gates.run_gates(SHA, run, leg=(sys.executable, str(driven)))
    leg = json.loads((run / "codex" / "leg.json").read_bytes())
    assert leg["steps"]["first_use"]["done"] and leg["stop"]["step"] == "daily"
    assert leg["stop"]["reason"].startswith("native_leg.release_folder_required")
    codex = ("native-codex", "resource-budget", "fault-walk")
    assert windows["hosts"]["codex"]["verdicts"] == dict.fromkeys(codex, False)
