"""The log a process holds, and the Host's history in it: opened at start, or refused by name."""

from __future__ import annotations

import base64
import json
import socket
import sqlite3
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
from contextvars import copy_context
from datetime import UTC, datetime
from multiprocessing import get_context
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pyarrow as pa
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.experience_read import (
    read_experience,
    read_experience_brief,
    read_experience_class,
    recall_experience,
    record_experience,
)
from alphalattice.control.product_host.composition.research_history import ResearchHistory
from alphalattice.control.task_control.queue import write_queue_setting
from alphalattice.control.task_control.registry import (
    DuckDbTaskControlRegistry,
    TaskAdmission,
    resolve_task_control_database,
)
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.control.workspace_runtime.reader_threads import reader_threads
from alphalattice.evidence.alternative_evidence.runtime import execution
from alphalattice.foundation.data_layer import (
    arrays,
    encoders,
    experiences,
    history,
    history_runtime,
    history_startup,
    inputs,
    kept_files,
    recall,
)
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.interface.local_application import thin_cli
from alphalattice.interface.local_application.answers import (
    ExperienceAnswer,
    ExperienceRecallAnswer,
    ExperienceRecordAnswer,
    answer_problem,
)
from alphalattice.kernel.config import Change, override
from alphalattice.kernel.identity import blake3_filename
from tests._support.identity_fixtures import fixture_digest
from tests.workspace_task_runner.task_control_support import task_contract

TEST_SOURCE = "src/alphalattice/foundation/data_layer/history.py"


def _read_while_registry_writes(
    folder: Path, monkeypatch: pytest.MonkeyPatch, read_view: Callable[[], dict[str, Any]]
) -> dict[str, Any]:
    """Drive the existing history read across a real guarded Task registry write."""
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(folder), workspace_id="w1", gate=WorkspaceMutationGate()
    )
    envelope, goal, plan = task_contract()
    log = history.held()
    original_reading, original_flush = log.reading, log.flush
    writer_has_guard, reader_at_guard, writer_finished = (threading.Event() for _ in range(3))
    reader: threading.Thread | None = None

    def before_reader_guard() -> None:
        if threading.current_thread() is reader:
            reader_at_guard.set()
            assert writer_finished.wait(3), "history and registry waited in opposite orders"

    @contextmanager
    def reading() -> Iterator[sqlite3.Connection]:
        before_reader_guard()
        with original_reading() as connection:
            yield connection

    def flush() -> None:
        before_reader_guard()
        original_flush()

    def write() -> TaskAdmission:
        try:
            with registry.read_scope():
                writer_has_guard.set()
                assert reader_at_guard.wait(5), "history never attempted the log guard"
                return registry.admit(
                    input_envelope=envelope, goal=goal, plan=plan, observed_at=datetime.now(UTC)
                )

        finally:
            writer_finished.set()

    def read() -> dict[str, Any]:
        nonlocal reader
        reader = threading.current_thread()
        assert writer_has_guard.wait(5), "the registry never acquired the log guard"
        return read_view()

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as pool:
        patch.setattr(log, "reading", reading)
        patch.setattr(log, "flush", flush)
        writing, result = pool.submit(write), pool.submit(read)
        answer = result.result(timeout=10)
        admitted = writing.result(timeout=10)
    assert registry.task(admitted.record.task_id) == admitted.record
    return answer


def _assert_a_read_outlives_another_commands_end(root: Path) -> None:
    """An app's tool server answers several commands at once: one that ends lets go of the catalog
    another is reading on, which is closed with that read and not before."""
    import duckdb

    reading, ended = threading.Event(), threading.Event()

    def another() -> None:
        with thin_cli.one_command():
            assert reading.wait(30)
        ended.set()

    beside = threading.Thread(target=another)
    beside.start()
    with thin_cli.one_command(), history.catalog_session(root) as cursor:
        surface = history._catalog_surfaces[root]
        reading.set()
        assert ended.wait(30) and root not in history._catalog_surfaces
        assert cursor.execute("SELECT count(*) FROM lake.world.listing").fetchone() is not None
    beside.join(30)
    with pytest.raises(duckdb.ConnectionException, match="closed"):
        surface.cursor()
    # So does a trial of a model, which holds its copy as the root while another command reads it.
    with ExitStack() as reads:
        with history.own_root(root):
            cursor = reads.enter_context(history.catalog_session(root))
            surface = history._catalog_surfaces[root]
        assert root not in history._catalog_surfaces
        assert cursor.execute("SELECT count(*) FROM lake.world.listing").fetchone() is not None
    with pytest.raises(duckdb.ConnectionException, match="closed"):
        surface.cursor()


