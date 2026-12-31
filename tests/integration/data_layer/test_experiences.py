"""A review's note closes what it reviews in one unit with its run's aggregates, an ended trial
with none awaits review, and the Host renders each note into an experience it versions and a later
note replaces, the old one kept; a grown log replays its experiences equal."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import experience_read
from alphalattice.foundation.data_layer import (
    create_data_root,
    experiences,
    governance,
    history,
    recall,
)
from alphalattice.foundation.data_layer.chain import digest
from alphalattice.foundation.data_layer.log import HostLog, replay, uuid7
from alphalattice.foundation.data_layer.project import differences, recipe_key
from alphalattice.foundation.data_layer.reading import reading_session
from alphalattice.interface.local_application.answers import ANSWERS
from alphalattice.kernel.clock import wall_time_ns

TEST_SOURCE = "src/alphalattice/foundation/data_layer/experiences.py"
T0 = 1_794_700_000_000_000  # 2026-11-14, UTC
AGENT = {"workspace": "w1", "actor": ("agent", "claude")}
REQUESTED = {"type": "factor.run", "product_version": "0.2.8", "input_hash": "i", "plan_hash": "p"}
REQUESTED |= {
    "workflow_definition_hash": "d",
    "admitted_at": "2026-11-14T00:00:00Z",
    "goal_id": "g1",
}
USAGE = {"gen_ai.usage.input_tokens": 1200, "gen_ai.usage.output_tokens": 300, "cost_usd": 0.25}
NOTE = experiences.note_text(
    "Momentum pays", "12-1 momentum on the S&P 500", "It paid, thinly", ["Mind costs"]
)


def _world(log: HostLog, trials: int = 3) -> None:
    """A goal g1 with an ended task k1 whose trials t0.. ran under it (each ended but the last,
    t<trials-1>, which still runs), every run in its own trace with the agent's usage."""
    log.record("workspace.created", ("workspace", "w1"), {"name": "w1"})
    log.record("goal.set", ("goal", "g1"), {"title": "g1"}, workspace="w1", actor=("person", "me"))
    log.record("task.requested", ("task", "k1"), REQUESTED, version=2, trace="a" * 32, **AGENT)
    log.record("task", ("task", "k1"), phase="started", trace="a" * 32, span="1" * 16, **AGENT)
    for family, name, said in (
        ("method", "momentum", "Past return over a lookback."),
        ("universe", "sp500", "The S&P 500's members."),
    ):
        named = {"family": family, "name": name, "version": 1}
        spec = named | {"spec": {}, "status": "standard", "text": said}
        text = json.dumps(spec, sort_keys=True)
        log.record(
            "definition.registered", ("definition", f"{family}/{name}"), named, text=text, **AGENT
        )
    log.record(
        "selection.made", ("selection", "s1"), {"cutoff_us": 1, "universe": "sp500"}, **AGENT
    )
    recipe = recipe_key(log.require_lineage("method", "momentum"), 1, {})
    defined = {"method": "momentum", "method_version": 1, "params": {}, "recipe_key": recipe}
    log.record("recipe.defined", ("recipe", uuid7()), defined, **AGENT)
    for n in range(trials):
        trial, trace = f"t{n}", f"{n + 1:032x}"
        registered = {
            "selection_id": "s1",
            "recipe_key": recipe,
            "seeds": [n],
            "product_version": "x",
            "task_id": "k1",
        }
        log.record("trial.registered", ("trial", trial), registered, **AGENT)
        log.record(
            "trial", ("trial", trial), phase="started", trace=trace, span=f"{n + 1:016x}", **AGENT
        )
        if n == trials - 1:
            continue
        artifact = digest(f"{trial}/result".encode())
        produced = {
            "type": "backtest",
            "type_version": 1,
            "meaning": "Does momentum pay?",
            "recipe_key": recipe,
            "selection_id": "s1",
            "trial_id": trial,
            "storage": "none",
            "identity_kind": "recipe",
        }
        log.record("artifact.produced", ("artifact", artifact), produced, **AGENT)
        measures = {
            "trial_id": trial,
            "measures": [["sharpe", 1, {}, 0.5 + n], ["ic_mean", 1, {"horizon_days": 21}, 0.03]],
        }
        log.record("result.recorded", ("artifact", artifact), measures, **AGENT)
        log.record(
            "trial",
            ("trial", trial),
            {"result_artifact": artifact, **USAGE},
            phase="completed",
            trace=trace,
            span=f"{n + 1:016x}",
            started_us=T0 + n,
            occurred_us=T0 + n + 4_000_000,
            **AGENT,
        )
    log.record(
        "task",
        ("task", "k1"),
        USAGE,
        phase="completed",
        trace="a" * 32,
        span="1" * 16,
        started_us=T0,
        **AGENT,
    )


