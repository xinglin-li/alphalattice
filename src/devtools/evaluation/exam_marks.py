"""An exam's marks in an MLflow on this machine: a run a version, a question a trace with its steps.

Two versions then stand side by side in its own pages. It hears the end of an Inspect task through
Inspect's hooks, as Inspect's own MLflow examples do, and speaks MLflow's two public doors: its
REST calls for a run and its marks, and OTLP in JSON for the traces. Nothing is sent when no address
is named, and an address off this machine is refused: an answer may name what the person holds.
"""

from __future__ import annotations

import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator, Mapping
from typing import Any

from inspect_ai.hooks import Hooks, TaskEnd, hooks

EXPERIMENT = "tools-exam"
type Summed = Callable[[Mapping[str, Any]], Mapping[str, Mapping[str, float]]]
"""Each question's marks into the marks of each set."""
SEND_SECONDS = 30
_named: dict[str, str] = {}
_summed: list[Summed] = []


def name_mlflow(address: str | None, version: str, summed: Summed) -> None:
    """Where the next exam's marks go, the version they are of and how they are summed; none is
    off."""
    _named.clear()
    _summed[:] = [summed]
    if address is None:
        return
    if urllib.parse.urlsplit(address).hostname not in {"127.0.0.1", "::1"}:
        raise ValueError(f"tools_exam.mlflow_elsewhere: {address}; name one on 127.0.0.1")
    _named.update(address=address.rstrip("/"), version=version)


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_: Any) -> None:
        """No answer sends the marks elsewhere: a redirect is the error it came as."""


_HERE = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Stay)
"""Opens an address on this machine itself, past any proxy the environment names."""


def _send(path: str, body: Mapping[str, Any] | None = None, **headers: str) -> dict[str, Any]:
    named = {"Content-Type": "application/json"} | {
        k.replace("_", "-"): v for k, v in headers.items()
    }
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
    request = urllib.request.Request(_named["address"] + path, data, named)
    with _HERE.open(request, timeout=SEND_SECONDS) as answer:
        return json.loads(answer.read() or b"{}")


def _experiment() -> str:
    asked = urllib.parse.urlencode({"experiment_name": EXPERIMENT})
    try:
        found = _send(f"/api/2.0/mlflow/experiments/get-by-name?{asked}")
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        return _send("/api/2.0/mlflow/experiments/create", {"name": EXPERIMENT})["experiment_id"]
    return found["experiment"]["experiment_id"]


def _attributes(**said: Any) -> list[dict[str, Any]]:
    """MLflow reads its own span attributes as JSON text."""
    return [
        {"key": f"mlflow.{name}", "value": {"stringValue": json.dumps(value, ensure_ascii=False)}}
        for name, value in said.items()
    ]


def _spans(sample: Any) -> Iterator[dict[str, Any]]:
    """The question with its answer and marks, and under it each step the agent took."""
    score = next(iter(sample.scores.values()))
    steps = [e.data for e in sample.events if e.event == "info" and e.source == "step"]
    trace, root = secrets.token_hex(16), secrets.token_hex(8)
    began = min((step["began"] for step in steps), default=time.time())
    seconds = score.metadata.get("seconds") or 0

    def span(name: str, start: float, end: float, failed: bool, **said: Any) -> dict[str, Any]:
        return {
            "traceId": trace,
            "name": name,
            "kind": 1,
            "startTimeUnixNano": str(int(start * 1e9)),
            "endTimeUnixNano": str(int(max(end, start) * 1e9)),
            "status": {"code": 2 if failed else 1},
            "attributes": _attributes(**said),
        }

    passed = bool(score.metadata.get("passed"))
    said = {"answer": score.answer, "marks": score.metadata}
    ended = max([began + seconds, *(step["ended"] for step in steps)])
    whole = span(
        *(sample.id, began, ended, not passed),
        **{"spanType": "AGENT", "spanInputs": sample.input, "spanOutputs": said},
    )
    yield whole | {"spanId": root}
    for step in steps:
        one = span(
            *(step["tool"], step["began"], step["ended"], step["failed"]),
            **{"spanType": "TOOL", "spanInputs": step["took"], "spanOutputs": step["answer"]},
        )
        yield one | {"spanId": secrets.token_hex(8), "parentSpanId": root}


def send(log: Any, sets: Mapping[str, Mapping[str, float]]) -> str:
    """One run for the version with the marks of each set, and a trace a question; its run id."""
    experiment, now = _experiment(), int(time.time() * 1000)
    made = {"experiment_id": experiment, "run_name": _named["version"], "start_time": now}
    run = _send("/api/2.0/mlflow/runs/create", made)["run"]["info"]["run_id"]
    metrics = [
        {"key": f"{name}.{key}", "value": value, "timestamp": now, "step": 0}
        for name, marks in sets.items()
        for key, value in marks.items()
    ]
    params = [{"key": "version", "value": _named["version"]}]
    batch = {"run_id": run, "metrics": metrics, "params": params}
    _send("/api/2.0/mlflow/runs/log-batch", batch)
    resource = {"attributes": [{"key": "service.name", "value": {"stringValue": EXPERIMENT}}]}
    for sample in log.samples or []:
        if sample.scores:
            spans = {"resource": resource, "scopeSpans": [{"spans": list(_spans(sample))}]}
            named = {"x_mlflow_experiment_id": experiment, "x_mlflow_run_id": run}
            _send("/v1/traces", {"resourceSpans": [spans]}, **named)
    ended = {"run_id": run, "status": "FINISHED", "end_time": int(time.time() * 1000)}
    _send("/api/2.0/mlflow/runs/update", ended)
    return run


@hooks(name="tools_exam_mlflow", description="An exam's marks in an MLflow on this machine")
class ExamMarks(Hooks):
    def enabled(self) -> bool:
        return bool(_named)

    async def on_task_end(self, data: TaskEnd) -> None:
        rows = {
            str(sample.id): next(iter(sample.scores.values())).metadata
            for sample in data.log.samples or []
            if sample.scores
        }
        send(data.log, _summed[0](rows))