def _assert_implicit_open_follows_copy_exit(
    copy_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    closing_copy, sampled_copy = threading.Event(), threading.Event()
    read_root = history.data_root

    def sample_root() -> Path:
        root = read_root()
        if closing_copy.is_set() and root == copy_root:
            sampled_copy.set()
        return root

    def open_implicit() -> HostLog:
        assert closing_copy.wait(5), "the copy never reached its close"
        return history.held()

    try:
        with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as worker:
            patch.setattr(history_runtime, "data_root", sample_root)
            with history.own_root(copy_root):
                copy = history.held()
                close_copy = copy.close

                def close() -> None:
                    closing_copy.set()
                    sampled_copy.wait(5)
                    close_copy()

                patch.setattr(copy, "close", close)
                opened = worker.submit(open_implicit)
            assert sampled_copy.is_set(), "the opener never read the root during copy close"
            assert opened.result(timeout=5) is history.holding(), "the opener kept the retired copy"
    finally:
        history.close_history()


def _unread(path: object, *_args: object, **_kwargs: object) -> Any:
    raise AssertionError(f"{path} was read again")


_SQLITE = {"Connection": sqlite3.Connection, "Error": sqlite3.Error}


def _read_legacy_surface(surface: str) -> dict[str, Any]:
    if surface == "brief":
        answer = read_experience_brief(
            SimpleNamespace(goal_id="g", experience_budget=None, experience_known_at=None)
        )
        rows = [
            item for part in answer["parts"] for item in part["items"] if "experience_id" in item
        ]
    elif surface == "recall":
        answer = recall_experience(
            SimpleNamespace(
                experience_query="legacywitness",
                experience_workspace=None,
                experience_known_at=None,
                experience_limit=None,
            )
        )
        rows = answer["hits"]
        assert "legacywitness" in rows[0]["text"]
    else:
        answer = read_experience(
            SimpleNamespace(
                goal_id="g",
                experience_hypothesis=None,
                experience_method=None,
                experience_workspace=None,
                history_limit=25,
            )
        )
        rows = answer["experiences"]
    return {"ids": [row["experience_id"] for row in rows], "error": answer.get("error_info")}


def _legacy_reader_process(
    root: Path, folder: Path, surface: str, reports: Any, overlap: tuple[Any, ...] = ()
) -> None:
    try:
        if surface == "contender":
            recovering, attempted, released = overlap
            assert recovering.wait(30)
            with pytest.raises(DataError) as locked:
                history.open_history("w1", "one", folder, root)
            reports.put(("contended", locked.value.failure.code))
            attempted.set()
            assert released.wait(30)

        log = history.held(root)
        statements = []
        with log.reading() as connection:
            connection.set_trace_callback(statements.append)

        def scans() -> int:
            return sum(
                "NULL AS experience_id" in sql and "review.completed" in sql for sql in statements
            )

        with ExitStack() as stack:
            if surface == "degraded":
                stack.enter_context(
                    patch.object(
                        experiences,
                        "render_pending",
                        side_effect=OSError("legacy body unavailable"),
                    )
                )
            if surface == "list" and overlap:
                recovering, attempted, _ = overlap
                render = experiences.render_pending

                def in_opening(*args, **kwargs):
                    recovering.set()
                    assert attempted.wait(30)
                    return render(*args, **kwargs)

                stack.enter_context(patch.object(experiences, "render_pending", in_opening))
            history.open_history("w1", "one", folder, root)

        opening = scans()
        if surface == "list" and overlap:
            overlap[0].set()  # controls which do not recover at opening still release the contender
        initial = _read_legacy_surface(surface)
        if surface == "list":
            for _ in range(100):
                assert _read_legacy_surface(surface) == initial
            history.open_history("w1", "one", folder, root)
            history.release_history()
        reports.put(
            (surface, initial | {"opening_scans": opening, "later_scans": scans() - opening})
        )
    except BaseException as error:
        reports.put(("worker_error", f"{surface}: {type(error).__name__}: {error}"))
        raise
    finally:
        history.close_history()
        if surface == "list" and overlap:
            overlap[2].set()


def _assert_legacy_reviews_recovered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, first: str
) -> None:
    root, folder = tmp_path / "data", tmp_path / "workspace"
    monkeypatch.setenv(history.DATA_ROOT_ENV, str(root))
    monkeypatch.setenv("ALPHALATTICE_MODEL_STORE", str(tmp_path / "empty-models"))
    history.open_history("w1", "one", folder, root)
    try:
        history.record("goal.set", ("goal", "g"), {"title": "Legacy review"})
        if first == "degraded":
            history.record_review(
                "goal", "g", "success", experiences.note_text("H", "M", "Available", ["L"]), "A"
            )
        log = history.held()
        pending = experiences.record_note(
            log,
            "goal",
            "g",
            "success",
            experiences.note_text("H", "M", "legacywitness", ["L"]),
            workspace="w1",
            actor=("agent", "A"),
        )
        log.flush()
        assert not log.read("SELECT 1 FROM experience_version WHERE note_seq = ?", (pending,))
    finally:
        history.close_history()

    processes = get_context("spawn")
    messages = processes.Queue()
    overlap = tuple(processes.Event() for _ in range(3)) if first == "list" else ()
    roles = (first, "contender") if overlap else (first,)
    children = [
        processes.Process(
            target=_legacy_reader_process, args=(root, folder, role, messages, overlap)
        )
        for role in roles
    ]
    started = []
    try:
        for child in children:
            child.start()
            started.append(child)
        results = dict(messages.get(timeout=75) for _ in range(len(roles) + bool(overlap)))
        assert "worker_error" not in results, results.get("worker_error")
        response = results[first]
        assert len(response["ids"]) == 1
        assert response["later_scans"] == 0
        if first == "degraded":
            assert response["opening_scans"] == 0
            assert response["error"]["reason"] == "experience.recovery_incomplete"
        else:
            assert response["opening_scans"] == 1
            assert response["error"] is None
        if overlap:
            assert results["contended"] == "data_layer.host_running"
            contender = results["contender"]
            assert contender == response
    finally:
        for child in started:
            child.join(timeout=5)
            if child.is_alive():
                child.terminate()
                child.join()
        messages.close()
    assert all(child.exitcode == 0 for child in started)