@pytest.fixture
def world(tmp_path):
    """A data root holding the world, and its open log."""
    root = tmp_path / "data"
    create_data_root(root)
    with HostLog.open(root, now_us=T0) as log:
        _world(log)
        yield root, log


def _note(log: HostLog, layer: str, unit: str, verdict: str = "success", text: str = NOTE) -> int:
    return experiences.record_note(
        log, layer, unit, verdict, text, workspace="w1", actor=("agent", "claude")
    )


def _review_task(log: HostLog, task: str, trials: list[str]) -> int:
    """A task of kind review that ran in its own trace, and its note naming the trials it
    reviewed."""
    requested, trace = REQUESTED | {"type": "review", "input_hash": task}, "b" * 32
    log.record("task.requested", ("task", task), requested, version=2, trace=trace, **AGENT)
    for phase in ("started", "completed"):
        log.record(
            "task", ("task", task), phase=phase, trace=trace, span="2" * 16, started_us=T0, **AGENT
        )
    return experiences.record_note(
        log, "task", task, "success", NOTE, workspace="w1", actor=("agent", "claude"), trials=trials
    )


def _one(log: HostLog, sql: str, *args):
    return tuple(log.read(sql, args)[0])


def _review(root: Path, log: HostLog) -> dict[str, str | None]:
    """Each trial's review state as the experience view reads it."""
    log.flush()
    session = reading_session(root)
    try:
        return dict(session.execute("SELECT trial_id, review FROM experience").fetchall())
    finally:
        session.close()


@pytest.mark.proves("data_layer.a_note_closes_what_it_reviews")
def test_a_note_closes_what_it_reviews_in_one_unit_with_its_aggregates(world):
    """A trial's note is one event with its verdict and run aggregates that closes the trial (a
    task's and a goal's close theirs); one on a running trial, or citing no fact of its workspace,
    leaves nothing, and its lessons are read back beside the facts they cite."""
    root, log = world
    events = log.read("SELECT count(*) FROM event")[0][0]
    with pytest.raises(DataError) as refused:
        _note(log, "trial", "t2")
    assert refused.value.failure.code == "data_layer.review_before_its_end"
    log.record("workspace.created", ("workspace", "w2"), {"name": "w2"})
    for layer, unit, code in (  # another workspace's units: refused, nothing read or recorded
        ("trial", "t1", "data_layer.review_workspace_disagrees"),
        ("task", "k1", "data_layer.review_workspace_disagrees"),
        ("goal", "g1", "data_layer.review_unknown_goal"),
    ):
        with pytest.raises(DataError) as refused:
            experiences.record_note(
                log, layer, unit, "success", NOTE, workspace="w2", actor=AGENT["actor"]
            )
        assert refused.value.failure.code == code
    elsewhere = log.record("goal.set", ("goal", "g2"), {"title": "g2"}, workspace="w2")
    (other,) = _one(log, "SELECT event_id FROM event WHERE seq = ?", elsewhere)
    for fact in (uuid7(), other):  # a cited fact the log lacks, or another workspace's: refused
        lessons = [{"lesson": "Mind costs", "facts": [fact]}]
        text = json.dumps({"hypothesis": "H", "method": "M", "conclusion": "C", "lessons": lessons})
        with pytest.raises(DataError) as refused:
            _note(log, "trial", "t1", text=text)
        assert refused.value.failure.code == "experience.fact_unresolved"
    events += 2  # w2's creation and its goal
    assert log.read("SELECT count(*) FROM event")[0][0] == events
    (goal_set,) = _one(log, "SELECT event_id FROM event WHERE subject_id = 'g1'")
    lessons = [{"lesson": "Costs ate it", "facts": [digest(b"t1/result"), goal_set]}, "Mind costs"]
    seq = _note(log, "trial", "t1", text=experiences.note_text("H", "M", "C", lessons))
    experiences.render_pending(log, root / "blobs")
    (body,) = _one(log, "SELECT body FROM experience_version ORDER BY recorded_seq DESC LIMIT 1")
    read = (root / "blobs" / body.removeprefix("blake3:")).read_text("utf-8").split("## Lessons")
    assert [line.rsplit(", ", 1)[0] for line in read[1].strip().splitlines()] == [
        "- Costs ate it",  # read beside its facts, by id: a UUIDv7, then a BLAKE3
        f"  - Fact: event {goal_set}, goal.set",
        f"  - Fact: artifact {digest(b't1/result')}, Does momentum pay?",
        "- Mind costs (uncited)",
    ]
    attrs = json.loads(_one(log, "SELECT attrs FROM event WHERE seq = ?", seq)[0])
    assert attrs == {
        "verdict": "success",
        **USAGE,
        "seconds": 4.0,
        "place": [{"metric": "sharpe", "version": 1, "n": 2, "z": 0.707107}],
    }
    assert _one(log, "SELECT reviewed_seq FROM trial WHERE trial_id = 't1'") == (seq,)
    task = _note(log, "task", "k1", "inconclusive")
    assert _one(log, "SELECT reviewed_seq FROM task WHERE task_id = 'k1'") == (task,)
    goal = _note(log, "goal", "g1", "failure")
    assert _one(log, "SELECT state, closed_seq FROM goal WHERE goal_id = 'g1'") == ("done", goal)
    goal_attrs = json.loads(_one(log, "SELECT attrs FROM event WHERE seq = ?", goal)[0])
    assert (
        goal_attrs["gen_ai.usage.input_tokens"] == 3 * 1200
    )  # the task's trace and both ended trials'


