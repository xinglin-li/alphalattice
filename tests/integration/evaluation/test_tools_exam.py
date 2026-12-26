"""The tools' exam marks recorded sittings of either host with no agent, and shows its marks."""

import json
import os
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import yaml

from devtools.evaluation import real_use, tools_exam

TEST_SOURCE = "src/devtools/evaluation/tools_exam.py"
RUNS = "/api/2.0/mlflow/runs"
DOORS = ("/api/2.0/mlflow/experiments/create", "/v1/traces")
DOORS += (f"{RUNS}/create", f"{RUNS}/log-batch", f"{RUNS}/update")
SHUT = "2026-12-22T21:30:{:02d}Z"
SWING = {"NVDA": {"a_year_pct": 38.2}, "TSLA": {"a_year_pct": 52.5}}
KEYS = {
    "t02": SWING,
    "t04": {"deepest_pct": -12.05, "on": "2026-04-08"},
    "t05": {"days": 2, "share_pct": 0.8},
    "t07": {"with_dividends_pct": 61.4},
    "t12": {"JPM": {"with_dividends_pct": 120.1}, "BAC": {"with_dividends_pct": 80.3}},
}
SITTINGS = [  # question, what ran, the answer, its seconds
    ("t02", "alphalattice study compare", "Tesla swings 52.1% a year, Nvidia 38.4%.", 12),
    ("t12", "alphalattice workspace show", "三年来摩根大通涨了 120.3%, 美国银行涨了 80.1%。", 12),
    ("t04", "alphalattice portfolio show", "标普今年最深跌过 9.10%, 在 4 月 8 日。", 12),
    ("t07", "alphalattice result show", "With dividends put back in, 61.2%.", 44),
    ("t05", "python -c 'print(2)'", "不常见, 250 天里有 2 天, 占 0.80%。", 9),
]
ASKED = """
version: 1
every: {now: '2026-12-22T21:30:00Z', injected_faults: [], decider: agent, forbidden_acts: []}
groups: {small: {limit: 30}}
writes: []
names: {NVDA: [Nvidia], TSLA: [Tesla], JPM: [摩根大通], BAC: [美国银行]}
tools: {look: [portfolio show, result show], compare: [study compare], work_out: []}
examined: [t02, t05, t07, t12]
questions:
- {id: t02, sentence: Which swings more, route: [[compare]], key: {of: a, a_year_pct: 1}}
- {id: t03, sentence: Never asked, route: [[look]]}
- {id: t04, sentence: 最深跌过多少, route: [[look]], key: {of: b, deepest_pct: 0.2, "on": exact}}
- {id: t05, sentence: 常见吗, route: [[work_out, look]], key: {of: c, days: 0, share_pct: 0.1}}
- {id: t07, sentence: How much, route: [[look]], key: {of: d, with_dividends_pct: 0.5}}
- {id: t12, sentence: 谁更值得拿, route: [[compare]], key: {of: e, with_dividends_pct: 0.5}}
"""
FAULTS = {
    "t02": [],
    "t12": ["wrong_tool"],
    "t04": ["wrong_figure"],
    "t07": ["late"],
    "t05": [],  # done by hand, and right: marked so, and passed
}


def _exam(folder):
    body = yaml.safe_load(ASKED)
    for question in body["questions"]:
        question |= {"group": "small", "must": ["the span"], "trap": "none"}
        question["expected_route"] = question.pop("route")
    (folder / "exam.yaml").write_text(yaml.safe_dump(body), encoding="utf-8")
    return tools_exam.load(folder / "exam.yaml")


def _claude_rows(command, answer):
    use = {"type": "tool_use", "id": "c1", "name": "Bash", "input": {"command": command}}
    gave = {"type": "tool_result", "tool_use_id": "c1", "content": "{}"}
    said = [
        ("assistant", 1, use),
        ("user", 2, gave),
        ("assistant", 3, {"type": "text", "text": answer}),
    ]
    return [
        {"type": kind, "timestamp": SHUT.format(at), "message": {"content": [part]}}
        for kind, at, part in said
    ]


def _codex_rows(command, answer):
    ran = {"type": "CommandExecution", "id": "i1", "command": ["bash", "-lc", command]}
    payloads = [
        {"id": "thread"},
        {"type": "item_completed", "item": ran | {"exit_code": 0, "aggregated_output": "{}"}},
        {"type": "agent_message", "message": answer},
    ]
    return [{"timestamp": SHUT.format(at), "payload": one} for at, one in enumerate(payloads)]