@pytest.mark.proves("data_layer.host_history_records_or_refuses")
@pytest.mark.proves("data_layer.a_class_read_is_a_search_memory_span")
@pytest.mark.proves("data_layer.recorded_experiences_read_back")
@pytest.mark.parametrize("first", ["host", "list", "brief", "recall", "degraded"])
def test_a_host_records_its_workspace_and_a_second_host_is_refused_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, first: str
) -> None:
    """requirement: a Host records its workspace once by its folder, its steps and facts as given,
    and closes its history with its process's last Host; a Host that cannot hold or open its log is
    refused by name, recording nothing and holding no lock."""
    from alphalattice.control.product_host.composition import application_session
    from alphalattice.kernel.resources import task_parallel_width, worker_width

    history.close_history()  # the process's own root, if a test before this one took it
    if first != "host":
        _assert_legacy_reviews_recovered(tmp_path, monkeypatch, first)
        return

    root = tmp_path / "o'brien" / "data"  # a quote in the path is text in DuckDB's ATTACH
    monkeypatch.setenv(history.DATA_ROOT_ENV, str(root))  # the data root this process names
    folder = tmp_path / "workspace"
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", raising=False)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT", raising=False)
    with monkeypatch.context() as no_network:

        def no_socket(*args, **kwargs):
            raise AssertionError("an unconfigured Host opened a socket")

        no_network.setattr(socket, "socket", no_socket)
        history.open_history("w1", "one", folder, root)
        try:
            assert history.workspace_on_log(folder, "one") == "w1"
            # Goal conclusions need no trial; filters use the note's own fields.
            history.record("conclusion.drawn", ("goal", "no-trial"), text="Goal conclusion")
            history.record(
                "lesson.recorded",
                ("goal", "no-trial"),
                {"hypothesis_id": "h1", "method": "m1"},
                text="Attributed lesson",
            )
            request = SimpleNamespace(
                goal_id="no-trial",
                experience_hypothesis=None,
                experience_method=None,
                experience_workspace="w1",
                history_limit=25,
            )
            answer = _read_while_registry_writes(
                folder, monkeypatch, lambda: read_experience(request)
            )
            assert {n["text"] for n in answer.get("notes", [])} == {
                "Goal conclusion",
                "Attributed lesson",
            }
            answer = ExperienceAnswer.model_validate(answer)
            assert answer.trials == [] and len({n["note_id"] for n in answer.notes}) == 2
            request.experience_hypothesis, request.experience_method = "h1", "m1"
            assert [n["text"] for n in read_experience(request)["notes"]] == ["Attributed lesson"]
            request.experience_method = "other"
            assert read_experience(request)["notes"] == []
            request.experience_hypothesis = request.experience_method = None
            request.experience_workspace = "w2"
            assert read_experience(request)["notes"] == []
            request.experience_workspace, request.history_limit = "w1", 1
            assert len(read_experience(request)["notes"]) == 1
            exists = "SELECT 1 FROM goal WHERE goal_id = 'g'"
            goal = ("goal.set", ("goal", "g"), {"title": "t"})
            with ThreadPoolExecutor(8) as pool:  # one Host's workers record the same goal at once
                seqs = list(pool.map(lambda _: history.record_new(exists, (), *goal), range(8)))
            assert sum(seq is not None for seq in seqs) == 1
            # A note on the goal records with its verdict and run; one missing a part, or on a
            # trial the log does not hold, is refused by name.
            note = {"hypothesis": "H", "method": "M", "conclusion": "C", "lessons": ["L"]}
            review = SimpleNamespace(review_subject="goal:g", review_verdict="success")
            with monkeypatch.context() as delayed:
                delayed.setattr(history_runtime, "render_in_background", lambda: None)
                recorded = record_experience(SimpleNamespace(**vars(review), review_note=note), "A")
            recorded = ExperienceRecordAnswer.model_validate(recorded)
            assert (recorded.status, recorded.verdict, recorded.place) == (
                "RECORDED",
                "success",
                [],
            )
            blank = SimpleNamespace(**vars(review), review_note=note | {"method": " "})
            assert record_experience(blank, "A")["failure_code"] == "experience.note_incomplete"
            review.review_subject = "trial:none"
            unheld = record_experience(SimpleNamespace(**vars(review), review_note=note), "A")
            assert unheld["failure_code"] == "experience.unit_unknown"
            # A class read of a trial the log does not hold is refused by its own code, through
            # the reader's process, never as the history being unavailable.
            ask = SimpleNamespace(experience_trial="none", experience_width=None)
            unknown = read_experience_class(SimpleNamespace(**vars(ask), experience_known_at=None))
            assert unknown["failure_code"] == "experience.trial_unknown"
            ask = SimpleNamespace(goal_id="none", experience_budget=None, experience_known_at=None)
            assert read_experience_brief(ask)["failure_code"] == "experience.goal_unknown"
            # A date's read goes through the reader's process for the Host's own workspace.
            before, now = ResearchHistory.as_of("2000-01-01"), ResearchHistory.as_of("2999-01-01")
            assert (before["failure_code"], now["workspace"]) == ("history.before_first_fact", "w1")
            assert answer_problem("RESEARCH_HISTORY", now) is None  # the history list contract
            assert before["first_fact_at"] > "2000-01-02"  # the time to ask again from
            # A recall finds the goal's review note, rendered, as the history knows it: from its
            # full-text half, naming the missing vector half, until the retrieval models are
            # installed; a model that is there but unreadable is refused by name.
            import re
            import zlib

            import numpy as np

            class Encoder:  # a stand-in for the static model: shared words or Han characters
                def __init__(self, _pack: Path) -> None:
                    pass

                def embed_passages(self, texts):
                    rows = np.full((len(texts), 512), 1e-3, dtype=np.float32)
                    for row, text in enumerate(texts):
                        for word in re.findall(r"[一-鿿]|\w+", text.lower()):
                            rows[row, zlib.crc32(word.encode()) % 512] += 1
                    return rows / np.linalg.norm(rows, axis=1, keepdims=True)

                def embed_query(self, text):
                    return self.embed_passages((text,))[0]

            class Reranker:
                def __init__(self, _pack: Path) -> None:
                    pass

                def score(self, query, passages, *, deadline):
                    return encoders.RerankScores(
                        tuple(float(len(passage)) for passage in passages), timed_out=False
                    )

            listed = read_experience(
                SimpleNamespace(**(vars(request) | {"goal_id": "g", "history_limit": 25}))
            )
            briefed = read_experience_brief(
                SimpleNamespace(goal_id="g", experience_budget=None, experience_known_at=None)
            )
            listed_ids = [item["experience_id"] for item in listed.get("experiences", [])]
            briefed_ids = [
                item["experience_id"]
                for part in briefed["parts"]
                for item in part["items"]
                if "experience_id" in item
            ]
            assert len(listed_ids) == 1 and listed_ids == briefed_ids
            ((experience_id,),) = history.held().read(
                "SELECT DISTINCT v.experience_id FROM experience_version v"
                " JOIN event n ON n.seq = v.note_seq WHERE n.event_id = ?",
                (recorded.note_id,),
            )
            assert listed_ids == [experience_id]
            projected = listed["experiences"][0]
            assert (projected["subject"], projected["verdict"], projected["standing"]) == (
                {"kind": "goal", "id": "g"},
                "success",
                "CURRENT",
            )
            assert projected["conclusion"] == note["conclusion"]
            assert projected["lessons"] == note["lessons"]
            assert listed["source_counts"]["recorded_experiences"] == 1
            assert briefed["source_counts"]["recorded_experiences"] == 1
            assert "recorded experiences 1" in listed["source_summary"]
            assert "recorded experiences 1" in briefed["source_summary"]
            ask = SimpleNamespace(
                experience_query="C",
                experience_workspace=None,
                experience_known_at=None,
                experience_limit=None,
            )
            from alphalattice.capabilities.knowledge import model_store

            store = tmp_path / "models"
            with monkeypatch.context() as models:
                models.setattr(model_store, "default_store_root", lambda: store)
                models.setattr(encoders, "StaticEncoder", Encoder)
                models.setattr(encoders, "Reranker", Reranker)
                raw_recall = recall_experience(ask)
                assert set(raw_recall["hits"][0]) == {
                    "experience_id",
                    "version",
                    "score",
                    "likeness",
                    "alike",
                    "recency",
                    "importance",
                    "standing",
                    "stale",
                    "text",
                    "lessons",
                    "classes",
                }
                lexical = ExperienceRecallAnswer.model_validate(raw_recall)
                assert len(lexical.hits) == 1 and lexical.vector_half is not None
                assert lexical.hits[0]["lessons"] == [
                    {"lesson": "L", "state": "unverified", "about": []}
                ]
                assert lexical.vector_half["state"] == "NOT_INSTALLED"
                assert "not installed" in lexical.vector_half["detail"]
                assert "retrieval-store --network" in lexical.vector_half["pack"]["install"]
                for pack in model_store.RETRIEVAL_STORE_PACKS:  # installed: both halves run
                    model_store.pack_directory(store, pack).mkdir(parents=True)
                models.setattr(model_store, "verify_directory", lambda _dir, _pack: None)
                found = ExperienceRecallAnswer.model_validate(recall_experience(ask))
                assert found.score_type == "LIKENESS" and len(found.hits) == 1
                assert found.hits[0]["alike"] and lexical.hits[0]["alike"] is None
                assert found.hits[0]["standing"] == "CURRENT" and found.hits[0]["stale"] == []
                assert found.vector_half is None and found.hits[0]["classes"] == {}
                assert found.hits[0]["experience_id"] == lexical.hits[0]["experience_id"]
                recall.close()
                models.setattr(model_store, "verify_directory", lambda _dir, _pack: "missing x")
                refused = recall_experience(ask)  # there, but not the pinned files
            assert refused["failure_code"] == "experience.recall_model_unreadable"
            assert "retrieval-store --network" in refused["pack"]["install"]
            recall.close()
            # A new selection is made whether or not world can be read: this Host's reader holds
            # no world catalog, so no market condition is recorded and nothing is refused.
            window = {"cutoff_us": 1, "universe": "sp500"}
            made = history.selection(window, actor=("agent", "claude"))
            # A trial's kept return series names a trial the log holds, else is refused by name.
            with pytest.raises(DataError, match="no trial") as refused:
                history.record_return_series("none", ["2015-01"], [0.01])
            assert refused.value.failure.code == "data_layer.trial_unknown"
            # A render holds the log guard. A registry writer holding that guard can still look
            # up the Host state under the state lock; the render does not hold it.
            inside, go, held = threading.Event(), threading.Event(), {}

            def render_pending(*_: object) -> list[str]:
                inside.set()
                go.wait(5)
                return []

            with monkeypatch.context() as patch:
                patch.setattr(experiences, "refresh_rendered", render_pending)
                render = threading.Thread(target=history.render_experiences, daemon=True)
                render.start()
                assert inside.wait(5)
                held["lock"] = history._lock.acquire(timeout=3)
                if held["lock"]:
                    history._lock.release()
                go.set()
                render.join(5)
            assert held["lock"] and not render.is_alive()
            attrs = {"operation": "STATUS", "caller": "HUMAN", "subject": {"goal_id": "g1"}}
            assert history.begin("product.operation", attrs | {"request_fields": ["task_id"]})
            failed = history.begin("product.operation", attrs)
            history.finish(
                failed, "product.operation", attrs | {"failure_code": "x.refused"}, failed=True
            )
            at = datetime(2026, 11, 15, 12, tzinfo=UTC)
            with history.step("host.request", {}, operation="STATUS"):
                history.fact("agent.activity", {"event_kind": "n"}, text="Read it.", at=at)
            history.record("hypothesis.stated", ("hypothesis", "h1"), {"goal_id": "g"}, text="H")
            by = ("agent", "researcher")
            issued = history.record_hypothesis("g", "claim", "Claim", by)
            assert history.record_hypothesis("g", "claim", "Claim", by) == issued
            with pytest.raises(ValueError, match=r"goal\.duplicate_identifier"):
                history.record_hypothesis("g", "claim", "Different", by)
            history.record(
                "workspace.created", ("workspace", "w2"), {"name": "two"}, workspace="w2"
            )
            history.record("hypothesis.stated", ("hypothesis", "h2"), text="Other", workspace="w2")
            assert history.hypothesis_goal("h1", expected_goal="g") == "g"
            for hypothesis, expected, reason in (
                ("missing", None, "hypothesis_unknown"),
                ("h2", None, "hypothesis_workspace"),
                ("h1", "other", "hypothesis_goal"),
            ):
                with pytest.raises(ValueError, match=reason):
                    history.hypothesis_goal(hypothesis, expected_goal=expected)
            # a second Host, same process
            history.open_history("w3", "three", tmp_path / "second", root)
            history.release_history()
            assert history.recording()  # the first Host still records
            history.release_history()
            assert not history.recording() and history.holding() is None
        finally:
            history.close_history()
    _assert_implicit_open_follows_copy_exit(tmp_path / "closing-copy", monkeypatch)
    # The same process shares the attached catalog but closes each reader's cursor.
    import duckdb

    from alphalattice.foundation.data_layer.root import catalog

    assert catalog(root) is not None
    monkeypatch.setattr(history_runtime, "data_root", lambda: root)
    surfaces = []
    try:
        for _ in range(2):
            with history.catalog_session() as cursor:
                assert cursor.execute("SELECT 1").fetchone() == (1,)
                surfaces.append(history._catalog_surfaces[root])
            with pytest.raises(duckdb.ConnectionException, match="closed"):
                cursor.execute("SELECT 1")
        assert surfaces[0] is surfaces[1]
        # A standalone covariance proof takes the surface's identity and reads the archive on it:
        # no file identity read again, and no second SQLite library beside the engine's catalog.
        from alphalattice.foundation.data_layer import risk_history
        from alphalattice.foundation.data_layer import root as root_module

        admitted = [("2024-01-02", "artifact", "COMMITTED", 1, "matrix")]  # one admitted profile

        @contextmanager
        def log_reads(_root: Path) -> Iterator[Any]:
            yield SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchall=lambda: admitted))

        with monkeypatch.context() as unread:
            unread.setattr(history_runtime.FileDigestTrust, "identity", staticmethod(_unread))
            unread.setattr(root_module, "sqlite3", SimpleNamespace(connect=_unread, **_SQLITE))
            unread.setattr(risk_history, "data_root", lambda: root)
            unread.setattr(risk_history, "read_committed_log", log_reads)
            assert risk_history.covariance_chunk_versions([("chunk", "axis")]) == (None,)
            with history.held_catalog(root) as (_, identity):
                assert identity == surfaces[0].catalog_identity is not None
        history._catalog_surfaces.pop(root).close()
        # With none open, it opens the surface the process's later reads use, and reads once.
        with history.held_catalog(root) as (_, identity):
            assert identity is not None
            assert history._catalog_surfaces[root].catalog_identity is identity
        _assert_a_read_outlives_another_commands_end(root)
    finally:
        history_runtime.release_catalog_surfaces()
    # The Host keeps the stage's prepared reader and the writer's transaction separate.
    query = (
        "SELECT value FROM lake.results.series WHERE artifact_id IN (SELECT unnest(?::VARCHAR[]))"
    )
    artifact = "test's artifact"
    with (
        override(Change("test-thread-cap", {"OMP_NUM_THREADS": "4"})),
        history.own_root(tmp_path / "results-root") as results_root,
    ):
        history.open_history("catalog-test", "Catalog test", tmp_path / "results", results_root)
        with history.catalog_projection("series", query, ([artifact],)) as result:
            assert result is None  # the write owner has yet to open the catalog
        port = history.store()
        assert port is not None
        settings = "SELECT current_setting('threads'), current_setting('async_threads')"
        assert port.lake.execute(settings).fetchone() == (4, 4)
        # The Task reader grant changes while the shared catalog keeps its opening width.
        with monkeypatch.context() as fixed, ExitStack() as application:
            arrow_resizes: list[int] = []
            resize_arrow = pa.set_cpu_count

            def record_arrow_resize(width: int) -> None:
                arrow_resizes.append(width)
                resize_arrow(width)

            fixed.setattr(pa, "set_cpu_count", record_arrow_resize)
            fixed.setattr(history_runtime, "data_root", lambda: results_root)
            session = application.enter_context(
                WorkspaceApplicationSession.acquire(tmp_path / "results")
            )
            session.task_control_registry.overlapping = lambda task: (
                task.task_kind == "factor_research"
            )
            write_queue_setting(
                session.workspace / "runtime",
                "2",
                chosen_by="HUMAN",
                chosen_at=datetime(2026, 10, 9, tzinfo=UTC),
                field="tasks_running",
            )
            # A six-processor Host gives the first Task two of its four polite cores.
            # The training Task requests one under load, so the wider reader stays applied.
            busy = iter((0.0, 5.0, 0.0))
            capacity = SimpleNamespace(
                allowed_logical_processor_ids=(0, 1, 2, 3, 4, 5),
                total_memory_bytes=4 * 1024**3,
                available_memory_bytes=4 * 1024**3,
            )
            fixed.setattr(execution, "runtime_machine_capacity", lambda: capacity)
            fixed.setattr(execution, "busy_logical_processors", lambda **_kw: next(busy))
            wider, narrower = (
                SimpleNamespace(
                    task_id=uuid4(), task_kind="factor_research", input=SimpleNamespace(payload={})
                )
                for _ in range(2)
            )

            def clock():
                return datetime(2026, 10, 9, tzinfo=UTC)

            context, wide = copy_context(), ExitStack()
            context.run(wide.enter_context, session.task_resources(wider, clock))
            initial_resizes = len(arrow_resizes)
            narrower.task_kind = "model_training_input_preparation"
            try:
                with session.task_resources(narrower, clock) as warm:
                    assert execution.TASK_LEASES.current() == 1
                    assert warm is None
                    grants = execution.CpuBudgetStore(session.workspace / "runtime")
                    admitted = grants.task_execution(narrower.task_id)
                    assert admitted is not None
                    assert reader_threads() == 2
                    assert len(arrow_resizes) == initial_resizes
                    assert port.lake.execute(settings).fetchone() == (4, 4)
                    context.run(wide.close)
                    assert execution.TASK_LEASES.holders() == (narrower.task_id,)
                    assert reader_threads() == 1
                    assert port.lake.execute(settings).fetchone() == (4, 4)
            finally:
                context.run(wide.close)
            session.task_control_registry.overlapping = lambda _task: False
            capacity.allowed_logical_processor_ids = (0, 1, 2, 3)
            with session.task_resources(wider, clock):  # a quiet four-CPU Host reserves one
                assert execution.TASK_LEASES.current() == 3
            fixed.setattr(execution, "busy_logical_processors", lambda **_kw: 3.0)
            with session.task_resources(narrower, clock):  # and reads the machine's load
                assert execution.TASK_LEASES.current() == 1
            narrower.task_kind = "workspace_preparation"
            fixed.setattr(
                application_session,
                "current_allowed_logical_processors",
                lambda: capacity.allowed_logical_processor_ids,
            )
            fixed.setattr(application_session, "busy_logical_processors", lambda *_a, **_kw: 0.0)
            with session.task_resources(narrower, clock):
                assert execution.TASK_LEASES.current() == 1
                live_workers = (worker_width(), task_parallel_width(3))
            assert (admitted.machine.busy_processors, live_workers) == (0.0, (2, 2))
            assert "4 after foreground headroom" in admitted.reason
            assert reader_threads() is None
            assert len(arrow_resizes) == initial_resizes
        port.lake.execute("BEGIN TRANSACTION").complete()
        try:
            port.lake.execute(
                "INSERT INTO lake.results.series VALUES (?, 'net', DATE '2024-11-18', 1.5)",
                (artifact,),
            ).complete()
            with history.catalog_projection("series", query, ([artifact],)) as result:
                assert result is not None and result.fetchall() == []
        except BaseException:
            port.lake.execute("ROLLBACK").complete()
            raise
        port.lake.execute("COMMIT").complete()
        with history.catalog_projection("series", query, (["another artifact"],)) as result:
            assert result is not None and result.fetchall() == []
        with history.catalog_projection("series", query, ([artifact],)) as result:
            assert result is not None and result.fetchall() == [(1.5,)]
    # A copy's root goes back with its hold, and the catalog read on it outside a Host with it.
    with history.own_root(results_root), history.catalog_session(results_root) as cursor:
        assert cursor is not None
    assert results_root.resolve() not in history._catalog_surfaces
    with closing(sqlite3.connect(root / "machine" / "log.sqlite")) as con:
        assert con.execute(
            "SELECT count(*) FROM event WHERE type = 'experience.read'"
        ).fetchone() == (6,)
        # Class and brief reads each record their result and omit the query and records.
        found = con.execute(
            "SELECT phase, json_remove(attrs, '$.definition_ids')"
            " FROM event WHERE type = 'search_memory' ORDER BY seq"
        ).fetchall()
        memory = {"gen_ai.operation.name": "search_memory", "gen_ai.memory.store.id": "experience"}
        condition = con.execute(
            "SELECT l.name, m.value FROM artifact a JOIN measure m USING (artifact_id)"
            " JOIN definition_lineage l ON l.definition_id = m.metric_id"
            " WHERE a.selection_id = ? ORDER BY l.name",
            (made,),
        ).fetchall()
        assert made is not None and condition == []
        assert [(phase, json.loads(attrs)) for phase, attrs in found if phase == "failed"] == [
            ("failed", memory),
            ("failed", memory),
        ]
        assert [json.loads(attrs) for phase, attrs in found if phase == "completed"] == [
            {**memory, "gen_ai.memory.record.count": 2}  # the review, and its lesson by itself
        ]
        rows = con.execute(
            "SELECT workspace_id, name, folder FROM workspace ORDER BY workspace_id"
        ).fetchall()
        second = str((tmp_path / "second").resolve())
        assert rows == [
            ("w1", "one", str(folder.resolve())),
            ("w2", "two", None),  # recorded for the hypothesis in another workspace
            ("w3", "three", second),
        ]
        rows = con.execute(
            "SELECT type, phase, span_id, started_us IS NOT NULL, attrs FROM event"
            " WHERE type IN ('product.operation', 'host.request') ORDER BY seq"
        ).fetchall()
        assert [row[:2] + row[3:4] for row in rows] == [
            ("product.operation", "started", False),  # the open one, logged before any end
            ("product.operation", "started", False),
            ("product.operation", "failed", True),
            ("host.request", "completed", True),
        ]
        assert json.loads(rows[1][4]) == attrs  # nested, as given
        assert json.loads(rows[2][4]) == attrs | {"failure_code": "x.refused"}  # its own, as given
        assert rows[1][2] == rows[2][2]
        fact = con.execute(
            "SELECT e.span_id, e.occurred_us, t.text FROM event e JOIN event_text t USING (seq)"
            " WHERE e.type = 'agent.activity'"
        ).fetchone()
        assert fact == (rows[3][2], int(at.timestamp() * 1_000_000), "Read it.")
        owned = (
            "SELECT name, owner FROM definition WHERE family = 'artifact_type' AND owner = 'host'"
        )
        assert sorted(con.execute(owned).fetchall()) == [
            ("market_condition", "host"),
            ("research_evidence", "host"),
            ("return_series", "host"),
        ]
    with HostLog.open(root), pytest.raises(DataError) as held:
        history.open_history("w1", "one", folder, root)
    assert held.value.failure.code == "data_layer.host_running"
    assert history.DATA_ROOT_ENV in str(held.value)  # the way on: a root of its own
    assert history.record("goal.set", ("goal", "g2"), {"title": "t"}) is None
    damaged = tmp_path / "damaged"  # a log that is not a database
    (damaged / "machine").mkdir(parents=True)
    (damaged / "machine" / "log.sqlite").write_bytes(b"not a database" * 100)
    with pytest.raises(DataError) as unopened:
        history.open_history("w1", "one", folder, damaged)
    assert unopened.value.failure.code == "data_layer.log_unavailable"
    assert not history.recording()
    assert history.read_experience(limit=1) is None
    monkeypatch.setattr(history_startup, "reading_session", lambda where: 1 / 0)
    with pytest.raises(DataError) as views:
        history.open_history("w1", "one", folder, root)
    assert views.value.failure.code == "data_layer.history_unavailable"
    assert not history.recording()
    HostLog.open(root).close()  # the refusal released the data root's lock


