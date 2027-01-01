"""A source of data from its template to the rows it keeps, in its real guarded child."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path
from typing import Any
from uuid import uuid4, uuid7

import httpx
import pytest

from alphalattice.control.product_host.composition.entry import plugin
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    create_research_workspace_manifest,
)
from alphalattice.control.product_host.plugins.authoring import (
    new_plugin,
    record_plugin,
    verify_plugin,
)
from alphalattice.control.product_host.plugins.registry import (
    PluginRefused,
    PluginRegistry,
    VerifiedPlugin,
    workspace_plugin,
)
from alphalattice.control.task_control import (
    plugin_child,
    source_authoring,
    source_child,
    source_rows,
)
from alphalattice.control.task_control.plugin_child import GuardedPlugin, GuardedRun
from alphalattice.control.task_control.plugin_staging import StagingRefused
from alphalattice.control.task_control.source_run import NEXT, Live
from alphalattice.control.workspace_runtime.network_access import set_network_access
from alphalattice.foundation.data_layer import history
from alphalattice.interface.local_application import cli
from alphalattice.kernel.config import Change, override
from alphalattice.kernel.door import DECISIONS_DATABASE, Decisions
from alphalattice.kernel.execution import (
    ExecutionStopped,
    cancel_execution,
    execution_cancellation,
)
from alphalattice.protocols.plugin_contract import ExecutionContext
from alphalattice.protocols.plugin_contract.data_source import DATABASE_FETCH

TEST_SOURCE = "src/alphalattice/control/task_control/source_authoring.py"
GUIDE = Path(__file__).resolve().parents[3] / "docs/public-source/plugins.md"
KEY = "the-persons-own-key"
KEYED = Change("test-source-key", {"ALPHALATTICE_KEY_API_EXAMPLE_ORG": KEY})
NOW = datetime(2024, 1, 5, 18, tzinfo=UTC)  # the New York session of that day is still open
BY_NAME = """
import socket
from concurrent.futures import ThreadPoolExecutor
def fetch(ask, get):
    rows = []
    if "TOGETHER" in ask.names:
        pad, at = "x" * 6000, "https://api.example.org/TOGETHER"
        with ThreadPoolExecutor(3) as pool:
            return list(pool.map(lambda n: get(at, n=n, pad=pad), range(3)))[0]
    for name in ask.names:
        if name == "SOCKET":
            try:
                socket.create_connection(("127.0.0.1", 9), timeout=1)
            except Exception:
                pass
        if name == "RAISES":
            raise ValueError("no such field")
        if name == "LONG":
            get("https://api.example.org/LONG", pad="x" * 9000)
        host = "elsewhere.example.com" if name == "ELSEWHERE" else "api.example.org"
        body = get(f"https://{host}/{name}", first=ask.first_day, last=ask.last_day)
        print(body)
        rows += body
    return rows
"""


@pytest.fixture(autouse=True)
def _made_up_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every answer here is this file's own; the suite's offline switch would refuse to ask."""
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "0")


class _InProcess(GuardedPlugin):
    """A source's own code run in this process, for what the Host alone decides."""

    def guarded(
        self, context: ExecutionContext, started: Callable[[], None] | None = None
    ) -> GuardedRun:
        """Answer each `get` directly; a held run is stopped once it says it started."""
        assert self.source is not None
        if started is not None:
            started()
            raise ExecutionStopped("cancelled")
        module, _, function = self.entry.partition(":")
        code: dict[str, Any] = {}
        exec(self.sources[f"{module}.py"], code)
        given = self.invocation.model_dump(mode="json")["params"]
        declared = self.source.source.model_dump(mode="json")
        try:
            staged = source_child.run(
                code[function], given, declared, context.staging_dir, self.source.answer
            )
        except StagingRefused:
            raise
        except source_child.RowsInvalid as error:
            code = "task_control.source_rows_invalid"
            raise StagingRefused(code, f"{error}; {plugin_child.NEXT[code]}") from error
        except Exception as error:
            what = f"{type(error).__name__}: {error}"
            raise StagingRefused("task_control.plugin_failed", f"{what}; repair it") from error
        finally:
            self.source.clear()
        receipt = self.invocation.staged_receipt(context.invocation_id, wall_ms=1, peak_bytes=1)
        return GuardedRun(receipt, None, True, staged)


