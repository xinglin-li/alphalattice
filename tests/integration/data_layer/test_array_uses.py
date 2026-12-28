"""An array whose body the store let go, told apart from one that is missing or changed by all who
meet it: the readers of every store, a later write, a copy and the disk's own account."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from typing import NamedTuple

import numpy as np
import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.control.workspace_runtime.verified_facts import full_content_proof
from alphalattice.foundation.data_layer import (
    array_uses,
    arrays,
    history,
    history_arrays,
)
from alphalattice.foundation.data_layer.history_alpha_arrays import keep_packed_alpha_part
from alphalattice.interface.local_application.cli_contract import refusal_words
from alphalattice.interface.local_application.failure_codes import owner_failure_code
from alphalattice.investment.alpha_research.experiments.development_artifacts import (
    AlphaDevelopmentArtifactStore,
)
from alphalattice.investment.alpha_research.inputs.frozen_price_volume import (
    FrozenPriceVolumeInputs,
)
from alphalattice.investment.alpha_research.publication.artifacts import (
    AlphaCurrentArtifactStore,
)
from alphalattice.investment.alpha_research.scores import model_renewal
from alphalattice.investment.portfolio_strategy_lab.publication.artifacts import (
    PortfolioResearchArtifactStore,
)
from tests._support.history_fixtures import open_store_fixture
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/foundation/data_layer/array_uses.py"

LANE = np.array([1.0, -0.0, 3.0])
BODY = b"a body kept as its bytes"
PART = fixture_digest("a part of the alpha store")


class Reader(NamedTuple):
    """One owner's way to an array: what it was kept for, its digest, and its read."""

    use: str
    digest: str
    read: Callable[[], object]


def _door(_folder: Path, _held: str) -> Reader:
    digest = history.keep_array({"value": LANE}, use="score")
    return Reader("score", digest, lambda: history.read_array(digest)["value"].tolist())


def _kept_file(_folder: Path, held: str) -> Reader:
    digest = history.keep_workspace_file(held, "folder/a-file", BODY)
    return Reader("document", digest, lambda: history.read_kept_file(held, "folder/a-file"))


def _alpha_part(_folder: Path, _held: str) -> Reader:
    layout = "development/score-aggregation/surfaces"
    digest = history.keep_alpha_part(PART, layout, lambda: BODY)
    return Reader("score", digest, lambda: bytes(history.read_alpha_part(PART, layout)))


def _alpha_score(folder: Path, _held: str) -> Reader:
    layout = "development/campaign/prediction-surfaces"
    digest = history.keep_alpha_part(PART, layout, lambda: BODY)
    store = AlphaDevelopmentArtifactStore(folder)
    return Reader("score", digest, lambda: bytes(store._score_body(PART, layout, "a score")))


def _alpha_lane(folder: Path, _held: str) -> Reader:
    store = AlphaDevelopmentArtifactStore(folder)
    category = "development/simple-signed-score-value-payloads"
    lane = store._publish_lane(category=category, columns={"score": LANE})
    digest = history.alpha_part_body_digest(lane, category + "/parquet")
    assert digest is not None
    return Reader(
        "score", digest, lambda: bytes(store._load_lane(category=category, content_hash=lane))
    )


def _training_set(folder: Path, _held: str) -> Reader:
    store = AlphaDevelopmentArtifactStore(folder)
    digest = model_renewal._array_file(store, "training-set", features=LANE, targets=LANE)
    return Reader(
        "training-set", digest, lambda: model_renewal._arrays(store, digest)["targets"].tolist()
    )


def _only(held: str, use: str) -> str:
    """The digest of a body the workspace holds for `use`: what its store's document cites."""
    log = history.holding()
    assert log is not None
    return min(d for d, kept in array_uses.held_uses(log.read, held).items() if kept == use)