def _carried_results(tmp_path: Path):
    """A workspace whose catalog on its own root keeps an outcome and the three Portfolio kinds,
    each read back there: (workspace, its root, the results, what its root reads)."""
    from datetime import date
    from uuid import NAMESPACE_URL, uuid5

    import pyarrow as pa

    at = datetime(2024, 1, 2, 21, tzinfo=UTC)
    outcome = pa.table(
        {
            "listing_id": ["listing-aapl"],
            "symbol": ["AAPL"],
            "sequence": pa.array([0], pa.int32()),
            "formation_session": [date(2024, 1, 2)],
            "formation_close_at": [at],
            "entry_session": [date(2024, 1, 3)],
            "entry_open_at": [at],
            "holding_end_session": [date(2024, 1, 4)],
            "holding_end_open_at": [at],
            "actual_session_span": pa.array([1], pa.int16()),
            "entry_status": ["OPEN"],
            "holding_end_status": ["OPEN"],
            "entry_open_split_adjusted": [100.0],
            "holding_end_open_split_adjusted": [101.0],
            "period_dividend_split_adjusted": [0.0],
            "simple_return": [0.01],
            "entry_source_row_hash": [fixture_digest("1")],
            "holding_end_source_row_hash": [fixture_digest("2")],
            "row_hash": [fixture_digest("3")],
        }
    )
    series = pa.table({"name": ["value"], "session_date": [date(2024, 1, 2)], "value": [-0.0]})
    holding = pa.table(
        {
            "as_of": [date(2024, 1, 2)],
            "listing_id": [str(uuid5(NAMESPACE_URL, "listing-aapl"))],
            "weight": [1.0],
            "shares": [2.0],
        }
    )
    results = (
        ("portfolio_benchmark", fixture_digest("b"), "series", series),
        ("portfolio_execution_series", fixture_digest("c"), "series", series),
        ("portfolio_report_holding", fixture_digest("d"), "holding", holding),
    )
    workspace, source = tmp_path / "workspace", tmp_path / "source-root"
    workspace.mkdir()
    history.open_history("source", "workspace", workspace, source)
    try:
        history.write_execution_outcome(fixture_digest("a"), outcome)
        for kind, digest, table, values in results:
            history.write_portfolio_result(kind, digest, {"kind": kind}, values, result_table=table)
        expected = history.read_execution_outcome(fixture_digest("a"))
        held = {
            kind: history.read_portfolio_result(kind, digest, result_table=table)
            for kind, digest, table, _ in results
        }
    finally:
        history.close_history()
    return workspace, source, results, (outcome, expected, held)


