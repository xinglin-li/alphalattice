"""The W3C context a step's spans carry across a process: its trace, and what it works for."""

from __future__ import annotations

import json
from queue import Queue
from threading import Event as Bell
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock
from uuid import UUID

import pytest
import requests
from opentelemetry import context as current
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter
from opentelemetry.sdk.metrics import MeterProvider, TraceBasedExemplarFilter
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event, ReadableSpan
from opentelemetry.sdk.trace.export import SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.util.instrumentation import InstrumentationScope
from opentelemetry.trace import SpanContext, Status, StatusCode, TraceFlags, TraceState

from alphalattice.capabilities.domain_contracts import telemetry_names as telemetry
from alphalattice.foundation.data_layer import spans
from alphalattice.foundation.data_layer.spans import (
    RowsExporter,
    carrier,
    context_of,
    fact_event,
    logger_provider,
    step_event,
    tracer_provider,
)

TEST_SOURCE = "src/alphalattice/foundation/data_layer/spans.py"
TRACE, CLIENT_SPAN = "4bf92f3577b34da6a3ce929d0e0e4736", "00f067aa0ba902b7"


@pytest.mark.proves("data_layer.configured_export_scrubs_secrets")
@pytest.mark.parametrize("include_content", [False, True])
def test_the_external_exporter_scrubs_secrets_and_respects_content_choice(
    include_content, monkeypatch
):
    """The local record stays independent while remote spans contain no credentials."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    local, remote = RowsExporter(), InMemorySpanExporter()
    processor_type = getattr(spans, "ExternalSpanProcessor", None)
    assert processor_type is not None, "external span export needs its secret-scanning processor"
    processor = processor_type(remote, include_content=include_content)
    provider = tracer_provider(local, remote=processor)
    secret = "sk-" + "A" * 24
    with provider.get_tracer("host").start_as_current_span(
        "worker.call",
        attributes={
            "call": "read",
            telemetry.CALL_INPUTS: json.dumps(
                {
                    "values": {"companies": ["AAPL"], "limit": 9},
                    "left_out": ["table_fields"],
                }
            ),
            "note": secret,
            "prompt": "private prompt",
            "gen_ai.input.messages": "private messages",
            "gen_ai.retrieval.query.text": secret,
            "gen_ai.usage.input_tokens": 7,
            secret: "safe value",
        },
    ) as span:
        span.add_event("worker.detail", {"credential": "sensitive", "summary": "safe"})
    assert provider.force_flush()
    (sent,) = remote.get_finished_spans()
    assert json.loads(sent.attributes[telemetry.CALL_INPUTS]) == [
        "companies",
        "limit",
        "table_fields",
    ]
    assert json.loads(json.loads(local.rows[0]["attrs"])[telemetry.CALL_INPUTS])["values"] == {
        "companies": ["AAPL"],
        "limit": 9,
    }
    assert sent.attributes["note"] == "[redacted]"
    assert sent.attributes["[redacted]"] == "safe value"
    assert ("prompt" in sent.attributes) is include_content
    assert ("gen_ai.input.messages" in sent.attributes) is include_content
    assert ("gen_ai.retrieval.query.text" in sent.attributes) is include_content
    assert sent.attributes["gen_ai.usage.input_tokens"] == 7
    if include_content:
        assert sent.attributes["prompt"] == "private prompt"
        assert sent.attributes["gen_ai.retrieval.query.text"] == "[redacted]"
    assert sent.events[0].attributes["credential"] == "[redacted]"
    assert json.loads(local.rows[0]["attrs"])["note"] == "[redacted]"
    assert json.loads(local.rows[0]["attrs"])["prompt"] == "private prompt"
    raw = dict(local.rows[0]) | {
        "attrs": json.dumps({"call": "read", "note": secret, "token": secret})
    }
    local_worker = json.loads(processor.log_row(raw)["attrs"])
    assert local_worker == {"call": "read", "note": "[redacted]", "token": ""}
    processor.worker_rows(local.rows)
    assert provider.force_flush()
    returned = remote.get_finished_spans()[1]
    assert returned.context.trace_id == sent.context.trace_id
    assert returned.context.span_id == sent.context.span_id
    assert returned.attributes["note"] == "[redacted]"
    context = SpanContext(
        sent.context.trace_id,
        sent.context.span_id,
        False,
        TraceFlags(1),
        TraceState([("vendor", secret)]),
    )
    processor.on_end(
        ReadableSpan(
            "worker.call",
            context=context,
            resource=Resource({"service.name": secret}),
            instrumentation_scope=InstrumentationScope(secret),
            events=[Event("worker.detail", {"password": "sensitive"})],
            status=Status(StatusCode.ERROR, secret),
            start_time=sent.start_time,
            end_time=sent.end_time,
        )
    )
    assert provider.force_flush()
    protected = remote.get_finished_spans()[2]
    assert protected.resource.attributes["service.name"] == "[redacted]"
    assert protected.instrumentation_scope.name == "[redacted]"
    assert not protected.context.trace_state
    assert protected.events[0].attributes["password"] == "[redacted]"
    assert protected.status.description == ("[redacted]" if include_content else None)
    provider.shutdown()


@pytest.mark.proves("data_layer.baggage_attributes_every_span")
def test_a_span_below_w3c_headers_is_their_child_and_works_for_their_baggage():
    """A span under W3C headers is the client span's child, works for their baggage and the bound
    workspace, writes its context back out, and is logged live as started; a log record is a fact
    in the span current where it is emitted (its text the body), or in no span outside one."""
    exporter, kept = RowsExporter(), InMemoryLogRecordExporter()
    tracer = tracer_provider(exporter).get_tracer("worker")
    logger = logger_provider(kept).get_logger("host")
    headers = {
        "traceparent": f"00-{TRACE}-{CLIENT_SPAN}-01",
        "baggage": "alphalattice.trial_id=t7,alphalattice.workspace_id=w2",
    }
    own = {"alphalattice.actor_kind": "agent", "alphalattice.actor_id": "a1"}
    token = current.attach(context_of(headers, workspace_id="w1", selection_id=None))
    try:
        with tracer.start_as_current_span("worker.call", attributes={"call": "m:f"}) as opened:
            sent = carrier()
            span = cast(ReadableSpan, opened)  # the SDK's span, read as the exporter reads it
            live = step_event(span, started=True)
            logger.emit(event_name="agent.activity", body="Read it.", attributes=own | {"k": 1})
    finally:
        current.detach(token)
    logger.emit(event_name="request.refused", attributes={"operation": "S"}, timestamp=5_000)
    (row,) = exporter.rows
    assert (row["trace_id"], row["parent_span_id"]) == (TRACE, CLIENT_SPAN)
    assert row["workspace_id"] == "w1"
    assert json.loads(row["attrs"]) == {"call": "m:f", "trial_id": "t7"}
    assert sent["traceparent"].split("-")[1:3] == [TRACE, row["span_id"]]
    assert {"alphalattice.trial_id=t7", "alphalattice.workspace_id=w1"} <= set(
        sent["baggage"].split(",")
    )
    started_at = cast(int, span.start_time) // 1000
    assert (live["phase"], live["span_id"], live["started_us"], live["occurred_us"]) == (
        "started",
        row["span_id"],
        None,
        started_at,
    )
    (inside, inside_text), (outside, outside_text) = map(fact_event, kept.get_finished_logs())
    assert (inside["phase"], inside["span_id"], inside["actor_id"], inside_text) == (
        None,
        row["span_id"],
        "a1",
        "Read it.",
    )
    assert json.loads(inside["attrs"]) == {"k": 1, "trial_id": "t7"}  # its baggage stamped
    assert (outside["span_id"], outside["occurred_us"], outside_text) == (None, 5, None)


@pytest.mark.proves("data_layer.slow_requests_link_their_traces")
def test_a_slow_host_request_point_carries_its_own_trace_as_exemplar():
    """Each Host request's seconds land in the HTTP server duration histogram by method and route,
    and the slow point's exemplar is that request's own trace and span, sampled by the SDK's
    trace-based filter; a span that is no Host request records no point."""
    reader = InMemoryMetricReader()
    meters = MeterProvider([reader], exemplar_filter=TraceBasedExemplarFilter())
    provider = tracer_provider(InMemorySpanExporter(), meters=meters)
    tracer = provider.get_tracer("host")
    request = {telemetry.OPERATION: "read", telemetry.ROUTE: "POST /api/read"}
    started = 1_794_700_000_000_000_000
    for seconds in (0.02, 42):
        span = tracer.start_span(
            telemetry.SPAN_HOST_REQUEST, attributes=request, start_time=started
        )
        span.end(end_time=started + int(seconds * 1e9))
    slow = span.get_span_context()
    tracer.start_span(telemetry.SPAN_WORKER_CALL, attributes={telemetry.CALL: "read"}).end()
    data = reader.get_metrics_data()
    assert data is not None
    (metric,) = [m for r in data.resource_metrics for s in r.scope_metrics for m in s.metrics]
    (point,) = metric.data.data_points
    assert (metric.name, metric.unit, point.count) == ("http.server.request.duration", "s", 2)
    assert dict(point.attributes) == {"http.request.method": "POST", "http.route": "/api/read"}
    (exemplar,) = [exemplar for exemplar in point.exemplars if exemplar.value == 42]
    assert (exemplar.trace_id, exemplar.span_id) == (slow.trace_id, slow.span_id)
    provider.shutdown()


WORK = str(UUID(int=7))


def _step(key: str, parent: str | None, **more: Any) -> tuple[Any, str | None]:
    """A step of a finished work, as its page holds it, with its parent's key."""
    own = {"key": key, "kind": "work", "name": key, "state": "done", "takes": [], "gives": []}
    return SimpleNamespace(**(own | {"began": 1_000_000, "ended": 2_000_000} | more)), parent