def _observation_window(folder: Path, held: str) -> Reader:
    store, slot = AlphaCurrentArtifactStore(folder), fixture_digest("slot")
    store.publish_workspace_observation_history(
        scope_hash=slot,
        selection_hash=fixture_digest("selection"),
        dependency_prefix_hash=fixture_digest("dependency"),
        formation_sessions=(date(2026, 1, 2), date(2026, 1, 5)),
        ordered_listing_ids=("QA-A", "QA-B"),
        stable_session_count=1,
        columns={"open": np.arange(4.0).reshape(2, 2)},
        capacity=lambda _size: None,
    )

    def read() -> object:
        loaded = store.load_workspace_observation_history(slot)
        return loaded and loaded[1]["open"].tolist()

    return Reader("observation-window", _only(held, "observation-window"), read)


def _prices() -> FrozenPriceVolumeInputs:
    values = np.arange(4.0).reshape(2, 2) + 1.0
    return FrozenPriceVolumeInputs(
        formation_sessions=(date(2026, 1, 2), date(2026, 1, 5)),
        ordered_listing_ids=("QA-A", "QA-B"),
        sector_by_listing_id={"QA-A": "Technology", "QA-B": "Technology"},
        open=values,
        high=values + 0.5,
        low=values - 0.5,
        close=values,
        volume=values * 1000.0,
        market_context_values=np.ones((2, 3)),
        sector_trend_values=np.ones((2, 1)),
        source_binding_hash=fixture_digest("frozen-observation-source"),
        formula_values={"momentum": values / 100.0},
    )


def _frozen_observation(folder: Path, held: str) -> Reader:
    store = AlphaCurrentArtifactStore(folder)
    snapshot = store.publish_frozen_observations(_prices(), disposition="SYNTHETIC_INPUT_QA")
    return Reader(
        "frozen-observation",
        _only(held, "frozen-observation"),
        lambda: store.load_frozen_observations(snapshot.snapshot_hash).source_binding_hash,
    )


def _portfolio_lane(folder: Path, _held: str) -> Reader:
    store = PortfolioResearchArtifactStore(folder)
    digest = store.publish_array(category="lanes", values=LANE)
    history.flush()
    return Reader(
        "portfolio-study",
        digest,
        lambda: bytes(store.load_packed_bytes(category="lanes", content_hash=digest)),
    )


READERS = {
    "the door": _door,
    "a kept file": _kept_file,
    "an alpha part": _alpha_part,
    "an alpha score": _alpha_score,
    "an alpha lane": _alpha_lane,
    "a training set": _training_set,
    "an observation window": _observation_window,
    "a frozen observation": _frozen_observation,
    "a portfolio lane": _portfolio_lane,
}


@pytest.fixture
def held(tmp_path: Path) -> Iterator[str]:
    """The open Host's workspace, which holds what is kept."""
    folder = tmp_path / "workspace"
    folder.mkdir()
    history.open_history("held", "held", folder)
    yield "held"
    history.close_history()


def _body(digest: str) -> Path:
    known = history.array_profile(digest)
    assert known is not None
    return Path(history.data_root()) / "blobs" / str(known["artifact_id"])


def _let_go(digest: str) -> None:
    """What the collector does to a body nothing needs: its event, then its file."""
    body = _body(digest)
    log = history.holding()
    assert log is not None
    log.record("artifact.collected", ("artifact", body.name), {})
    log.flush()
    body.unlink()


@pytest.mark.proves("data_layer.a_body_let_go_says_so_to_every_reader")
@pytest.mark.parametrize("name", list(READERS), ids=list(READERS))
def test_every_reader_tells_a_body_let_go_from_one_missing_or_changed(
    tmp_path: Path, held: str, name: str
) -> None:
    """Present it reads; let go it says so by one code that names the use; missing and changed
    keep the codes of their owner, and neither is taken for the other."""
    reader = READERS[name](tmp_path / "workspace", held)
    with full_content_proof():  # what a reader kept from an earlier read answers nothing here
        whole = reader.read()
        body = _body(reader.digest)
        kept = body.read_bytes()

        def said() -> str:
            with pytest.raises((DataError, ValueError, OSError)) as refused:
                reader.read()
            return owner_failure_code(refused.value) or f"{refused.type.__name__}"

        with full_content_proof():
            body.unlink()
            missing = said()
            body.write_bytes(kept[:-9] + bytes(9))
            changed = said()
            body.write_bytes(kept)
            _let_go(reader.digest)
            gone = said()
    assert whole
    assert gone == f"data_layer.array_collected:{reader.use}"
    assert len({missing, changed, gone}) == 3
    words = refusal_words(gone)["detail"]
    assert reader.use in words
    assert "neither missing nor changed" in words