def _proved(seen: list[tuple[Path, str]]):
    """Checks that admit every carried result and note what each was asked about."""

    def check(folder: Path, digest: str, _profile: object, _rows: object) -> None:
        seen.append((folder, digest))

    return dict.fromkeys(
        (
            "execution_outcome",
            "portfolio_benchmark",
            "portfolio_execution_series",
            "portfolio_report_holding",
        ),
        check,
    )


def _check_carried_legacy_panel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import pyarrow.parquet as pq

    from alphalattice.control.workspace_runtime.artifacts import artifact_metadata_hash
    from alphalattice.control.workspace_runtime.verified_facts import verified_file_digest
    from alphalattice.foundation.data_layer.governance import record_workspace_status
    from alphalattice.foundation.data_layer.panel_storage import (
        PanelArtifactResolver,
        bind_panel_input,
        open_legacy_input_part,
        open_panel_manifest_part,
    )

    source, target = tmp_path / "source-root", tmp_path / "target-root"
    original, consumer, copy = (tmp_path / name for name in ("original", "consumer", "copy"))
    for folder in (original, consumer, copy):
        folder.mkdir()
    logical, binding = fixture_digest("a"), fixture_digest("b")
    schema_metadata = {
        b"alphalattice.snapshot_kind": b"FeaturePanelChunk",
        b"alphalattice.chunk_hash": logical.encode(),
    }
    expected = pa.table({"factor": [-0.0, None]}).replace_schema_metadata(schema_metadata)
    resolver = PanelArtifactResolver(original / "artifacts")
    body = resolver._feature_panel_chunk_path(logical)
    body.parent.mkdir(parents=True)
    pq.write_table(expected, body)
    chunk = {
        "uri": resolver.feature_panel_chunk_uri(logical),
        "chunk_hash": logical,
        "metadata_hash": artifact_metadata_hash(schema_metadata),
    }
    history.open_history("original", "original", original, source)
    try:
        holder, proofs = bind_panel_input(resolver, (chunk,))
        assert proofs == ((logical, chunk["metadata_hash"], verified_file_digest(body), None),)
    finally:
        history.close_history()
    history.open_history("consumer", "consumer", consumer, source)
    try:
        document = consumer / "binding.json"
        document.write_text(
            json.dumps({"panel_source_workspace_id": holder, "panel_parts": proofs}),
            encoding="utf-8",
        )
        member = f"{blake3_filename(binding)}/manifest.json"
        history.keep_research_input(binding, [(member, document)])
        body.unlink()
        log = history.held(source)
        record_workspace_status(log, holder, "deleted")
        log.flush()
        view = history.research_input_root(binding, consumer) / blake3_filename(binding) / "source"
        worker = PanelArtifactResolver(view / "artifacts")
        protected = open_panel_manifest_part(worker, chunk)
        assert protected.rows().equals(expected, check_metadata=True)
        assert protected.raw_digest == proofs[0][2]
        assert not worker._feature_panel_chunk_path(logical).exists()
    finally:
        history.close_history()

    assert history.carry_research_inputs(consumer, copy, root=source) == 1
    monkeypatch.setenv(history.DATA_ROOT_ENV, str(target))
    keep, staged = inputs.keep_binding, []

    def keep_then_read(root, log, *args, **kwargs):
        keep(root, log, *args, **kwargs)
        staged.append(open_legacy_input_part(root, log.read, binding, holder, proofs[0]))
        assert staged[0].rows().equals(expected, check_metadata=True)

    monkeypatch.setattr(inputs, "keep_binding", keep_then_read)
    try:
        history.move_carried(copy, "copy")
        assert staged[0].path.name.endswith(inputs.STAGED) and not staged[0].path.exists()
        assert staged[0].rows().equals(expected, check_metadata=True)  # where its commit put it
        assert staged[0].raw_digest == proofs[0][2]
        assert not history.held().read("SELECT 1 FROM workspace WHERE workspace_id = ?", (holder,))
        view = history.research_input_root(binding, copy) / blake3_filename(binding) / "source"
        worker = PanelArtifactResolver(view / "artifacts")
        restored = open_panel_manifest_part(worker, chunk)
        assert restored.rows().equals(expected, check_metadata=True)
        assert restored.raw_digest == proofs[0][2]
        assert not worker._feature_panel_chunk_path(logical).exists()
    finally:
        history.close_history()