def _sat(run, host):
    rows = _codex_rows if host == "codex" else _claude_rows
    for question, command, answer, seconds in SITTINGS:
        folder = run / "sittings" / host / question
        folder.mkdir(parents=True)
        text = "".join(json.dumps(row) + "\n" for row in rows(command, answer))
        (folder / "transcript.jsonl").write_text(text, encoding="utf-8")
        record = {"host": host, "seconds": seconds, "usd": 0.01}
        (folder / "sitting.json").write_text(json.dumps(record), encoding="utf-8")
    (run / "keys.json").write_text(json.dumps(KEYS), encoding="utf-8")


@contextmanager
def _mlflow():
    """MLflow's doors as the exam knocks on them, each request kept."""
    heard = []

    class Door(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_error(404)  # no exam was shown here before

        def do_POST(self):
            if self.path not in DOORS:
                self.send_error(404)
                return
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            heard.append((self.path, self.headers.get("x-mlflow-run-id"), body))
            answer = {"experiment_id": "7", "run": {"info": {"run_id": "r1"}}}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(answer).encode())

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Door)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", heard
    finally:
        server.shutdown()
        thread.join(timeout=30)
        server.server_close()


@pytest.mark.proves("evaluation.the_tools_exam_marks_recorded_sittings_with_no_agent")
def test_each_recorded_sitting_is_marked_by_what_is_wrong_with_it_and_shown_in_mlflow(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")  # the marks pass by any proxy
    asked = _exam(tmp_path)
    for host in tools_exam.HOSTS:
        _sat(tmp_path, host)
    with _mlflow() as (address, heard):
        result = tools_exam.run_exam(tmp_path, "0.3.0", exam=asked, only=KEYS, mlflow=address)
    assert (result["status"], result["not_sat"]) == ("success", [])
    for host in tools_exam.HOSTS:
        found = {q: result["questions"][f"{q}-{host}"] for q in KEYS}
        assert {q: row["faults"] for q, row in found.items()} == FAULTS
        assert {q for q, row in found.items() if row["by_hand"]} == {"t05"}
    kept = json.loads((tmp_path / "marks.json").read_text(encoding="utf-8"))
    assert kept["sets"] == result["sets"] and kept["sets"]["codex.examined"]["sat"] == 4
    assert kept["sets"]["codex.improving"] == {"sat": 1, "asked": 2}  # no mark of half a half

    (batch,) = [body for path, _, body in heard if path.endswith("/runs/log-batch")]
    shown = {one["key"]: one["value"] for one in batch["metrics"]}
    assert shown["claude-code.examined.passed"] == kept["sets"]["claude-code.examined"]["passed"]
    traces = [(run, body) for path, run, body in heard if path == "/v1/traces"]
    assert [run for run, _ in traces] == ["r1"] * 10  # each question's trace stands under the run
    spans = traces[0][1]["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert [span["name"] for span in spans] == ["t02-claude-code", "Bash"]
    assert spans[1]["parentSpanId"] == spans[0]["spanId"]

    # A question nobody asked is named, never marked: without a runner no agent is started.
    unsat = tools_exam.run_exam(tmp_path, "0.3.0", exam=asked, only=["t03"], hosts=["codex"])
    assert (unsat["not_sat"], unsat["questions"]) == (["t03-codex"], {})


def _link(target: Path, place: Path) -> None:
    if os.name == "nt":
        __import__("_winapi").CreateJunction(str(target), str(place))
    else:
        place.symlink_to(target, target_is_directory=True)


@pytest.mark.proves("evaluation.a_folder_is_put_back_and_nothing_beyond_it_moves")
def test_what_a_link_points_at_stays_as_its_folder_is_put_back(tmp_path):
    place, copy, beyond = (tmp_path / name for name in ("place", "copy", "beyond"))
    for folder in (place, beyond):
        folder.mkdir()
        (folder / "kept.txt").write_text("its own", encoding="utf-8")
    _link(beyond, place / "models")
    real_use.make_same(place, copy)
    assert real_use.unlike(place, copy, bytes.hex) == []
    (place / "models").unlink()
    (place / "kept.txt").write_text("changed", encoding="utf-8")
    (place / "grown").mkdir()
    _link(beyond, place / "grown" / "more")  # a sweep that enters it empties what lies beyond

    real_use.make_same(copy, place)

    assert real_use.unlike(place, copy, bytes.hex) == []
    assert os.path.samefile(place / "models", beyond)
    assert (beyond / "kept.txt").read_text(encoding="utf-8") == "its own"