@pytest.mark.proves("data_layer.a_body_let_go_is_kept_again")
def test_a_part_staged_when_the_collector_looks_is_held(
    held: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A part let go and made again, whose bytes are still staged when the collector looks a month
    on, is found held and put in its place."""
    layout = "development/score-aggregation/surfaces"
    _let_go(history.keep_alpha_part(PART, layout, lambda: BODY))
    log = history.holding()
    assert log is not None
    with closing(open_store_fixture(Path(history.data_root()), log)) as port:
        later = log.clock() + timedelta(days=40) // timedelta(microseconds=1)
        digest = history.keep_alpha_part(PART, layout, lambda: BODY, durable=False)
        assert not _body(digest).exists()
        assert history.array_held_by(digest, held)
        monkeypatch.setattr(log, "clock", lambda: later)
        assert port.collect_unheld() == []
        history.flush()
    assert bytes(history.read_alpha_part(PART, layout)) == BODY


A_THEN_B = [("make", "A"), ("go", "A"), ("make", "B")]
BESIDE = [*A_THEN_B, ("back", "A")]
GONE = [*BESIDE, ("go", "B"), ("go", "A")]
RELATIONS: dict[str, tuple[list[tuple[str, str]], str | None]] = {
    "the first stands": ([("make", "A")], "A"),
    "the first gone and made again": ([("make", "A"), ("go", "A"), ("make", "A")], "A"),
    "the first gone and the second made": (A_THEN_B, "B"),
    "the first back beside the second": (BESIDE, "B"),
    "the second gone then": ([*BESIDE, ("go", "B")], "A"),
    "both gone": (GONE, None),
    "both back in the other order": ([*GONE, ("back", "B"), ("back", "A")], "B"),
}


@pytest.mark.proves("data_layer.a_part_kept_as_two_bodies_is_one_part")
@pytest.mark.parametrize("case", list(RELATIONS), ids=list(RELATIONS))
def test_a_part_kept_as_two_bodies_reads_the_newest_that_stands(
    tmp_path: Path, held: str, case: str
) -> None:
    """Relations are never taken back, so the bodies of one part may come and go in any order. The
    newest that stands is read, by the reader and by the writer that keeps the part again; no
    third relation is written, and a child that staged either body is not refused."""
    layout = "development/score-aggregation/surfaces"
    bodies = {"A": BODY, "B": b"the same part in other bytes"}
    steps, newest = RELATIONS[case]
    for step, name in steps:
        if step == "make":
            history.keep_alpha_part(PART, layout, lambda name=name: bodies[name])
        elif step == "go":
            _let_go(arrays.packed_digest(bodies[name]))
        else:  # another owner keeps the very bytes again
            history.keep_array(packed=bodies[name], use="score")

    if newest is None:
        with pytest.raises(DataError) as refused:
            history.kept_alpha_part(PART, layout)
        assert array_uses.is_let_go(refused.value)
    else:
        kept = history.kept_alpha_part(PART, layout)
        assert kept is not None
        assert (kept[0], bytes(kept[1])) == (arrays.packed_digest(bodies[newest]), bodies[newest])
    again = history.keep_alpha_part(PART, layout, lambda: BODY)
    assert again == arrays.packed_digest(bodies[newest or "A"])
    staged = tmp_path / "alpha-part-0"
    staged.write_bytes(BODY)
    history.keep_collected_alpha_parts({(PART, layout): (arrays.packed_digest(BODY), staged)})
    log = history.holding()
    assert log is not None
    asked = "SELECT count(*) FROM artifact WHERE content_digest = ? AND storage = 'none'"
    ((relations,),) = log.read(asked, (PART,))
    assert relations == len({name for step, name in steps if step == "make"})


READER = """
import sys
from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import arrays, history
look = arrays.profile
def looked(read, digest):
    found = look(read, digest)
    arrays.profile = look
    print(found["body_state"], flush=True)
    sys.stdin.readline()
    return found
arrays.profile = looked
try:
    print(history.read_array(sys.argv[1], packed=True))
except DataError as error:
    print(error.failure.code, flush=True)
"""
"""Another process's read of an array, stopped between its look at the log and at the file."""


@pytest.mark.proves("data_layer.a_body_let_go_says_so_to_every_reader")
def test_another_process_that_reads_while_the_host_collects_is_told_so(held: str) -> None:
    """The process reads the Host's log over its own connection and finds the body present; the
    Host then collects it, and the process, going on to the file, says that it was let go."""
    digest = history.keep_array(packed=BODY, use="score")
    env = os.environ | {"PYTHONPATH": str(Path(arrays.__file__).parents[3])}
    with spawn.InteractiveSession(timeout=120, stop_scope="tree") as session:
        child = session.start(
            [sys.executable, "-c", READER, digest],
            env=env | {"ALPHALATTICE_DATA_ROOT": str(history.data_root())},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # no window on Windows
        )
        assert child.stdout is not None
        assert child.stdout.readline() == "present\n"
        _let_go(digest)
        session.send("collected\n")
        assert child.stdout.readline() == "data_layer.array_collected:score\n"
        assert child.wait(timeout=120) == 0
        session.check()


@pytest.mark.proves("data_layer.an_earlier_array_is_named_once_by_what_cites_it")
def test_arrays_of_an_earlier_version_are_named_once_by_what_cites_them(
    tmp_path: Path, held: str
) -> None:
    """The log tells a part by its layout and a file by its name; a document tells the rest; one
    that nothing tells is unknown. The account by use then adds up to the bodies on the disk."""
    log, root = history.holding(), Path(history.data_root())
    assert log is not None
    owner = (log, root, held)
    named = "current/frozen-feature-arrays"
    window = history.keep_alpha_part(PART, named, lambda: b"window", upgrade_owner=owner)
    lifecycle = {
        name: history.keep_alpha_part(
            fixture_digest(name),
            "current/lifecycle-arrays",
            lambda name=name: name.encode(),
            upgrade_owner=owner,
        )
        for name in ("rows", "returns", "scores", "nobody's")
    }
    earlier = arrays._keep(root, log, arrays.describe({"v": LANE}), held, True, use=None)
    history.keep_array({"value": LANE + 1}, use="score")

    asked = set(history.unnamed_arrays())
    assert asked == {*lifecycle.values(), earlier}
    assert history.name_earlier_arrays({}) == 0  # no record could be read: none is guessed
    assert set(history.unnamed_arrays()) == asked
    cited = {
        lifecycle["rows"]: "training-set",
        lifecycle["returns"]: "label",
        lifecycle["scores"]: "score",
        lifecycle["nobody's"]: "unknown",
        earlier: "portfolio-study",
    }
    assert history.name_earlier_arrays(cited) == 5
    assert history.unnamed_arrays() == []
    assert history.name_earlier_arrays({}) == 0

    said = {name: array_uses.use_of(log.read, _body(d).name) for name, d in lifecycle.items()}
    assert said == {
        "rows": "training-set",
        "returns": "label",
        "scores": "score",
        "nobody's": "unknown",
    }
    assert array_uses.use_of(log.read, _body(window).name) == "feature-input"
    assert array_uses.use_of(log.read, _body(earlier).name) == "portfolio-study"
    copy = tmp_path / "copy"  # one an earlier version made says no use, and its lanes are read
    history.carry_arrays(tmp_path / "workspace", copy)
    (copy / arrays.CARRIED / arrays.CARRIED_USES).unlink()
    _let_go(lifecycle["rows"])
    account = {row["use"]: row for row in history.arrays_by_use()}
    assert (account["training-set"]["bodies"], account["training-set"]["let_go"]) == (0, 1)
    assert account["score"]["bodies"] == 2
    on_disk = sum(path.stat().st_size for path in (root / "blobs").iterdir())
    assert sum(row["bytes"] for row in account.values()) == on_disk

    history.close_history()
    with history.own_root(tmp_path / "copy-root"):
        history.open_history("copy", "copy", copy)
        assert history.read_array(earlier)["v"].tolist() == LANE.tolist()
        assert [row["use"] for row in history.arrays_by_use()] == ["feature-input", "unknown"]
        assert earlier in history.unnamed_arrays()
        history.close_history()


def _one_collection_told_to_each(gone: set[str], workspaces: list[str]) -> None:
    """The root let each body go once, however many workspaces it is told to."""
    log = history.holding()
    assert log is not None
    for workspace in workspaces:
        told = {body.digest for body in array_uses.bodies_let_go(log.read, workspace)}
        assert told == gone
    for digest in gone:
        ((collections,),) = log.read(
            "SELECT count(*) FROM event e JOIN artifact a ON a.artifact_id = e.subject_id"
            " WHERE e.type = 'artifact.collected' AND a.content_digest = ? AND a.storage = 'blob'",
            (digest,),
        )
        assert collections == 1


@pytest.mark.proves("data_layer.a_copy_names_the_bodies_let_go")
@pytest.mark.parametrize("first", ["a fresh root", "the root that let them go"], ids=str)
def test_a_copy_carries_the_name_of_a_body_let_go(tmp_path: Path, held: str, first: str) -> None:
    """A copy, and its own next copy, says of a body that went or whose work ended what its source
    did, and a restored workspace takes back at its start none it let go."""
    layout, arrays_of = "development/score-aggregation/surfaces", "current/lifecycle-arrays"
    stands = history.keep_array({"value": LANE}, use="label")
    gone = history.keep_array({"value": LANE + 1}, use="score")
    part = history.keep_alpha_part(PART, layout, lambda: BODY)
    file = history.keep_workspace_file(held, "folder/a-file", b"a file")
    for digest in (gone, part, file):
        _let_go(digest)
    folders = [tmp_path / name for name in ("workspace", "copy", "copy of the copy")]
    fit = keep_packed_alpha_part(arrays_of, b"the rows of a fit", use="training-set")
    ended = str(history.alpha_part_body_digest(fit, arrays_of))
    history.carry_arrays(folders[0], restored := tmp_path / "restored")
    assert history_arrays.release_arrays("training-set", [ended], "its fit is sealed") == 1
    assert bytes(history.read_alpha_part(fit, arrays_of)) == b"the rows of a fit"
    if first == "the root that let them go":
        _let_go(ended)
    history.carry_arrays(folders[0], folders[1])
    known = Path(history.data_root())
    history.close_history()
    roots = [known if first == "the root that let them go" else tmp_path / "one", tmp_path / "two"]
    for folder, root in zip(folders[1:], roots, strict=True):
        with history.own_root(root):
            for _ in range(2):  # the index stays in the copy and is read at every start
                history.open_history(folder.name, folder.name, folder)
                assert history.read_array(stands)["value"].tolist() == LANE.tolist()
                account = {row["use"]: row for row in history.arrays_by_use()}
                assert {use: (row["bodies"], row["let_go"]) for use, row in account.items()} == {
                    "label": (1, 0),
                    "score": (0, 2),
                    "document": (0, 1),
                    "training-set": (0, 1),
                }
                for read in (
                    lambda: history.read_array(gone),
                    lambda: history.read_alpha_part(PART, layout),
                    lambda: history.read_alpha_part(fit, arrays_of),
                    lambda name=folder.name: history.read_kept_file(name, "folder/a-file"),
                ):
                    with pytest.raises(DataError) as refused:
                        read()
                    assert array_uses.is_let_go(refused.value)
                named = {body.digest for body in history.let_go_arrays(folder)}
                assert named == {gone, part, file, ended}
                _one_collection_told_to_each(
                    named, [folder.name, *([held] if root == known else [])]
                )
                history.close_history()
            history.open_history("beside", "beside", shutil.copytree(folder, root / "beside"))
            _one_collection_told_to_each(named, [folder.name, "beside"])
            history.close_history()
            history.open_history(folder.name, folder.name, folder)
            history.carry_arrays(folder, folders[2])
            history.close_history()
    with history.own_root(tmp_path / "three"):
        for holds in (True, False, False):
            history.open_history("restored", "restored", restored)
            assert history.array_held_by(ended, "restored") is holds
            history_arrays.release_arrays("training-set", [ended], "its fit is sealed")
            history.close_history()