def _check_carried_panel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str) -> None:
    from alphalattice.foundation.data_layer.panel_storage import (
        PanelArtifactResolver,
        bind_panel_input,
        open_panel_manifest_part,
    )

    source, target = tmp_path / "source-root", tmp_path / "target-root"
    workspace, copy, other = (tmp_path / name for name in ("original", "copy", "other"))
    for folder in (workspace, copy, other):
        folder.mkdir()
    logical, binding = fixture_digest("a"), fixture_digest("b")
    rows = pa.table(
        {"factor": [-0.0, None], "materialization_receipt_hash": ["original", "original"]}
    )

    def publish(folder, table):
        return PanelArtifactResolver(folder / "artifacts").publish_feature_panel_chunk(
            table=table, content_hash=logical, metadata={"proof": "original"}
        )

    history.open_history("original", "original", workspace, source)
    try:
        first = publish(workspace, rows)
        assert first.storage is not None
        entry = {
            "uri": first.uri,
            "chunk_hash": logical,
            "metadata_hash": first.metadata_hash,
            "storage": first.storage.to_payload(),
        }
        original = open_panel_manifest_part(PanelArtifactResolver(workspace / "artifacts"), entry)
        expected_rows, expected_digest = original.rows(), original.raw_digest
        wire = json.dumps(
            {
                "panel_source_workspace_id": "original",
                "panel_parts": [
                    [logical, first.metadata_hash, original.raw_digest, first.storage.artifact_id]
                ],
            }
        ).encode()
        binding_file = workspace / "binding.json"
        binding_file.write_bytes(wire)
        path = f"{blake3_filename(binding)}/manifest.json"
        history.keep_research_input(binding, ((path, binding_file),))
    finally:
        history.close_history()

    assert history.carry_research_inputs(workspace, copy, root=source) == 1
    carried_files = history.carried_result_files(copy)
    assert len(carried_files) == 1
    (carried,) = carried_files
    if scenario == "panel-missing":
        carried.unlink()
    elif scenario == "panel-same":
        stamp = carried.stat()
        assert history.carry_results(workspace, copy, root=source) == 1
        current = carried.stat()
        assert (current.st_ino, current.st_mtime_ns) == (stamp.st_ino, stamp.st_mtime_ns)
    monkeypatch.setenv(history.DATA_ROOT_ENV, str(target))
    existing = None
    if scenario in {"panel-same", "panel-conflict"}:
        history.open_history("other", "other", other, target)
        try:
            values = (
                rows
                if scenario == "panel-same"
                else rows.set_column(0, "factor", pa.array([17.0, None]))
            )
            existing = publish(other, values)
            assert existing.storage is not None and existing.storage != first.storage
        finally:
            history.close_history()
    try:
        if scenario == "panel-missing":
            with pytest.raises(DataError) as refused:
                history.move_carried(copy, "copy")
            assert refused.value.failure.code == "data_layer.input_missing"
            assert first.storage.artifact_id in str(refused.value)
            return
        if scenario == "panel-conflict":
            with pytest.raises(DataError) as refused:
                history.move_carried(copy, "copy")
            assert refused.value.failure.code == "data_layer.panel_commitment_conflict"
            assert logical in str(refused.value)
            assert not history.research_input_kept(binding, copy)
        else:
            history.move_carried(copy, "copy")
            resolver = PanelArtifactResolver(copy / "artifacts")
            restored = open_panel_manifest_part(resolver, entry)
            assert restored.rows().equals(expected_rows, check_metadata=True)
            assert restored.raw_digest == expected_digest
            assert (history.research_input_root(binding, copy) / path).read_bytes() == wire
            assert bind_panel_input(resolver, (entry,))[1] == (
                (logical, first.metadata_hash, expected_digest, first.storage.artifact_id),
            )
            if existing is not None:
                assert restored.binding == existing.storage
                ledger = history.held()
                pairs = ledger.read(
                    "SELECT json_extract(a.shape, '$.source.artifact_id'),"
                    " json_extract(a.shape, '$.destination.artifact_id') FROM artifact a"
                    " JOIN definition_name d ON d.definition_id = a.type_id"
                    " WHERE d.name = 'feature_panel_part_reconciliation'"
                )
                assert [tuple(row) for row in pairs] == [
                    (first.storage.artifact_id, existing.storage.artifact_id)
                ]
                keys: list[Any] = []  # a part's file names its locators, so its key does too
                history.carry_results(
                    copy, tmp_path / "again", place=lambda target, key, write: keys.append(key)
                )
                assert [key[2:] for key in keys] == [(existing.storage, first.storage)]
        admissions = history.held().read(
            "SELECT count(*) FROM artifact a JOIN definition_name d ON d.definition_id = a.type_id"
            " WHERE d.name = 'feature_panel_part' AND a.content_digest = ?",
            (logical,),
        )
        assert admissions[0][0] == 1
    finally:
        history.close_history()