def _workspace(root: Path, *, network: bool = True) -> Path:
    create_research_workspace_manifest(root, ResearchWorkspaceManifest.research_only("test"))
    if network:
        set_network_access(root, enabled=True, now=datetime.now(UTC))
    return root


def _prices(folder: Path, **more: Any) -> VerifiedPlugin:
    """A priced source whose one function does what each name says, written and verified."""
    declared = {
        "serves": "prices",
        "names": "as given",
        "public_on": "close",
        "may_change": "never",
        "reach": ["api.example.org"],
        "pace": 50,
        "terms": {"page": "https://example.org/terms", "may_keep": False},  # theirs all the same
        "key": {"name": "key", "location": "query"},
        "limits": {"requests": 3, "bytes": 1 << 20, "seconds": 60},
        "market": {"calendar": "XNYS", "currency": "USD"},
        "prices_are": "raw",
        "volume_is": "shares",
        "actions": "with",
    }
    home = folder / "plugins" / "by-name"
    home.mkdir(parents=True, exist_ok=True)
    manifest = {"kind": "data", "entry": "by_name:fetch", "files": ["by_name.py"]}
    (home / "plugin.json").write_text(json.dumps(manifest | {"source": declared | more}), "utf-8")
    (home / "by_name.py").write_text(BY_NAME, encoding="utf-8")
    return workspace_plugin(folder, "by-name")


def _row(name: str, day: str, close: float, split: float | None = None) -> dict[str, Any]:
    prices = dict.fromkeys(("open", "high", "low"), close)
    return {"name": name, "day": day, **prices, "close": close, "volume": 1e6} | {
        "split": split,
        "dividend": None,
    }


def _serve(request: httpx.Request) -> httpx.Response:
    name = request.url.path.strip("/")
    if name == "AWAY":
        return httpx.Response(302, headers={"location": "https://api.example.org/A"})
    if name == "TOGETHER":
        assert len(request.url.params["pad"]) == 6000
    if name == "BIG":
        return httpx.Response(200, json="x" * (2 << 20))
    day = "2023-12-01" if name == "EARLY" else "2024-01-05"
    held = [_row(name, "2024-01-04", 100.0), _row(name, day, 50.5, 2.0)]
    return httpx.Response(200, json=held)


def _answers(verified: VerifiedPlugin, serve: Callable[..., httpx.Response]) -> Any:
    assert verified.source is not None
    given = httpx.MockTransport(serve)
    return lambda key: Live("by-name", verified.source, key, lambda: True, transport=given)