def _check_review_usage(root, log, review, made, monkeypatch):
    """An unanswered measure stays missing; a reported zero keeps its value."""
    attrs = json.loads(_one(log, "SELECT attrs FROM event WHERE seq = ?", review)[0])
    assert not USAGE.keys() & attrs.keys()
    (body,) = _one(log, "SELECT body FROM experience_version WHERE experience_id = ?", made)
    note = (root / "blobs" / body.removeprefix("blake3:")).read_text("utf-8")
    usage_line = next(line for line in note.splitlines() if line.startswith("- Run:"))
    assert usage_line.count("not reported") == len(USAGE)

    asked = SimpleNamespace(
        review_subject="task:r1",
        review_verdict="success",
        review_note={"hypothesis": "Input", "method": "Count", "conclusion": "Done", "lessons": []},
    )
    held = attrs | {
        "note_id": str(made),
        "lessons": [],
        "gen_ai.usage.output_tokens": 0,
        "cost_usd": 0.0,
    }
    monkeypatch.setattr(history, "record_review", lambda *_: held)
    found = experience_read.record_experience(asked, "agent")
    said = ANSWERS["EXPERIENCE_RECORD"].model_validate(found)
    assert (said.input_tokens, said.output_tokens, said.cost_usd) == (None, 0, 0.0)
    assert said.detail is None
    assert "not reported" in said.usage_notice and "input_tokens" in said.usage_notice
    assert "output_tokens" not in said.usage_notice and "cost_usd" not in said.usage_notice


@pytest.mark.proves("data_layer.an_ended_trial_awaits_its_review")
def test_an_ended_trial_with_no_note_awaits_review(world):
    """The experience view reads an ended trial with no note as awaiting review, a running one as
    neither, and a reviewed one as reviewed."""
    root, log = world
    assert _review(root, log) == {"t0": "awaiting", "t1": "awaiting", "t2": None}
    _note(log, "trial", "t0")
    assert _review(root, log) == {"t0": "reviewed", "t1": "awaiting", "t2": None}