def _check_carried_alpha_publication(tmp_path: Path, *, bad_candidate_kind: bool) -> None:
    from datetime import date

    import pyarrow.parquet as pq

    from alphalattice.capabilities.domain_contracts.identity import canonical_hash
    from alphalattice.control.product_host.composition.application_session import (
        carried_result_checks,
    )
    from alphalattice.foundation.data_layer.history_surfaces import (
        ALPHA_CANDIDATE_SCORE,
        ALPHA_SELECTED_SCORE,
        read_surface_chunk,
        write_alpha_publication_chunk,
    )

    table = pa.table(
        {
            "formation_session": pa.array([date(2025, 1, 2)], type=pa.date32()),
            "listing_id": ["copy-listing"],
            "score": pa.array([None], type=pa.float64()),
            "availability": ["FEATURE_INCOMPLETE"],
        }
    )
    identity = {"decision_hash": fixture_digest("alpha decision")}
    digest = canonical_hash(
        {"schema": str(table.schema), "rows": table.to_pylist(), "identity": identity}
    )
    metadata_hash = canonical_hash(identity | {"content_hash": digest, "row_count": table.num_rows})
    metadata = {
        b"alphalattice.content_hash": digest.encode(),
        b"alphalattice.metadata_hash": metadata_hash.encode(),
    }
    kind = ALPHA_SELECTED_SCORE
    if bad_candidate_kind:
        kind = ALPHA_CANDIDATE_SCORE
        metadata[b"alphalattice.snapshot_kind"] = b"AlphaCurrentCandidateScoreChunk"
    body = table.replace_schema_metadata(metadata)
    workspace, source = tmp_path / "original", tmp_path / "original-root"
    copy, target = tmp_path / "copy", tmp_path / "copy-root"
    workspace.mkdir()
    copy.mkdir()
    history.open_history("original", "original", workspace, source)
    try:
        write_alpha_publication_chunk(kind, digest, body, identity=identity)
    finally:
        history.close_history()
    assert history.carry_results(workspace, copy, root=source) == 1
    if bad_candidate_kind:
        (path,) = history.carried_result_files(copy)
        carried = pq.read_table(path)
        profile_key = b"alphalattice.profile"
        profile = json.loads(carried.schema.metadata[profile_key])
        metadata[b"alphalattice.snapshot_kind"] = b"AnotherSnapshotKind"
        wrong_schema = body.schema.with_metadata(metadata)
        profile["schema"] = base64.b64encode(wrong_schema.serialize().to_pybytes()).decode()
        pq.write_table(
            carried.replace_schema_metadata({profile_key: json.dumps(profile).encode()}), path
        )
        try:
            with pytest.raises(
                DataError, match="the Alpha publication body differs from its seal"
            ) as refusal:
                history.open_history(
                    "copy", "copy", copy, target, carried_checks=carried_result_checks()
                )
            assert refusal.value.failure.code == "data_layer.carried_result_invalid"
        finally:
            history.close_history()
        assert history.carried_result_files(copy) == [path]
        with history.own_root(target):
            assert read_surface_chunk(kind, digest) is None
        return
    history.open_history("copy", "copy", copy, target, carried_checks=carried_result_checks())
    try:
        restored = read_surface_chunk(kind, digest)
        assert restored.equals(body, check_metadata=True)
        assert history.carried_result_files(copy) == []
    finally:
        history.close_history()