@pytest.mark.proves("task_control.a_source_of_data_runs_under_its_hosts_hold")
@pytest.mark.parametrize(
    ("names", "code", "said"),
    [
        (["A"], None, ""),
        (["TOGETHER"], None, ""),  # three at once, each line near its bound
        (["SOCKET"], "task_control.plugin_network_refused", "ask through `get`"),
        (["ELSEWHERE"], "task_control.source_host_refused", "elsewhere.example.com/ELSEWHERE"),
        (["AWAY"], "task_control.source_redirected", "302 to https://api.example.org/A"),
        (["A", "B", "C", "D"], "task_control.source_limit_reached", "more than 3 times"),
        (["BIG"], "task_control.source_limit_reached", "more than 1048576 bytes"),
        (["EARLY"], "task_control.source_row_not_asked", "EARLY on 2023-12-01"),
        (["RAISES"], "task_control.plugin_failed", "no such field"),
        (["LONG"], "task_control.plugin_failed", "under 8192 characters"),
    ],
    ids=lambda value: "-".join(value) if isinstance(value, list) else "",
)
def test_a_source_runs_in_its_child_and_each_wrong_reach_ends_it_by_name(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    names: list[str],
    code: str | None,
    said: str,
) -> None:
    """Its rows come back checked, with the open session told as unfinished; a socket, another
    host, a redirect, one request or one answer too many and a day not asked for each end it, and
    nothing of a refused run is left. The key it prints is no key."""
    if code is not None and not {*names} & {"SOCKET", "ELSEWHERE", "LONG"}:
        monkeypatch.setattr(plugin_child, "GuardedPlugin", _InProcess)
    verified = _prices(tmp_path)
    asked = {"names": names, "first_day": "2024-01-02", "last_day": "2024-01-05"}
    kept: list[dict[str, Any]] = []

    def bring() -> source_rows.Brought:
        with override(KEYED):
            return source_rows.bring(
                tmp_path,
                verified,
                source_rows.asking(verified, asked),
                allowed=lambda: True,
                answers=None if code is None else _answers(verified, _serve),
                record=kept,
                now=lambda: NOW,
            )

    if code is not None:
        with pytest.raises(StagingRefused) as ended:
            bring()
        assert (ended.value.code, said in ended.value.next_step) == (code, True), ended.value
    else:
        transport = httpx.MockTransport(_serve)
        monkeypatch.setattr(httpx, "HTTPTransport", lambda **_: transport)
        brought = bring()
        rows = brought.table.to_pylist()
        assert [(row["day"], row["close"]) for row in rows] == [
            (date(2024, 1, 4), 100.0),
            (date(2024, 1, 5), 50.5),
        ]
        [bar] = brought.filled.tables["external_price"].to_pylist()
        assert (bar["date"], bar["public_at"]) == (date(2024, 1, 4), NOW.replace(day=4, hour=21))
        assert {one["why"] for one in brought.filled.refused} == {"public_after_read"}
        assert not brought.filled.faults()  # a day still open is no fault of the source's
        assert brought.run.requests == (3 if names == ["TOGETHER"] else 1)
        assert KEY not in json.dumps(kept)
    assert not any((tmp_path / "staging/plugin-runs").iterdir())


@pytest.mark.proves("task_control.a_source_of_data_runs_under_its_hosts_hold")
@pytest.mark.parametrize("ending", ["cancel", "time"])
def test_a_request_that_is_out_ends_with_its_run(tmp_path: Path, ending: str) -> None:
    """A cancel, or the seconds it declares, ends the run while its address has not answered."""
    verified = _prices(tmp_path, limits={"requests": 3, "bytes": 2048, "seconds": 5})
    out, over, run = threading.Event(), threading.Event(), uuid4()

    def serve(_: httpx.Request) -> httpx.Response:
        out.set()
        if ending == "cancel":
            cancel_execution(run)
        assert over.wait(60)
        return httpx.Response(200, json=[])

    class Watched(Live):
        """The real addresses' own end, which also lets the made-up one go."""

        def end(self) -> None:
            super().end()
            over.set()

    source = source_rows.declaration(verified)
    given = httpx.MockTransport(serve)

    def answers(key: Any) -> Live:
        return Watched("by-name", source, key, lambda: True, transport=given)

    asked = {"names": ["A"], "first_day": "2024-01-02", "last_day": "2024-01-05"}
    expected = ExecutionStopped if ending == "cancel" else StagingRefused
    with execution_cancellation(run), pytest.raises(expected) as ended:
        source_rows.bring(tmp_path, verified, source_rows.asking(verified, asked), answers=answers)

    assert out.is_set() and over.is_set()
    if isinstance(ended.value, StagingRefused):
        assert ended.value.code == "task_control.source_limit_reached"
    assert not any((tmp_path / "staging/plugin-runs").iterdir())