@pytest.mark.proves("data_layer.each_note_renders_a_versioned_experience")
@pytest.mark.parametrize(
    ("path", "notes", "renderers", "versions"),
    [
        pytest.param("render-and-version", 1, (1, 2), {1: [1, 2]}, id="render-and-version"),
        pytest.param("repair-torn-body", 1, (1,), {1: [1]}, id="repair-torn-body"),
        pytest.param(
            "replace-with-the-old-kept", 2, (1,), {1: [1], 2: [1]}, id="replace-with-the-old-kept"
        ),
        pytest.param("multi-trial-review", 0, (1,), {}, id="multi-trial-review"),
    ],
)
def test_the_host_renders_a_note_into_an_experience_it_versions_and_replaces(
    world, monkeypatch, path, notes, renderers, versions
):
    """Each note becomes an experience of its own, versioned by renderer and replaced on its layer
    with the old one kept; a review task's experience names each trial it reviewed."""
    root, log = world
    if path == "multi-trial-review":
        with pytest.raises(DataError) as refused:  # only a review task names trials
            experiences.record_note(
                log,
                "task",
                "k1",
                "success",
                NOTE,
                workspace="w1",
                actor=AGENT["actor"],
                trials=["t0"],
            )
        assert refused.value.failure.code == "data_layer.review_trials_need_a_review_task"
        log.record("workspace.created", ("workspace", "w2"), {"name": "w2"})
        elsewhere = {k: v for k, v in REQUESTED.items() if k != "goal_id"} | {"type": "review"}
        other = {"workspace": "w2", "actor": AGENT["actor"], "trace": "c" * 32}
        log.record("task.requested", ("task", "r2"), elsewhere, version=2, **other)
        for phase in ("started", "completed"):
            log.record("task", ("task", "r2"), phase=phase, span="3" * 16, started_us=T0, **other)
        with pytest.raises(DataError) as refused:  # another workspace's trial is not its to name
            experiences.record_note(
                log,
                "task",
                "r2",
                "success",
                NOTE,
                workspace="w2",
                actor=AGENT["actor"],
                trials=["t0"],
            )
        assert refused.value.failure.code == "data_layer.review_workspace_disagrees"
        review = _review_task(log, "r1", ["t1", "t0"])
        (made,) = experiences.render_pending(log, root / "blobs")[-1:]
        _check_review_usage(root, log, review, made, monkeypatch)
        assert _one(log, "SELECT experience_id FROM task WHERE task_id = 'r1'") == (made,)
        assert _one(log, "SELECT task_id FROM experience_made WHERE experience_id = ?", made) == (
            "r1",
        )
        named = "SELECT trial_id, role FROM trial_experience WHERE experience_id = ? ORDER BY 1"
        assert [tuple(r) for r in log.read(named, (made,))] == [
            ("t0", "reviewed"),
            ("t1", "reviewed"),
        ]
        records, total = experiences.recorded(log, workspace="w1", goal="g1")
        assert total == 1
        assert [(item["experience_id"], item["subject"]) for item in records] == [
            (made, {"kind": "task", "id": "r1"})
        ]
        assert experiences.recorded(log, workspace="w2") == ([], 0)
        log.record("goal.set", ("goal", "g2"), {"title": "Peer"}, **AGENT)
        log.record("goal.set", ("goal", "g3"), {"title": "Elsewhere"}, workspace="w2")
        _note(log, "goal", "g2")
        experiences.record_note(
            log, "goal", "g3", "success", NOTE, workspace="w2", actor=AGENT["actor"]
        )
        peer, _other = experiences.render_pending(log, root / "blobs")
        records, total = experiences.recorded(log, workspace="w1", goal="g1", related=("g2", "g3"))
        assert total == 2
        assert [item["experience_id"] for item in records] == [made, peer]
        return
    seqs = [
        _note(log, "trial", "t1", text=experiences.note_text("H", "M", f"conclusion {n}", []))
        for n in range(notes)
    ]
    synced: list[os.stat_result] = []
    if path == "repair-torn-body":
        render, fsync = experiences.render, os.fsync

        def render_with_torn_body(note, written, facts=None):
            body = render(note, written, facts)
            name = digest(body).removeprefix("blake3:")
            (root / "blobs" / name).write_bytes(body[:-1] + b"\0")
            return body

        def record_sync(descriptor):
            fsync(descriptor)
            synced.append(os.fstat(descriptor))

        monkeypatch.setattr(experiences, "render", render_with_torn_body)
        monkeypatch.setattr(os, "fsync", record_sync)
    made = []
    for renderer in renderers:
        monkeypatch.setattr(experiences, "RENDERER_VERSION", renderer)
        made += experiences.render_pending(log, root / "blobs")
    ids = list(dict.fromkeys(made))
    assert [
        list(r)
        for r in log.read(
            "SELECT experience_id, version, note_seq, renderer_version FROM experience_version"
            " ORDER BY recorded_seq"
        )
    ] == [
        [ids[n - 1], v, seqs[n - 1], renderers[v - 1] if path == "render-and-version" else 1]
        for n, vs in versions.items()
        for v in vs
    ]
    current = _one(log, "SELECT experience_id FROM trial WHERE trial_id = 't1'")[0]
    assert current == ids[-1]
    rows = log.read(
        "SELECT experience_id, task_id, replaced_seq FROM experience_made ORDER BY made_seq"
    )
    assert [(r[0], r[1], r[2] is not None) for r in rows] == [(i, "k1", i != current) for i in ids]
    for body, size in log.read("SELECT body, size FROM experience_version"):
        file = root / "blobs" / body.removeprefix("blake3:")
        kept = file.read_bytes()
        assert (digest(kept), len(kept)) == (body, size)
        if path == "repair-torn-body":
            assert any(os.path.samestat(file.stat(), found) for found in synced)
    if path == "render-and-version":
        from alphalattice.foundation.data_layer.knowledge import KnowledgeStore

        store = KnowledgeStore(log)
        version_id = store.publish_experience(
            workspace_id="w1", experience_id=current, version=1, blobs=root / "blobs"
        )
        assert version_id == store.publish_experience(
            workspace_id="w1", experience_id=current, version=1, blobs=root / "blobs"
        )
        admitted = store.read_revision("w1", current, 1)
        assert (admitted.origin.kind, admitted.origin.source_id, admitted.origin.version) == (
            "experience",
            current,
            "1",
        )
        assert admitted.content is None
        known = admitted.origin.known_us
        content = store.experience_body(
            workspace_id="w1",
            experience_id=current,
            version=1,
            blobs=root / "blobs",
            cutoff_us=known,
        )
        assert "conclusion 0" in content
        with pytest.raises(DataError, match="experience"):
            store.experience_body(
                workspace_id="w1",
                experience_id=current,
                version=1,
                blobs=root / "blobs",
                cutoff_us=known - 1,
            )
        with pytest.raises(DataError, match="experience"):
            store.publish_experience(
                workspace_id="w2", experience_id=current, version=1, blobs=root / "blobs"
            )
    if path == "replace-with-the-old-kept":
        import numpy as np

        from alphalattice.foundation.data_layer.knowledge import HybridSearch, KnowledgeStore

        store = KnowledgeStore(log)
        recipe = store.recipe(recall._recipe())
        model = store.model({"model": "test"}, dimension=2)
        for source in ids:
            version_id = store.publish_experience(
                workspace_id="w1", experience_id=source, version=1, blobs=root / "blobs"
            )
            named = _one(
                log, "SELECT body FROM experience_version WHERE experience_id = ?", source
            )[0]
            body = (root / "blobs" / named.removeprefix("blake3:")).read_text(encoding="utf-8")
            chunks = store.index_chunks(version_id=version_id, recipe_id=recipe, content=body)
            store.embeddings(
                tuple(chunk.digest for chunk in chunks),
                recipe_id=recipe,
                model_id=model,
                encode=lambda missing: np.asarray([(1, 0)] * len(missing), dtype=np.float32),
            )
        retired_at = _one(
            log,
            "SELECT e.recorded_us FROM experience_made m JOIN event e ON e.seq = m.replaced_seq"
            " WHERE m.experience_id = ?",
            ids[0],
        )[0]
        with store.vector_index(recipe_id=recipe, model_id=model, directory=root) as index:
            for cutoff, expected in ((retired_at - 1, ids[0]), (retired_at, ids[1])):
                lexical = store.lexical("conclusion", store.scope(workspace="w1", cutoff_us=cutoff))
                vector = index.search(
                    np.asarray([1, 0], dtype=np.float32),
                    store.scope(workspace="w1", cutoff_us=cutoff),
                )
                assert {hit.source_id for hit in lexical} == {expected}
                assert {hit.source_id for hit in vector} == {expected}
            for superseded, expected in ((True, {ids[0]}), (None, set(ids))):
                lexical = store.lexical(
                    "conclusion",
                    store.scope(workspace="w1", cutoff_us=retired_at, superseded=superseded),
                )
                vector = index.search(
                    np.asarray([1, 0], dtype=np.float32),
                    store.scope(workspace="w1", cutoff_us=retired_at, superseded=superseded),
                )
                assert {hit.source_id for hit in lexical} == expected
                assert {hit.source_id for hit in vector} == expected

            class Encoder:
                def embed_query(self, _: str) -> np.ndarray:
                    return np.asarray([1, 0], dtype=np.float32)

            class Reranker:
                def score(self, *_: object) -> None:
                    return None

            def body(hit, cutoff):
                return store.experience_body(
                    workspace_id="w1",
                    experience_id=hit.source_id,
                    version=int(hit.version),
                    blobs=root / "blobs",
                    cutoff_us=cutoff,
                )

            search = HybridSearch(store, index, Encoder(), Reranker(), body)
            hit = search.retrieve(
                "conclusion", language="en", workspace="w1", cutoff_us=retired_at
            ).hits[0]
            assert hit.hit.source_id == ids[1] and hit.hit.version == "1"
            assert "conclusion 1" in hit.text
            assert _one(
                log,
                "SELECT task_id FROM experience_made WHERE experience_id = ?",
                hit.hit.source_id,
            ) == ("k1",)
    assert experiences.render_pending(log, root / "blobs") == []  # nothing is rendered twice