@pytest.mark.proves("data_layer.copy_carries_its_catalog_results")
@pytest.mark.parametrize(
    "path",
    [
        "copy",
        "kept-file-refused",
        "borrowed-close-failed",
        "panel-fresh",
        "panel-missing",
        "panel-legacy",
        "panel-same",
        "panel-conflict",
        "alpha-publication",
        "alpha-publication-bad-kind",
    ],
)
def test_a_copy_carries_its_outcomes_and_portfolio_results_to_another_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str
):
    """A carried result is admitted once its owner proves it, held and committed before its file
    goes, and a refusal releases only the refusing opening's history."""
    if path == "panel-legacy":
        _check_carried_legacy_panel(tmp_path, monkeypatch)
        return
    if path.startswith("alpha-publication"):
        _check_carried_alpha_publication(tmp_path, bad_candidate_kind=path.endswith("bad-kind"))
        return
    if path.startswith("panel-"):
        _check_carried_panel(tmp_path, monkeypatch, path)
        return
    if path == "kept-file-refused":
        _check_refused_kept_file(tmp_path)
        return
    if path == "borrowed-close-failed":
        _check_borrowed_root_close(tmp_path)
        return
    workspace, source, results, (outcome, expected, held) = _carried_results(tmp_path)
    copy, target = tmp_path / "copy", tmp_path / "copy-root"
    copy.mkdir()
    history.open_history("other", "other", tmp_path, target)  # the root keeps them already
    try:
        history.write_execution_outcome(fixture_digest("a"), outcome)
        for kind, digest, table, _ in results:
            history.write_portfolio_result(kind, digest, *held[kind], result_table=table)
    finally:
        history.close_history()

    assert history.carry_results(workspace, copy, root=source) == 4
    assert len(history.carried_result_files(copy)) == 4
    seen: list[tuple[Path, str]] = []
    durable: list[int] = []  # the copy's holds another process reads as the first file goes
    unlink = Path.unlink

    def observed(path: Path, missing_ok: bool = False) -> None:
        if history.CARRIED_RESULTS.as_posix() in path.as_posix() and not durable:
            log = target / "machine" / "log.sqlite"
            with closing(sqlite3.connect(f"file:{log.as_posix()}?mode=ro", uri=True)) as other:
                durable.append(
                    other.execute(
                        "SELECT count(*) FROM live_ref"
                        " WHERE root_kind = 'workspace' AND root_id = 'copy'"
                    ).fetchone()[0]
                )
        unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", observed)
    history.open_history("copy", "copy", copy, target, carried_checks=_proved(seen))
    monkeypatch.undo()
    try:
        assert sorted(seen) == sorted((copy, fixture_digest(digit)) for digit in "abcd")
        assert not history.carried_result_files(copy)  # admitted, and gone
        assert durable == [4]  # every hold committed before the first carried file went
        assert history.read_execution_outcome(fixture_digest("a")).equals(expected)
        for kind, digest, table, _ in results:
            profile, rows = history.read_portfolio_result(kind, digest, result_table=table)
            assert (profile, rows.cast(held[kind][1].schema)) == held[kind]
            assert history.portfolio_result_held(kind, digest, "copy")
    finally:
        history.close_history()

    stray = (
        copy
        / history.CARRIED_RESULTS
        / "results"
        / f"{blake3_filename(fixture_digest('e'))}.parquet"
    )
    stray.parent.mkdir(parents=True)
    stray.write_bytes(b"")
    with history.own_root(target):
        with pytest.raises(DataError) as refusal:
            history.open_history("copy", "copy", copy, carried_checks=_proved([]))
        assert refusal.value.failure.code == "data_layer.carried_result_invalid"
        assert history.holding() is None  # the opening that refused released its history
        history.open_history("other", "other", tmp_path)
        bound = history.opened_log()
        try:  # with another Host open, the refusing opening releases only its own reference
            with pytest.raises(DataError):
                history.open_history("copy", "copy", copy, carried_checks=_proved([]))
            assert history.holding() is not None
            assert history.opened_log() == bound  # and that Host keeps its own workspace
            assert stray.is_file()
        finally:
            history.release_history()
        assert history.holding() is None


def _check_refused_kept_file(tmp_path: Path) -> None:
    copy, root = tmp_path / "copy", tmp_path / "root"
    index = copy / arrays.CARRIED / kept_files.CARRIED
    index.parent.mkdir(parents=True)
    index.write_text(json.dumps([["missing.txt", fixture_digest("a")]]), encoding="utf-8")
    with history.own_root(root):
        with pytest.raises(DataError, match=r"missing\.txt") as raised:
            history.open_history("copy", "copy", copy)
        assert raised.value.failure.code == "data_layer.kept_file_missing"
        assert history.holding() is None and history.opened_log() is None


def _check_borrowed_root_close(tmp_path: Path) -> None:
    failure = RuntimeError("borrowed_work_failed")
    prior, borrowed = tmp_path / "prior", tmp_path / "borrowed"
    opened = []
    rolled_back = []

    def borrow():
        with history.own_root(borrowed):
            log = history_runtime.held()
            name = history_runtime.workspace_on_log(tmp_path, "borrowed", root=borrowed)
            with log.reading() as connection:
                log.record(
                    "workspace.opened",
                    ("workspace", name),
                    {"folder": str(tmp_path)},
                    workspace=name,
                    committed=rolled_back.append,
                )
                opened.append((log, connection))
                connection.set_authorizer(
                    lambda action, arg, *_: (
                        sqlite3.SQLITE_DENY
                        if action == sqlite3.SQLITE_TRANSACTION and arg == "COMMIT"
                        else sqlite3.SQLITE_OK
                    )
                )
            raise failure

    with history.own_root(prior):
        previous = history_runtime.held()
        with pytest.raises(RuntimeError, match="borrowed_work_failed") as raised:
            borrow()
        log, connection = opened[0]
        released = log._lock_file.closed
        if not released:
            connection.set_authorizer(None)
            log.close()  # Release the orphan deliberately exercised on the base.
        assert released
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connection.execute("SELECT 1")
        with HostLog.open(borrowed) as replacement:
            assert replacement is not log
        assert raised.value is failure
        assert history.holding() is previous and history.data_root() == prior
        assert rolled_back == [False]
        assert "not authorized" in raised.value.__notes__[0]