@pytest.mark.proves("task_control.a_source_of_data_runs_under_its_hosts_hold")
def test_a_child_whose_host_is_gone_ends_at_its_next_request() -> None:
    """It asks once, reads the end of the Host's stream and stops there."""
    asks = (
        "import sys; from alphalattice.control.task_control.source_child import HostLine; "
        "HostLine(sys.stdout)({'url': 'x'}); print('went on')"
    )
    ran = subprocess.run(
        [sys.executable, "-c", asks],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert (ran.returncode, json.loads(ran.stdout)["method"]) == (1, "source.get"), ran.stderr


@pytest.mark.proves("task_control.a_source_of_data_goes_from_template_to_kept_rows")
def test_a_new_source_is_verified_recorded_enabled_and_run(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """The template passes offline; its recording needs the network's yes and names its addresses
    first; its run needs the person's yes to its fingerprint too; and what it brought stays, told
    as not kept up, once it changes."""
    workspace = _workspace(tmp_path, network=False)
    line = ["--workspace", str(workspace), "plugin"]
    entry: dict[str, Any] = {"serve": lambda _: 99, "plugin": plugin}
    assert cli.main([*line, "new", "rates", "--kind", "data"], **entry) == 0
    capsys.readouterr()
    verified = verify_plugin(workspace, "rates")
    refused = cli.main([*line, "record", "rates"], **entry)
    reply = json.loads(capsys.readouterr().out)
    set_network_access(workspace, enabled=True, now=datetime.now(UTC))
    source = workspace_plugin(workspace, "rates")
    before = source_authoring.recorded(workspace, source)
    observed = json.loads(before[0]["body"])
    given = httpx.MockTransport(lambda _: httpx.Response(200, json=observed))
    said: list[str] = []
    recorded = record_plugin(
        workspace,
        "rates",
        say=said.append,
        answers=lambda key: Live(
            "rates", source_rows.declaration(source), key, lambda: True, transport=given
        ),
    )

    assert (verified["status"], verified.get("unproved", {}).keys() <= {"memory_cap"}) == (
        "PASSED",
        True,
    ), verified
    assert verified["passed"][-3:] == ["rows", "changed_form", "address"]
    assert refused == 2 and reply["data"]["failed"]["code"] == "task_control.source_network_closed"
    assert (recorded["status"], recorded["rows"], recorded["requests"]) == ("RECORDED", 3, 1)
    assert said == ["rates asks api.example.com: at most 100 requests, 2 a second"]
    again = source_authoring.recorded(workspace, source)
    assert [one["address"] for one in again] == [one["address"] for one in before]

    ask = {"names": ["RATE", "NONE"], "first_day": "2024-01-01", "last_day": "2024-03-31"}
    fingerprint = verified["fingerprint"]
    (workspace / "plugins.toml").write_text(f'[enabled]\nrates = "{fingerprint}"\n', "utf-8")
    registry = PluginRegistry(workspace)

    def run() -> Any:
        return registry.invoke(
            "rates",
            ask,
            catalog=lambda *_: pytest.fail("a source reads no table"),
            as_of=date(2024, 4, 2),
            attended=True,
            staging=lambda: pytest.fail("a source commits no artifact"),
        )

    with pytest.raises(PluginRefused) as unconfirmed:
        run()
    decision = unconfirmed.value.decision
    assert decision is not None and unconfirmed.value.effects == ("result", "network")
    Decisions(workspace / DECISIONS_DATABASE, uuid7).answer(decision, "approve", by_person=True)

    def provider(request: httpx.Request) -> httpx.Response:
        holds = request.url.params["series"] == "RATE"
        return httpx.Response(200, json=observed) if holds else httpx.Response(404)

    monkeypatch.setattr(source_rows, "Live", partial(Live, transport=httpx.MockTransport(provider)))
    monkeypatch.setenv(history.DATA_ROOT_ENV, str(tmp_path / "data"))
    with pytest.raises(PluginRefused, match="catalog_unavailable"):  # no Host has served it
        run()
    history.open_history("test", "Test", workspace, tmp_path / "data")
    request.addfinalizer(history.close_history)
    checked: list[Any] = []
    check = source_rows.check_plugin_input
    monkeypatch.setattr(
        source_rows, "check_plugin_input", lambda *given: (checked.append(given), check(*given))
    )
    receipt = run()
    brought = receipt.output
    assert len(checked) == 1 and checked[0][0].idempotency_key == receipt.idempotency_key
    held = history.kept_file_workspace(workspace)
    assert held is not None
    [table] = brought["kept"]
    body = history.read_kept_file(held, table["file"])
    assert body is not None
    rows = source_child.read_rows(body).to_pylist()
    [kept] = registry.brought()
    module = workspace / "plugins" / "rates" / "rates.py"
    module.write_text(module.read_text(encoding="utf-8") + "\n# changed\n", encoding="utf-8")
    [stale] = registry.brought()

    assert (brought["rows"], brought["absent"], brought["first"]["value"]) == (
        3,
        ("NONE",),
        (5.33, None, 5.31),
    )
    assert "for_looking_only" not in brought
    assert (table["kind"], brought["without_value"]) == ("macro_release", 1)
    assert [(row["actual"], row["unit"], row["public_at"]) for row in rows] == [
        (5.33, "percent", datetime(2024, 2, 2, 12, tzinfo=UTC)),  # its day over everywhere
        (5.31, "percent", datetime(2024, 4, 2, 12, tzinfo=UTC)),
    ]
    [listed] = registry.kept_tables()
    whose = {"kind": "series", "source": "rates", "whose": "api.example.com"}
    assert listed == whose | {"through": "2024-03-01"}
    assert (kept["fingerprint"], kept["files"], kept["kept_up"]) == (fingerprint, 1, True)
    assert stale["last_brought"] == brought["brought_at"][:10]
    assert stale["not_kept_up_since"] >= stale["last_brought"]


@pytest.mark.proves("task_control.a_source_that_would_mislead_does_not_pass_verify")
@pytest.mark.parametrize(
    ("case", "check", "code"),
    [
        ("sound", None, None),
        ("no-split", None, None),
        ("tokyo", None, None),  # a market whose calendar starts after ours do
        ("adjusted", "splits", "plugin_verify.split_contradicts"),
        ("closed-day", "market", "plugin_verify.market_closed"),
        ("no-market", "rows", "task_control.source_market_unknown"),
        ("empty", "rows", "plugin_verify.source_empty"),
        ("default", "changed_form", "plugin_verify.changed_form_accepted"),
        ("key-kept", "address", "plugin_verify.key_recorded"),
        ("unrecorded", "rows", "task_control.source_not_recorded"),
    ],
)
def test_verify_asks_what_a_reader_of_the_rows_would_be_misled_by(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    check: str | None,
    code: str | None,
) -> None:
    """Around a split the prices are what they are declared, each day is its market's, another
    form of answer is a fault and no key is kept; a split that is not there is told as unproved."""
    _workspace(tmp_path, network=False)
    monkeypatch.setattr(plugin_child, "GuardedPlugin", _InProcess)
    calendar = {"no-market": "NOWHERE", "tokyo": "XTKS"}.get(case, "XNYS")
    market = {"calendar": calendar, "currency": "USD"}
    declared = "split_adjusted" if case == "adjusted" else "raw"
    verified = _prices(tmp_path, market=market, prices_are=declared)
    home = tmp_path / "plugins" / "by-name"
    if case == "default":
        lenient = BY_NAME.replace("rows += body", "rows += body if isinstance(body, list) else []")
        (home / "by_name.py").write_text(lenient, encoding="utf-8")
    held = [
        _row("A", "2024-01-06" if case == "closed-day" else "2024-01-04", 100.0),
        _row("A", "2024-01-09", 50.5, None if case == "no-split" else 2.0),
    ]
    ask = {"names": ["A"], "first_day": "2024-01-02", "last_day": "2024-01-09"}
    at = "https://api.example.org/A?first=2024-01-02&last=2024-01-09"
    answer = {"address": at, "status": 200, "type": "application/json", "body": json.dumps(held)}
    if case == "empty":
        answer["body"] = "[]"
    if case == "key-kept":
        answer["link"] = f"<https://api.example.org/A?key={KEY}>"
    (home / "sample.json").write_text(json.dumps(ask), encoding="utf-8")
    kept = [] if case == "unrecorded" else [answer]
    (home / "recorded.json").write_text(json.dumps({"recorded_at": "", "answers": kept}), "utf-8")
    assert verified.source is not None

    with override(KEYED):
        found = verify_plugin(tmp_path, "by-name")

    guide = GUIDE.read_text(encoding="utf-8")
    if code is None:
        told = set(found.get("unproved", {})) - {"memory_cap"}
        assert (found["status"], told) == ("PASSED", {"splits"} if case == "no-split" else set())
        assert {*re.findall(r"`(task_control\.source_[a-z_]+)`", guide)} == set(NEXT) | {
            "task_control.source_rows_invalid"
        }
        return
    assert (found["failed"]["check"], found["failed"]["code"]) == (check, code), found
    assert found["failed"]["what"] and found["failed"]["change"]
    assert f"`{code}`" in guide


@pytest.mark.proves("task_control.a_source_that_would_mislead_does_not_pass_verify")
def test_a_kind_this_release_does_not_have_is_refused_by_name(tmp_path: Path) -> None:
    """A manifest that names an unknown kind is no plugin, and one with no kind is as before."""
    _workspace(tmp_path, network=False)
    new_plugin(tmp_path, "mine")
    path = tmp_path / "plugins" / "mine" / "plugin.json"
    written = json.loads(path.read_text(encoding="utf-8"))
    assert "kind" not in written
    assert workspace_plugin(tmp_path, "mine").source is None
    declared = {"source": source_authoring._DECLARED}
    for more in ({"kind": "weather"}, declared, {"kind": "data", **declared}):
        path.write_text(json.dumps(written | more), encoding="utf-8")
        with pytest.raises(PluginRefused, match="manifest_invalid"):
            workspace_plugin(tmp_path, "mine")


@pytest.mark.proves("task_control.a_source_of_data_runs_under_its_hosts_hold")
def test_a_key_is_read_by_the_name_of_the_host_it_goes_to(tmp_path: Path) -> None:
    """No other secret of the person's is, and the refusal names the variable and the host."""
    source = source_rows.declaration(_prices(tmp_path))
    others = {"GITHUB_TOKEN": KEY, "MY_SOURCE_KEY": KEY, "ALPHALATTICE_KEY_API_EXAMPLE_NET": KEY}
    with override(Change("test-other-keys", others)), pytest.raises(StagingRefused) as absent:
        source_rows.person_key(source)
    assert absent.value.code == "task_control.source_key_absent"
    said = "ALPHALATTICE_KEY_API_EXAMPLE_ORG, the key that goes to api.example.org, is not set"
    assert absent.value.next_step.startswith(said)
    with override(KEYED):
        key = source_rows.person_key(source)
    assert key is not None and (key.host, key.secret.reveal()) == ("api.example.org", KEY)


@pytest.mark.proves("task_control.a_source_of_data_goes_from_template_to_kept_rows")
def test_a_recording_that_is_a_link_is_neither_read_nor_written(tmp_path: Path) -> None:
    """It is refused before an address is asked, and what it points at stays as it was."""
    verified = _prices(tmp_path)
    outside = tmp_path / "mine.json"
    outside.write_text('{"answers": []}', encoding="utf-8")
    os.link(outside, tmp_path / "plugins" / "by-name" / "recorded.json")
    asked = {"names": ["A"], "first_day": "2024-01-02", "last_day": "2024-01-05"}
    never = partial(pytest.fail, "an address was asked")

    with pytest.raises(StagingRefused, match="is a link"):
        source_authoring.recorded(tmp_path, verified)
    with pytest.raises(StagingRefused, match="is a link"):
        source_authoring.record(tmp_path, verified, asked, allowed=never, answers=never)

    assert outside.read_text(encoding="utf-8") == '{"answers": []}'


@pytest.mark.proves("task_control.a_source_of_data_runs_under_its_hosts_hold")
@pytest.mark.parametrize("road", ["run", "record"])
def test_a_run_stopped_after_its_child_keeps_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, road: str
) -> None:
    """A cancel that comes while the Host checks or writes the rows is still in time."""
    monkeypatch.setattr(plugin_child, "GuardedPlugin", _InProcess)
    verified, execution = _prices(tmp_path), uuid4()
    asked = {"names": ["A"], "first_day": "2024-01-02", "last_day": "2024-01-05"}
    bring = source_rows.bring

    def stopped(*given: Any, **more: Any) -> source_rows.Brought:
        found = bring(*given, **more | {"answers": _answers(verified, _serve)})
        cancel_execution(execution)
        return found

    monkeypatch.setattr(source_rows, "bring", stopped)
    monkeypatch.setattr(source_authoring, "bring", stopped)
    monkeypatch.setattr(history, "keep_workspace_file", partial(pytest.fail, "it was kept"))
    invocation = source_rows.asking(verified, asked)
    roads: dict[str, Callable[..., object]] = {
        "run": partial(source_rows.run_source, tmp_path, "w", verified, invocation),
        "record": partial(source_authoring.record, tmp_path, verified, asked),
    }
    with execution_cancellation(execution), pytest.raises(ExecutionStopped):
        roads[road](allowed=lambda: True)

    names = {one.name for one in (tmp_path / "plugins" / "by-name").iterdir()}
    assert names == {"plugin.json", "by_name.py"}


@pytest.mark.proves("task_control.a_source_of_data_goes_from_template_to_kept_rows")
@pytest.mark.parametrize("since", ["2024-03-09T01:00:00+00:00", "2024-01-01T00:00:00+00:00", None])
def test_rows_are_told_as_lapsed_only_on_the_day_on_record(
    monkeypatch: pytest.MonkeyPatch, since: str | None
) -> None:
    """The last day it brought rows is never given for the day it stopped being kept up."""
    code = "0" * 64
    files = [f"source-rows/rates/{code}/2024-02-0{day}.x.parquet" for day in (1, 2)]
    monkeypatch.setattr(history, "kept_files_held", lambda _: files)
    lapsed = {} if since is None else {("rates", f"blake3:{code}"): since}
    [told] = source_rows.kept_rows("w", {}, lapsed)

    assert (told["last_brought"], told["kept_up"]) == ("2024-02-02", False)
    assert told.get("not_kept_up_since") == ("2024-03-09" if since and "03" in since[:7] else None)


@pytest.mark.proves("task_control.database_source_sampling_reuses_fingerprint_approval")
def test_database_sampling_reuses_the_exact_fingerprint_approval(tmp_path: Path) -> None:
    """The public recording command stops before the socket and names the grant's endpoint."""
    workspace = _workspace(tmp_path, network=False)
    folder = workspace / "plugins" / "rates"
    folder.mkdir(parents=True)
    (folder / "rates.py").write_text(DATABASE_FETCH + "\n", encoding="utf-8")
    (folder / "sample.json").write_text(
        '{"names":["RATE"],"first_day":"2024-02-01","last_day":"2024-02-02"}', encoding="utf-8"
    )
    manifest = {
        "kind": "data",
        "entry": "rates:fetch",
        "files": ["rates.py"],
        "source": {
            "serves": "series",
            "names": "codes",
            "public_on": 1,
            "may_change": "versions",
            "database": {
                "engine": "postgres",
                "host": "rates.example.org",
                "port": 5434,
                "database": "figures",
                "select": "SELECT * FROM source.public.rates WHERE name = ANY($names)",
            },
        },
    }
    declaration = folder / "plugin.json"
    declaration.write_text(json.dumps(manifest), encoding="utf-8")
    first = record_plugin(workspace, "rates")
    assert first["status"] == "CONFIRMATION_REQUIRED"
    question = first["question"]
    assert (
        "rates.example.org:5434/figures with encrypted, certificate-verified TLS"
        in question["detail"]
    )
    decisions = Decisions(workspace / DECISIONS_DATABASE, uuid7)
    [pending] = decisions.pending_plugin_activations()
    assert str(pending.id) == question["decision_id"]
    decisions.answer(pending, "approve", by_person=True)
    assert (
        record_plugin(workspace, "rates")["failed"]["code"] == "task_control.source_network_closed"
    )

    manifest["source"]["database"]["encrypted"] = False
    declaration.write_text(json.dumps(manifest), encoding="utf-8")
    changed = record_plugin(workspace, "rates")
    assert changed["status"] == "CONFIRMATION_REQUIRED"
    assert changed["fingerprint"] != first["fingerprint"]
    assert " without TLS." in changed["question"]["detail"]
    assert not (folder / "recorded.json").exists()