@pytest.mark.proves("data_layer.an_experience_renders_again_equal")
@pytest.mark.parametrize("renderer", [1, 2], ids=["bodies-gone", "bodies-gone-and-a-new-renderer"])
def test_a_refresh_writes_each_note_before_it_renders_the_next(tmp_path, monkeypatch, renderer):
    """However many are due, one body is held at a time, and no note is rendered twice."""
    root, did = tmp_path / "data", []
    create_data_root(root)
    render, keep = experiences.render, experiences.keep_body
    with HostLog.open(root, now_us=T0) as log:
        _world(log, trials=4)
        for n in range(3):
            _note(log, "trial", f"t{n}", text=experiences.note_text("H", "M", f"trial {n}", []))
        monkeypatch.setattr(experiences, "RENDERER_VERSION", 1)
        made = experiences.render_pending(log, root / "blobs")
        bodies = {path.name: path.read_bytes() for path in (root / "blobs").iterdir()}
        for name in bodies:
            (root / "blobs" / name).unlink()
        monkeypatch.setattr(experiences, "RENDERER_VERSION", renderer)
        monkeypatch.setattr(
            experiences,
            "render",
            lambda note, *of: did.append(note["subject_id"]) or render(note, *of),
        )
        monkeypatch.setattr(experiences, "keep_body", lambda *of: did.append("kept") or keep(*of))

        again = experiences.refresh_rendered(log, root / "blobs")

        assert did == ["t0", "kept", "t1", "kept", "t2", "kept"]
        assert again == ([] if renderer == 1 else made)
        assert {path.name: path.read_bytes() for path in (root / "blobs").iterdir()} == bodies
        assert experiences.refresh_rendered(log, root / "blobs") == []


