"""Where a source's library stands, how it is installed on a yes, and what OpenBB's answers become:
a declaration, the one map and no code that asks."""

from __future__ import annotations

import json
import sys
import threading
import venv
import zipfile
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest

from alphalattice.control.product_host.plugins.authoring import library_question
from alphalattice.control.task_control import library_environment, source_rows
from alphalattice.control.task_control.plugin_staging import StagingRefused
from alphalattice.control.task_control.source_run import Recorded
from alphalattice.kernel.execution.cancel import (
    ExecutionStopped,
    cancel_execution,
    execution_cancellation,
)
from alphalattice.protocols.plugin_contract import ActionSpec, EffectMode, ExecutionMode, Lease
from alphalattice.protocols.plugin_contract.data_source import (
    INPUT_SCHEMA,
    OUTPUT_SCHEMA,
    DataSource,
    Library,
)
from tests._support.process_end import has_ended, said_number

TEST_SOURCE = "src/alphalattice/control/task_control/library_environment.py"
KEY = "a-key-of-the-person"
NOW = datetime(2026, 8, 10, 12, tzinfo=UTC)
MADE_UP = """
import datetime, os, threading

class EmptyDataError(Exception):
    pass

class Row:
    def __init__(self, **held):
        self.held = held
    def model_dump(self):
        return self.held

DAYS = [datetime.date(2026, 8, 3), datetime.date(2026, 8, 4)]

class QueryExecutor:
    async def execute(self, provider_name, model_name, params, credentials):
        assert credentials["mine_token"].get_secret_value() == "a-key-of-the-person"
        name = params["symbol"]
        if name == "GONE":
            raise EmptyDataError(name)
        if provider_name == "endless":
            open("pid", "w").write(f"{os.getpid()}.")
            threading.Event().wait()
        if provider_name == "says_no":
            raise PermissionError(f"bad key {credentials['mine_token']}")
        if model_name == "HistoricalSplits":
            split = Row(date=datetime.date(2026, 8, 4), numerator=2.0, denominator=1.0)
            return [split, Row(date=datetime.date(2001, 1, 2), numerator=3.0, denominator=1.0)]
        if model_name == "HistoricalDividends":
            return [Row(ex_dividend_date=datetime.date(2026, 8, 4), amount=0.5)]
        assert params["start_date"] == "2026-08-03" and params["adjusted"] is False
        day = {"open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 10, "symbol": name}
        if provider_name == "one":
            return [Row(date=one, **day) for one in DAYS]
        # another vendor: the same model, its rows under a result and one field of its own
        rows = [Row(date=datetime.datetime(2026, 8, one, 0, 0), change=1, **day) for one in (3, 4)]
        return Row(result=rows, metadata={"told": "x"})
"""


def _source(provider: str = "one") -> DataSource:
    told = {
        "serves": "prices",
        "names": "as ours",
        "public_on": "close",
        "may_change": "versions",
        "reach": ["api.example.org"],
        "pace": 50,
        "terms": {"page": "https://example.org/terms", "may_keep": True},
        "key": {"name": "mine_token", "location": "library"},
        "market": {"calendar": "XNYS", "currency": "USD"},
        "prices_are": "raw",
        "volume_is": "shares",
        "actions": "apart",
        "library": {
            "packages": ["openbb-core==1.6.0"],
            "sends_by": "python",
            "openbb": {
                "provider": provider,
                "model": "EquityHistorical",
                "asks": {"adjusted": False},
            },
        },
    }
    return DataSource.model_validate_json(json.dumps(told))