def _work(state: str = "COMPLETE") -> Any:
    return SimpleNamespace(id=WORK, session="talk", state=state)


def _sent(remote: Any, steps: list[Any], state: str = "COMPLETE", **more: Any) -> str | None:
    """What came of sending the work to this exporter."""
    came: Queue[str | None] = Queue()
    sending = spans.ExternalSpanProcessor(remote, **more)
    sending.finished_work(_work(state), steps, came.put)
    try:
        return came.get(timeout=5)
    finally:
        sending.shutdown()


@pytest.mark.proves("data_layer.a_finished_work_is_one_trace")
@pytest.mark.parametrize("include_content", [False, True])
def test_a_finished_work_is_one_trace_in_one_request_and_the_same_when_sent_again(
    include_content: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each step stands under its parent with its times and its end, however many they are; its
    words go only where the person chose so, without a credential or a place on this machine."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    asked, secret = {"text": r"Is C:\Books\Mine\a.csv so?"}, {"text": "sk-" + "A" * 24}
    steps = [
        _step(WORK, None, takes=[asked], gives=[asked, {"value": 1}]),
        _step("read", WORK, kind="filing", state="failed", began=1_200_000, gives=[secret]),
        _step("left", WORK, state="running", ended=None),
        *(_step(f"more {n}", WORK) for n in range(600)),
    ]
    requests_made: list[Any] = []
    remote = Mock(export=lambda sent: requests_made.append(sent) or SpanExportResult.SUCCESS)
    for state in ("COMPLETE", "ABANDONED"):
        assert _sent(remote, steps, state, include_content=include_content) == "sent"
    whole, again = requests_made
    root, read, left = whole[:3]
    assert len(whole) == len(steps) and [s.context for s in again] == [s.context for s in whole]
    assert root.parent is None and read.parent.span_id == root.context.span_id
    assert {one.context.trace_id for one in whole} == {UUID(WORK).int}
    assert (read.name, read.start_time, read.end_time) == ("read", 1_200_000_000, 2_000_000_000)
    assert (root.status.status_code, read.status.status_code) == (StatusCode.OK, StatusCode.ERROR)
    assert (left.status.status_code, left.end_time) == (StatusCode.UNSET, left.start_time)
    assert left.attributes["alphalattice.left_open"] is True
    ends = [one.attributes.get("alphalattice.goal.state") for one in again[:2]]
    assert (ends, again[0].status.status_code) == (["ABANDONED", None], StatusCode.UNSET)
    told = {"openinference.span.kind": "AGENT", "session.id": "talk"}
    told |= {"alphalattice.goal.state": "COMPLETE"}
    gave = '[{"text": "Is [path]"}, {"value": 1}]'
    words = {"input.value": "Is [path]", "output.value": gave} if include_content else {}
    assert dict(root.attributes) == told | words
    assert read.attributes["openinference.span.kind"] == "RETRIEVER"
    assert read.attributes.get("output.value") == ("[redacted]" if include_content else None)


@pytest.mark.proves("data_layer.a_finished_work_is_one_trace")
@pytest.mark.parametrize(
    ("most", "came", "said"),
    [
        pytest.param(spans.MOST_BYTES, None, "Failed to export", id="receiver-gone"),
        pytest.param(10, "too_large", "over one request", id="over-one-request"),
    ],
)
def test_a_finished_work_that_cannot_be_sent_troubles_nobody(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    most: int,
    came: Any,
    said: str,
) -> None:
    """A receiver that is gone, or a work too large for it, raises nothing; the log says so once."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    monkeypatch.setattr(spans, "MOST_BYTES", most)
    gone, post = requests.Session(), Mock(side_effect=requests.ConnectionError("refused"))
    monkeypatch.setattr(gone, "send", post)
    remote = OTLPSpanExporter("http://127.0.0.1:9/v1", session=gone, timeout=0.1)
    assert _sent(remote, [_step(WORK, None), _step("read", WORK)]) == came
    assert len([one for one in caplog.records if said in one.message]) == 1
    assert post.called is (came is None)


@pytest.mark.proves("data_layer.a_stop_waits_for_no_receiver")
def test_a_stop_leaves_a_receiver_that_never_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    """A work and a span are on their way to it when the Host stops, which goes on without them."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    monkeypatch.setattr(spans, "STOP_SECONDS", 0.05)
    answers, came = Bell(), Queue()
    remote = Mock(export=lambda _sent: answers.wait(20) and SpanExportResult.SUCCESS)
    provider = spans.tracer_provider(
        Mock(export=lambda _rows: SpanExportResult.SUCCESS),
        remote=(sending := spans.ExternalSpanProcessor(remote)),
    )
    provider.get_tracer("host").start_span("host.request").end()
    sending.finished_work(_work(), [_step(WORK, None)], came.put)
    provider.shutdown()
    assert not answers.is_set() and came.empty()
    answers.set()
    assert came.get(timeout=5) == "sent"