@pytest.mark.proves("data_layer.an_experience_renders_again_equal")
def test_a_grown_log_replays_its_experiences_equal(tmp_path, monkeypatch):
    """A log grown to many trials, each reviewed, rendered, re-rendered and some replaced, replays
    ALL EQUAL from its events, and each body renders again to the bytes its event named."""
    root = tmp_path / "data"
    create_data_root(root)
    with HostLog.open(root, now_us=T0) as log:
        _world(log, trials=201)
        for n in range(200):
            _note(
                log,
                "trial",
                f"t{n}",
                text=experiences.note_text("H", "M", f"trial {n}", [f"lesson {n}"]),
            )
        for n in range(0, 200, 10):
            _note(log, "trial", f"t{n}", "failure")
        _note(log, "task", "k1")
        _review_task(log, "r1", [f"t{n}" for n in range(0, 200, 7)])
        sets, alone = [], []
        record_set, append = log.record_set, log.append
        monkeypatch.setattr(
            log, "record_set", lambda rows, **kw: sets.append(len(rows)) or record_set(rows, **kw)
        )
        monkeypatch.setattr(
            log, "append", lambda row, *a, **kw: alone.append(row["type"]) or append(row, *a, **kw)
        )
        made = experiences.render_pending(log, root / "blobs")
        monkeypatch.undo()
        log.flush()
    assert len(made) == 222
    assert (sets, alone) == ([222], [])  # the experiences are one set, none written alone
    with (
        closing(sqlite3.connect(root / "machine" / "log.sqlite")) as source,
        closing(replay(source, tmp_path / "replayed.sqlite")) as again,
    ):
        assert differences(source, again) == []
        replaced = again.execute(
            "SELECT count(*) FROM experience_made WHERE replaced_seq IS NOT NULL"
        ).fetchone()
        assert tuple(replaced) == (20,)
        named = again.execute("SELECT count(*) FROM trial_experience WHERE role = 'reviewed'")
        assert tuple(named.fetchone()) == (29,)


@pytest.fixture
def models(monkeypatch, tmp_path):
    """Recall's packs stand installed in a model store of the test's own, as stand-ins that read
    no file: vectors from shared words or Han characters, and a reranker scoring by length; each
    pack's directory planted, verifying unless `problems` names it. Yields the passages encoded,
    the queries reranked, the stops a catch-up meets, the problems by pack id, the encoder
    sessions to fail once, and the store."""
    import re
    import zlib

    import numpy as np

    from alphalattice.capabilities.knowledge import model_store
    from alphalattice.foundation.data_layer import encoders

    encoded, reranked, stops, broken = [], [], [], []
    problems: dict[str, str] = {}
    store = tmp_path / "models"

    class Encoder:
        def __init__(self, _pack: Path) -> None:
            if broken:  # its session fails to open once
                raise DataError(broken.pop(), code="data_layer.knowledge_model_unavailable")

        def embed_passages(self, texts):
            if stops:  # the Host stops while a catch-up encodes
                raise RuntimeError(stops.pop())
            encoded.extend(texts)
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
            reranked.append(query)
            return encoders.RerankScores(
                tuple(float(len(passage)) for passage in passages), timed_out=False
            )

    monkeypatch.setattr(encoders, "StaticEncoder", Encoder)
    monkeypatch.setattr(encoders, "Reranker", Reranker)
    monkeypatch.setattr(model_store, "default_store_root", lambda: store)
    monkeypatch.setattr(
        model_store, "verify_directory", lambda directory, pack: problems.get(pack.pack_id)
    )
    for pack in model_store.RETRIEVAL_STORE_PACKS:
        model_store.pack_directory(store, pack).mkdir(parents=True)
    try:
        yield encoded, reranked, stops, problems, broken, store
    finally:
        recall.close()