@pytest.fixture(scope="module")
def data_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A data root whose one environment holds a made-up OpenBB."""
    root = tmp_path_factory.mktemp("data")
    library = _source().library
    assert library is not None
    place = root / library_environment.FOLDER / "made-up"
    venv.create(place / "env", with_pip=False)
    (found,) = [one for one in place.rglob("site-packages") if one.is_dir()]
    folder = found / "openbb_core" / "provider"
    folder.mkdir(parents=True)
    (folder / "query_executor.py").write_text(MADE_UP, encoding="utf-8")
    told = {"library": {"python": library.python, "packages": [*library.packages]}}
    (place / "library.json").write_text(json.dumps(told | {"installed_at": "2026-08-01"}), "utf-8")
    return root


@pytest.fixture(autouse=True)
def _set(data_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(data_root))
    monkeypatch.setenv("ALPHALATTICE_KEY_API_EXAMPLE_ORG", KEY)
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "0")


def _plugin(source: DataSource) -> Any:
    """The closure of a folder that holds the declaration and one line."""
    line = b"from alphalattice.protocols.plugin_contract.openbb import fetch\n"
    spec = ActionSpec(
        plugin_id="mine",
        capability_id="mine",
        code_role_hash="blake3:" + "a" * 64,
        effect_mode=EffectMode.READ_ONLY,
        execution_mode=ExecutionMode.SANDBOX_SUBPROCESS,
        lease=Lease(memory_bytes=1 << 30, threads=1, timeout_ms=source.limits.seconds * 1000),
        input_schema=INPUT_SCHEMA,
        output_schema=OUTPUT_SCHEMA,
    )
    return SimpleNamespace(spec=spec, entry="mine:fetch", sources={"mine.py": line}, source=source)


def _bring(folder: Path, source: DataSource, **more: Any) -> source_rows.Brought:
    folder.mkdir(exist_ok=True)
    plugin = _plugin(source)
    asked = {"names": ["KO", "GONE"], "first_day": "2026-08-03", "last_day": "2026-08-04"}
    invocation = source_rows.asking(plugin, asked)
    return source_rows.bring(folder, plugin, invocation, now=lambda: NOW, **more)


@pytest.mark.proves("task_control.one_map_reads_every_vendor_of_a_library")
def test_one_day_from_two_vendors_is_one_form_and_a_recording_gives_it_again(
    tmp_path: Path,
) -> None:
    """Two vendors' answers to the same standard model, one under a `result` and one with a field
    of its own, are the same rows, the field beside them; the recording holds no key and gives
    them with no library."""
    kept: list[dict[str, Any]] = []
    one, two = _source("one"), _source("two")
    first = _bring(tmp_path / "one", one, allowed=lambda: True, record=kept)
    second = _bring(tmp_path / "two", two, allowed=lambda: True)
    form = first.table.column_names[: first.table.column_names.index("beside")]
    assert first.table.select(form).equals(second.table.select(form))
    assert second.table.column("beside").to_pylist() == ['{"change": 1}'] * 2
    assert first.absent == ("GONE",)
    assert first.table.num_rows == 2
    assert first.table.column("split").to_pylist() == [None, 2.0]
    assert first.table.column("dividend").to_pylist() == [None, 0.5]
    assert first.table.column("volume").to_pylist() == [10.0, 10.0]
    assert KEY not in json.dumps(kept) and len(kept) == 3
    again = _bring(tmp_path / "again", one, answers=lambda _key: Recorded("mine", one, kept))
    assert again.table.equals(first.table)


@pytest.mark.proves("task_control.a_cancelled_run_ends_its_library")
def test_a_cancel_ends_a_whole_run_whose_library_never_answers(tmp_path: Path) -> None:
    """The library's process ends with it, and nothing of the run stays."""
    execution, asked = uuid4(), list[int]()

    def cancel() -> None:
        asked.append(said_number(tmp_path))
        cancel_execution(execution)

    canceller = threading.Thread(target=cancel)
    canceller.start()
    with execution_cancellation(execution), pytest.raises(ExecutionStopped):
        _bring(tmp_path, _source("endless"), allowed=lambda: True)
    canceller.join()
    assert has_ended(asked[0])
    assert not [*(tmp_path / "staging" / "plugin-runs").iterdir()]