@pytest.mark.proves("data_layer.recall_finds_experiences_as_known")
def test_recall_finds_each_experience_as_known_with_its_trials(world, models):
    """Recall finds each experience as known at the cutoff with its trials, from full text
    alone until its model packs are installed, never encoding a cached vector again."""
    from alphalattice.capabilities.knowledge import model_store
    from alphalattice.foundation.data_layer.knowledge import KnowledgeStore

    root, log = world
    encoded, reranked, stops, problems, broken, store = models
    encoder_pack, reranker_pack = model_store.RETRIEVAL_STORE_PACKS
    english = experiences.note_text("Momentum pays", "12-1 momentum", "It paid after costs", [])
    _note(log, "trial", "t0", text=english)
    (first,) = experiences.render_pending(log, root / "blobs")
    later = wall_time_ns() // 1000 + 10**12  # after every note: the log stamps each on this clock
    ask = {"query": "momentum costs", "workspace": "w1", "cutoff_us": later}
    # The encoder absent and the reranker there but unreadable: refused, never full text.
    model_store.pack_directory(store, encoder_pack).rmdir()
    problems[reranker_pack.pack_id] = "sha256 differs for model.onnx"
    with pytest.raises(DataError, match="sha256 differs") as unreadable:
        recall.recall(log, root, **ask)
    assert unreadable.value.failure.code == "data_layer.knowledge_model_unreadable"
    del problems[reranker_pack.pack_id]
    found, missing = recall.recall(log, root, **ask)  # the encoder absent: full text, by name
    assert [one.hit.hit.source_id for one in found] == [first] and encoded == []
    assert found[0].hit.hit.channels == ("lexical",) and "not installed" in str(missing)
    # The fallback held, its reranker become unreadable: refused by name, as on a fresh Host.
    problems[reranker_pack.pack_id] = "sha256 differs for model.onnx"
    with pytest.raises(DataError, match="sha256 differs") as unreadable:
        recall.recall(log, root, **ask)
    assert unreadable.value.failure.code == "data_layer.knowledge_model_unreadable"
    del problems[reranker_pack.pack_id]
    assert recall.recall(log, root, **ask)[1] == missing  # readable again: full text, by name
    model_store.pack_directory(store, encoder_pack).mkdir(parents=True)
    broken.append("the encoder's session did not open")  # held only once whole: no KeyError
    with pytest.raises(DataError, match="did not open"):
        recall.recall(log, root, **ask)
    found, missing = recall.recall(log, root, **ask)  # installed: its chunk embedded, both halves
    assert missing is None and found[0].hit.hit.channels == ("lexical", "vector")
    assert found[0].likeness is not None and not found[0].across
    assert any("It paid after costs" in passage for passage in encoded)
    assert {one.hit.hit.source_id for one in found} == {first}
    assert {one.trials for one in found} == {("t0",)} and reranked == []
    assert all("It paid after costs" in one.hit.text for one in found)  # the verified slice
    chinese = experiences.note_text("动量有效", "动量策略", "市场风险上升时失效", [])
    _note(log, "trial", "t1", text=chinese)
    (second,) = experiences.render_pending(log, root / "blobs")
    stops.append("stopped after chunking, before the vectors")
    with pytest.raises(RuntimeError, match="before the vectors"):
        recall.recall(log, root, query="市场风险", workspace="w1", cutoff_us=later)
    found, _ = recall.recall(log, root, query="市场风险", workspace="w1", cutoff_us=later)
    assert (found[0].hit.hit.source_id, found[0].trials) == (second, ("t1",)) and reranked == []
    made = _one(
        log,
        "SELECT e.recorded_us FROM experience_version v JOIN event e ON e.seq = v.recorded_seq"
        " WHERE v.experience_id = ?",
        second,
    )[0]
    found, _ = recall.recall(log, root, query="市场风险", workspace="w1", cutoff_us=made - 1)
    assert second not in {one.hit.hit.source_id for one in found}
    # A version published before a stop, never chunked, is still caught up: t0's next note.
    _note(log, "trial", "t0", text=experiences.note_text("价值回归", "价值", "估值修复", []))
    (third,) = experiences.render_pending(log, root / "blobs")
    (version,) = _one(
        log, "SELECT max(version) FROM experience_version WHERE experience_id = ?", third
    )
    KnowledgeStore(log).publish_experience(
        workspace_id="w1", experience_id=third, version=version, blobs=root / "blobs"
    )
    found, _ = recall.recall(log, root, query="估值修复", workspace="w1", cutoff_us=later)
    assert (found[0].hit.hit.source_id, found[0].hit.hit.version) == (third, str(version))
    assert found[0].trials == ("t0",)
    held = len(encoded)
    recall.close()
    found, _ = recall.recall(log, root, query="动量", workspace="w1", cutoff_us=later)
    assert found and not any("## " in one for one in encoded[held:])  # every chunk is cached
    recall.close()
    problems[encoder_pack.pack_id] = "sha256 differs for model.onnx"
    with pytest.raises(DataError, match="sha256 differs") as unreadable:
        recall.recall(log, root, query="动量", workspace="w1", cutoff_us=later)
    assert unreadable.value.failure.code == "data_layer.knowledge_model_unreadable"


def _planted(log: HostLog, unit: str, verdict: str, lessons: list, known: int = T0) -> None:
    """A note on trial `unit` known at `known`, as the log keeps it: recorded past
    `record_note`'s write-time check, as a note citing a fact the log no longer holds would be."""
    text = experiences.note_text(
        "Momentum pays", "12-1 momentum", "It paid after costs. " * 40, lessons
    )
    usage = {"gen_ai.usage.input_tokens": 0, "gen_ai.usage.output_tokens": 0, "cost_usd": 0.0}
    attrs = {"verdict": verdict, "seconds": 0.0, **usage}
    log.record("review.completed", ("trial", unit), attrs, text=text, occurred_us=known, **AGENT)


def _cited(log: HostLog) -> str:
    """A success note on t0 whose one lesson cites the goal's setting, through the write-time
    check; returns that fact."""
    fact = _one(log, "SELECT event_id FROM event WHERE type = 'goal.set'")[0]
    lessons = [{"lesson": "Mind costs", "facts": [fact]}]
    _note(log, "trial", "t0", text=experiences.note_text("Momentum pays", "12-1", "Thin", lessons))
    return fact


def _unresolved(log: HostLog) -> str:
    _planted(log, "t0", "success", [{"lesson": "Mind costs", "facts": ["gone"]}])
    return "gone"


def _collected(log: HostLog) -> str:
    """A kept body of t0's, cited; the case collects it."""
    profile = {"type": "backtest", "type_version": 1, "meaning": "A kept result", "trial_id": "t0"}
    body = {"identity_kind": "content", "storage": "blob", "content_digest": digest(b"kept")}
    log.record("artifact.produced", ("artifact", "kept"), profile | body, **AGENT)
    lessons = [{"lesson": "Mind costs", "facts": ["kept"]}]
    _note(log, "trial", "t0", text=experiences.note_text("Momentum pays", "12-1", "Thin", lessons))
    return "kept"


def _status(*statuses: str, **confirmed: str):
    """Each status of w1 in turn, as its own change; a deletion names the plan it was confirmed by,
    or none, as an earlier release's by age alone."""

    def change(log: HostLog, _root: Path) -> None:
        for status in statuses:
            governance.record_workspace_status(log, "w1", status, **confirmed)

    return change


def _replaced(log: HostLog, root: Path) -> None:
    """A later note on t0, whose experience replaces the cited one on its layer."""
    _note(log, "trial", "t0")
    experiences.render_pending(log, root / "blobs")


STALE_CASES = {  # plant; the change after the experience is made; its mark now; at its first event
    "current": (_cited, None, None, None),
    "unresolved": (_unresolved, None, "fact_unresolved", None),
    "collected": (
        _collected,
        lambda log, _root: log.record("artifact.collected", ("artifact", "kept")),
        "fact_collected",
        "fact_collected",
    ),
    "deleted": (
        _cited,
        _status("deleted", "active", plan_hash="confirmed"),
        *("workspace_deleted", "workspace_deleted"),
    ),
    "deleted-unasked": (_cited, _status("missing", "deleted", "active"), None, "workspace_missing"),
    "missing": (_cited, _status("missing"), "workspace_missing", "workspace_missing"),
    "found-again": (_cited, _status("missing", "active"), None, "workspace_missing"),
    "replaced": (_cited, _replaced, "experience_replaced", None),
}


@pytest.mark.proves("data_layer.recall_marks_a_lesson_whose_facts_no_longer_stand")
@pytest.mark.parametrize("case", list(STALE_CASES), ids=list(STALE_CASES))
def test_recall_marks_a_lesson_whose_facts_no_longer_stand(world, models, case):
    """A recalled lesson whose cited fact no longer stands is marked as the log stood at the cutoff
    and comes last, and reads current before the change, after a recovery and when its facts
    stand."""
    root, log = world
    plant, change, mark, first = STALE_CASES[case]
    fact = plant(log)
    (made,) = experiences.render_pending(log, root / "blobs")
    before = _one(log, "SELECT max(recorded_us) FROM event")[0]
    if change is not None:
        change(log, root)
    ask = {"query": "momentum costs", "workspace": "w1", "superseded": None}

    def marks(cutoff: int, mark: str | None) -> None:
        found, _ = recall.recall(log, root, cutoff_us=cutoff, **ask)
        named = {"fact": made, "lesson": None} if mark == "experience_replaced" else {}
        expected = {"fact": fact, "mark": mark, "lesson": "Mind costs"} | named
        assert found[-1].hit.hit.source_id == made
        assert found[-1].stale == (() if mark is None else (expected,))
        recorded, count = experiences.recorded(log, workspace="w1", cutoff_us=cutoff)
        assert count == 1
        if mark == "experience_replaced":
            assert recorded[0]["experience_id"] != made
        else:
            assert recorded[0]["experience_id"] == made
            assert recorded[0]["stale"] == list(found[-1].stale)

    introduced = _one(log, "SELECT min(recorded_us) FROM event WHERE type = 'experience.recorded'")[
        0
    ]
    assert experiences.recorded(log, workspace="w1", cutoff_us=introduced - 1) == ([], 0)
    marks(before + 10**12, mark)
    marks(before, mark if change is None else None)
    if change is not None:
        marks(
            _one(log, "SELECT min(recorded_us) FROM event WHERE recorded_us > ?", before)[0], first
        )