@pytest.mark.proves("task_control.one_map_reads_every_vendor_of_a_library")
def test_a_vendors_no_and_an_environment_that_is_not_there_are_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A vendor that refuses the key says so without it, and nothing is installed unasked."""
    with pytest.raises(StagingRefused, match="PermissionError: bad key KEY") as refused:
        _bring(tmp_path / "no", _source("says_no"), allowed=lambda: True)
    assert refused.value.code == "task_control.source_library_failed"
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(tmp_path / "another"))
    with pytest.raises(StagingRefused, match=r"openbb-core==1\.6\.0 for Python 3\.13") as absent:
        _bring(tmp_path / "absent", _source(), allowed=lambda: True)
    assert absent.value.code == "task_control.source_library_absent"
    assert not (tmp_path / "another").exists()


def _wheel(folder: Path, name: str, needs: str = "") -> None:
    """A package as an index serves it, made here."""
    info = f"{name}-1.0.dist-info"
    told = {
        f"{name}.py": f"def told(): return {name!r}\n",
        f"{info}/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n{needs}",
        f"{info}/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{info}/RECORD": "",
    }
    with zipfile.ZipFile(folder / f"{name}-1.0-py3-none-any.whl", "w") as sink:
        for path, text in told.items():
            sink.writestr(path, text)


@pytest.mark.proves("task_control.a_librarys_environment_is_the_persons_to_allow")
def test_what_is_installed_is_the_plan_the_person_said_yes_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A plan names every package with its size and installs nothing; another plan's yes installs
    nothing; the yes to it installs exactly it, once, and stays beside it with the words."""
    index = tmp_path / "index"
    index.mkdir()
    _wheel(index, "reads_prices", "Requires-Dist: reads_web==1.0\n")
    _wheel(index, "reads_web")
    for name, value in {"FIND_LINKS": str(index), "NO_INDEX": "1", "OFFLINE": "1"}.items():
        monkeypatch.setenv(f"UV_{name}", value)
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(tmp_path / "data"))
    series = f"{sys.version_info.major}.{sys.version_info.minor}"
    library = Library(packages=("reads-prices==1.0",), python=series, sends_by="python")
    make = partial(library_environment.make, library, said="yes, go on", asked="May I?")

    plan = library_environment.plan(library)
    named = {one["name"].replace("-", "_") for one in plan.packages()}
    assert named == {"reads_prices", "reads_web"}
    assert not plan.installed and not plan.python.exists()
    assert library_environment.plan(library) == plan
    with pytest.raises(StagingRefused, match="source_library_replanned"):
        make(uuid4())
    with pytest.raises(StagingRefused, match="source_library_absent"):
        library_environment.python_of(library)

    made = make(UUID(plan.folder.name))
    assert made.installed and library_environment.python_of(library) == made.python
    installed = {one.name for one in made.python.parents[1].rglob("reads_*.py")}
    assert installed == {"reads_prices.py", "reads_web.py"}
    (kept,) = library_environment.environments()
    assert kept.told["yes"]["said"] == "yes, go on" and kept.told["yes"]["asked"] == "May I?"
    assert make(UUID(plan.folder.name)) == made


@pytest.mark.proves("task_control.a_librarys_environment_is_the_persons_to_allow")
def test_a_package_nobody_has_leaves_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """uv's own words say which one, and no plan is kept."""
    for name, value in {"FIND_LINKS": str(tmp_path), "NO_INDEX": "1", "OFFLINE": "1"}.items():
        monkeypatch.setenv(f"UV_{name}", value)
    monkeypatch.setenv("ALPHALATTICE_DATA_ROOT", str(tmp_path / "data"))
    library = Library(packages=("nobody-has-it==1.0",), sends_by="python")
    with pytest.raises(StagingRefused, match=r"source_library_unmade: uv pip: .*nobody-has-it"):
        library_environment.plan(library)
    assert not [*library_environment.environments()]
    assert not [*(tmp_path / "data" / library_environment.FOLDER).iterdir()]


@pytest.mark.proves("task_control.a_librarys_environment_is_the_persons_to_allow")
@pytest.mark.parametrize("sends_by", ["python", "native"])
def test_the_question_says_what_how_much_and_where_it_may_go(sends_by: str) -> None:
    """In both languages: the packages, the megabytes, the hosts, and that native code is not held
    to them; a size the index does not say is not made up."""
    said = _source().model_dump(mode="json")
    said["library"]["sends_by"] = sends_by
    source = DataSource.model_validate_json(json.dumps(said))
    sized = [{"name": "a", "bytes": 41_000_000}, {"name": "b", "bytes": 1_200_000}]
    for language, native in (("en", "native code"), ("zh-CN", "本机代码")):
        words = library_question("mine", source, sized)[language]
        for told in ("mine", "openbb-core 1.6.0", " 2 ", "43 MB", "3.13", "api.example.org"):
            assert told in words
        assert (native in words) == (sends_by == "native") and "{" not in words
        single = library_question("mine", source, sized[:1])[language]
        expected = "1 package," if language == "en" else "1 个软件包"
        assert expected in single
        unknown = library_question("mine", source, [*sized, {"name": "c", "bytes": None}])[language]
        assert "MB" not in unknown and "{" not in unknown
