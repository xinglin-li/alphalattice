"""The Host's half of a data source's run: what it sends, what it counts and what ends it."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from alphalattice.control.task_control import source_run
from alphalattice.control.task_control.plugin_staging import StagingRefused
from alphalattice.control.task_control.source_child import Get, RowsInvalid, rows_table
from alphalattice.control.task_control.source_run import (
    Answered,
    Live,
    OwnFile,
    Recorded,
    SourceRun,
    Spent,
)
from alphalattice.kernel.config import Secret
from alphalattice.kernel.egress import SentKey
from alphalattice.protocols.plugin_contract.data_source import (
    ASKS_FILE,
    ASKS_LIBRARY,
    DataSource,
    Limits,
)

TEST_SOURCE = "src/alphalattice/control/task_control/source_run.py"
KEY = "s3cret/key+1"
SPELLED = (KEY, "s3cret%2Fkey%2B1", "s3cret/key%2B1", "s3cret%2fkey%2b1", r"s3cret\/key+1")
AT = "https://api.example.org/obs"
SERIES: dict[str, Any] = {
    "serves": "series",
    "names": "as given",
    "public_on": 1,
    "may_change": "never",
    "reach": ["api.example.org"],
    "pace": 50,
    "terms": {"page": "https://example.org/terms", "may_keep": True},
}
PRICES = SERIES | {
    "serves": "prices",
    "public_on": "close",
    "market": {"calendar": "XNYS", "currency": "USD"},
    "prices_are": "raw",
    "volume_is": "shares",
    "actions": "with",
}


@pytest.fixture(autouse=True)
def _made_up_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every answer here is this file's own; the suite's offline switch would refuse to ask."""
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "0")


def _source(**more: Any) -> DataSource:
    return DataSource.model_validate_json(json.dumps(SERIES | more))


def _run(
    folder: Path,
    serve: Callable[[httpx.Request], httpx.Response],
    source: DataSource,
    allowed: Callable[[], bool] = lambda: True,
) -> SourceRun:
    declared = source.key
    host = source.key_host or ""
    key = declared and SentKey(Secret(KEY), host, declared.name, declared.location)
    live = Live("mine", source, key, allowed, transport=httpx.MockTransport(serve))
    return SourceRun(source, folder, live, key, [])


def _json(body: object, **headers: str) -> httpx.Response:
    return httpx.Response(200, json=body, headers=headers)


@pytest.mark.proves("task_control.a_source_is_ended_by_name_at_its_own_limits")
@pytest.mark.parametrize(
    ("asked", "answer", "more", "code", "sent"),
    [
        ("https://api.example.com/obs", None, {}, "source_host_refused", 0),
        ("http://api.example.org/obs", None, {}, "source_host_refused", 0),
        ("https://me@api.example.org/obs", None, {}, "source_host_refused", 0),
        ("https://api.example.org:8443/obs", None, {}, "source_host_refused", 0),
        (3, None, {}, "source_request_invalid", 0),
        (AT, httpx.Response(302, headers={"location": AT}), {}, "source_redirected", 1),
        (AT, httpx.Response(429), {}, "source_rate_limited", 1),
        (AT, httpx.Response(403), {}, "source_status_refused", 1),
        (AT, httpx.Response(200, html="<p>Sign in</p>"), {}, "source_type_refused", 1),
        (AT, _json("x" * 2000), {"limits": {"bytes": 1024}}, "source_limit_reached", 1),
        (AT, httpx.ConnectError("no road"), {}, "source_unreachable", 1),
        (AT, httpx.ReadTimeout("slow"), {}, "source_unreachable", 1),
    ],
    ids=[
        "host",
        "plain-http",
        "user",
        "port",
        "no-address",
        "redirect",
        "rate-limit",
        "status",
        "login",
        "bytes",
        "unreachable",
        "timeout",
    ],
)
def test_an_answer_that_is_none_ends_the_run_by_name(
    tmp_path: Path, asked: Any, answer: Any, more: dict[str, Any], code: str, sent: int
) -> None:
    """Each is refused at the Host, says what to do, and leaves nothing for the source to read."""
    seen: list[httpx.Request] = []

    def serve(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if isinstance(answer, Exception):
            raise answer
        response: httpx.Response = answer
        return response

    run = _run(tmp_path, serve, _source(**more))
    with pytest.raises(StagingRefused) as ended:
        run.answer({"url": asked, "query": {}})
    run.clear()

    assert (ended.value.code, len(seen)) == (f"task_control.{code}", sent)
    assert "; " in ended.value.next_step
    assert list(tmp_path.iterdir()) == []


@pytest.mark.proves("task_control.a_source_is_ended_by_name_at_its_own_limits")
def test_a_request_is_counted_and_the_yes_is_read_before_each_send(tmp_path: Path) -> None:
    """One request past the limit is never sent, and neither is one after the yes lapses."""
    seen: list[httpx.Request] = []

    def serve(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _json([])

    get = {"url": AT, "query": {}}
    once = _run(tmp_path, serve, _source(limits={"requests": 1}))
    once.answer(get)
    with pytest.raises(StagingRefused, match="source_limit_reached"):
        once.answer(get)
    yes = [True]
    lapsing = _run(tmp_path, serve, _source(), allowed=lambda: yes[0])
    lapsing.answer(get)
    yes[0] = False
    with pytest.raises(StagingRefused, match="source_network_closed"):
        lapsing.answer(get)

    assert len(seen) == 2


@pytest.mark.proves("task_control.a_source_is_ended_by_name_at_its_own_limits")
def test_a_rate_limit_is_never_an_absence(tmp_path: Path) -> None:
    """Whatever a source holds as absent, too many requests end its run and keep no answer."""
    source = _source().model_copy(update={"absent": (404, 429)})
    run = _run(tmp_path, lambda _: httpx.Response(429), source)
    with pytest.raises(StagingRefused, match="source_rate_limited"):
        run.answer({"url": AT, "query": {}})
    assert run.record == []


@pytest.mark.proves("task_control.a_source_reads_each_page_and_gives_rows_as_they_came")
def test_a_recording_answers_in_the_order_it_was_asked(tmp_path: Path) -> None:
    """An address asked twice gives its first answer first, and nothing for a third time."""
    live = iter([[1], [2]])
    run = _run(tmp_path, lambda _: _json(next(live)), _source())
    get = Get(run.source, tmp_path, run.answer)
    replay = SourceRun(run.source, tmp_path, Recorded("mine", run.source, run.record or []))
    again = Get(run.source, tmp_path, replay.answer)

    assert [get(AT), get(AT)] == [[1], [2]]
    replay.answers = Recorded("mine", run.source, run.record or [])
    assert [again(AT), again(AT)] == [[1], [2]]
    with pytest.raises(StagingRefused, match="asked once more than it was"):
        again(AT)


@pytest.mark.proves("task_control.a_sources_key_is_never_shown_or_kept")
@pytest.mark.parametrize("location", ["query", "header", "cookie"])
def test_the_persons_key_is_sent_and_stands_nowhere_else(
    tmp_path: Path, location: str, caplog: pytest.LogCaptureFixture
) -> None:
    """It is sent where it is declared and to its own host alone; the body, the recording, the log
    and every refusal hold its place alone, also where the answer spells it across two chunks or in
    its type."""
    caplog.set_level("DEBUG")
    seen: list[httpx.Request] = []

    def serve(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if "fail" in request.url.params:
            raise httpx.ConnectError(f"no road to {request.url} with {KEY}")
        if "page" in request.url.params:
            return httpx.Response(200, content=b"", headers={"content-type": f"text/{KEY}"})
        text = ("[" + ",".join(f'"{one}"' for one in SPELLED) + ',"end"]').encode()
        chunks = [text[at : at + 5] for at in range(0, len(text), 5)]
        return httpx.Response(
            200,
            content=iter(chunks),
            headers={
                "content-type": f"application/json; for={KEY}",
                "set-cookie": f"seen={KEY}; Domain=.example.org; Path=/",
                "link": f"<{AT}?k={KEY}>; rel=next",
            },
        )

    source = _source(
        reach=["api.example.org", "data.example.org"],
        key={"host": "api.example.org", "name": "X-Key", "location": location},
    )
    run = _run(tmp_path, serve, source)
    reply = run.answer({"url": AT, "query": {"id": "A"}})
    body = (tmp_path / reply["file"]).read_text(encoding="utf-8")
    with pytest.raises(StagingRefused) as ended:
        run.answer({"url": AT, "query": {"fail": "1"}})
    with pytest.raises(StagingRefused, match="source_type_refused") as another:
        run.answer({"url": AT, "query": {"page": "1"}})
    run.answer({"url": "https://data.example.org/obs", "query": {}})

    sent, elsewhere = seen[0], seen[-1]
    carried = f"{elsewhere.url} {elsewhere.headers}"
    assert elsewhere.url.host == "data.example.org"
    assert not [one for one in (*SPELLED, "X-Key", "x-key") if one in carried]
    where = {
        "query": sent.url.params.get("X-Key"),
        "header": sent.headers.get("X-Key"),
        "cookie": sent.headers.get("cookie", "").removeprefix("X-Key="),
    }
    assert where[location] == KEY
    assert json.loads(body) == ["KEY"] * len(SPELLED) + ["end"]
    assert [one["type"] for one in run.record or []] == ["application/json"] * 2
    shown = [str(ended.value), str(another.value), json.dumps(run.record), json.dumps(reply)]
    shown += [caplog.text, repr(run)]
    assert not [text for text in shown for one in SPELLED if one in text]


@pytest.mark.proves("task_control.a_source_reads_each_page_and_gives_rows_as_they_came")
@pytest.mark.parametrize(
    "pages",
    [
        {"type": "offset", "data_selector": "rows", "limit": 2},
        {"type": "offset", "data_selector": "rows", "limit": 2, "total_path": "n"},
        {"type": "page_number", "data_selector": "rows", "base_page": 1},
        {"type": "cursor", "cursor_path": "more.at", "cursor_param": "at"},
        {"type": "json_link", "next_url_path": "links.next"},
        {"type": "header_link"},
        {"type": "header_cursor", "cursor_key": "X-Next", "cursor_param": "at"},
    ],
    ids=lambda pages: str(pages["type"]) + ("-total" if "total_path" in pages else ""),
)
def test_every_page_is_asked_once_and_counted(tmp_path: Path, pages: dict[str, Any]) -> None:
    """Five rows in pages of two are read whole whatever way the source names its next page, and
    a recording of them answers the same."""
    rows = [1, 2, 3, 4, 5]

    def serve(request: httpx.Request) -> httpx.Response:
        asked = request.url.params
        start = int(asked.get("offset", asked.get("at", 0)))
        if "page" in asked:
            start = (int(asked["page"]) - 1) * 2
        after = start + 2 if start + 2 < len(rows) else None
        link = after and f"{AT}?at={after}"
        body = {"rows": rows[start : start + 2], "n": 5, "more": {"at": after}}
        headers = {"link": f'<{AT}>; rel="prev", <{link}>; rel="next"', "X-Next": str(after)}
        return _json(body | {"links": {"next": link}}, **(headers if after else {}))

    run = _run(tmp_path, serve, _source(pages=pages))
    found = Get(run.source, tmp_path, run.answer)(AT, first=date(2024, 1, 2))

    assert [row for page in found for row in page["rows"]] == rows
    ends_on_none = pages["type"] in ("offset", "page_number") and "total_path" not in pages
    assert run.requests == len(found) == 3 + ends_on_none
    again = Recorded("mine", run.source, run.record or [])
    replay = SourceRun(run.source, tmp_path, again)
    assert Get(run.source, tmp_path, replay.answer)(AT, first=date(2024, 1, 2)) == found
    with pytest.raises(StagingRefused, match="source_not_recorded"):
        replay.answer({"url": AT, "query": {"another": "1"}})


@pytest.mark.proves("task_control.a_source_reads_each_page_and_gives_rows_as_they_came")
@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({}, None),
        ({"volume": "n/a"}, None),
        ({"volume": "about 5"}, "no number"),
        ({"close": True}, "no number"),
        ({"close": float("inf")}, "no number"),
        ({"day": "2024-02-30"}, "no day"),
        ({"name": ""}, "no name"),
        ({"vwap": 9.5}, None),
        (None, "not a list of rows"),
    ],
    ids=[
        "plain",
        "no-value",
        "words",
        "truth",
        "infinite",
        "no-such-day",
        "no-name",
        "one-beside",
        "no-rows",
    ],
)
def test_rows_are_typed_and_none_is_changed(
    change: Mapping[str, Any] | None, said: str | None
) -> None:
    """Text becomes its number or its day, a declared no-value stays missing, and what cannot be
    read is named with its row."""
    source = DataSource.model_validate_json(json.dumps(PRICES | {"no_value": ["n/a"]}))
    row = {"name": "AAA", "day": "2024-01-02T00:00:00Z", "split": None, "dividend": "0.5"}
    row |= dict.fromkeys(("open", "high", "low", "close", "volume"), "10.25")
    given: Any = {"error": "limit"} if change is None else [row | dict(change)]
    if said is not None:
        with pytest.raises(RowsInvalid, match=said):
            rows_table(given, source, "prices")
        return
    [read] = rows_table(given, source, "prices").to_pylist()
    assert (read["day"], read["close"], read["split"]) == (date(2024, 1, 2), 10.25, None)
    assert read["volume"] == (None if "volume" in (change or {}) else 10.25)
    assert read["beside"] == ('{"vwap": 9.5}' if "vwap" in (change or {}) else None)


@pytest.mark.proves("task_control.a_library_spends_the_runs_own_count")
def test_a_run_ends_at_the_first_request_or_byte_past_its_limits() -> None:
    """The last one allowed is allowed, and the one after says which limit it met."""
    spent = Spent(Limits(requests=2, bytes=2048))
    for _ in range(2):
        spent.ask()
        spent.take(1024)
    with pytest.raises(StagingRefused, match="more than 2 times"):
        spent.ask()
    with pytest.raises(StagingRefused, match="more than 2048 bytes"):
        spent.take(1)


class _Asked:
    """What a library answers, its gate having counted one connection of 20 bytes."""

    def __init__(self, spent: Spent) -> None:
        self.spent = spent

    @contextmanager
    def ask(self, _address: str) -> Iterator[Answered]:
        self.spent.ask()
        self.spent.take(20)
        yield Answered(200, "application/json", None, None, (b"[1, 2, 3]",))

    def end(self) -> None:
        """Nothing is out."""

    def close(self) -> None:
        """Nothing is held."""


@pytest.mark.proves("task_control.a_library_spends_the_runs_own_count")
def test_a_librarys_call_costs_the_run_what_its_gate_counted(tmp_path: Path) -> None:
    """Neither the call that reaches the library nor the file it answers with is counted beside
    its connections, so one connection is enough for a run that may make one."""
    library = {"packages": ["made-up==1.0"], "sends_by": "python"}
    source = _source(library=library, limits={"requests": 1})
    spent = Spent(source.limits)
    run = SourceRun(source, tmp_path, _Asked(spent), spent=spent)
    assert run.answer({"url": ASKS_LIBRARY, "query": {"call": "{}"}})["file"]
    assert (run.requests, run.received) == (1, 20)


@pytest.mark.skipif(os.name != "nt", reason="only Windows signs in to a share by its name")
@pytest.mark.proves("task_control.a_source_is_ended_by_name_at_its_own_limits")
@pytest.mark.parametrize(
    "way",
    [
        r"\\server\share\mine.csv",
        "//server/share/mine.csv",
        r"\\?\UNC\server\share\mine.csv",
        r"Z:\mine.csv",
        r"D:\linked\mine.csv",
    ],
    ids=["a-share", "with-slashes", "its-long-name", "a-drive-that-is-one", "a-link-to-one"],
)
def test_a_file_whose_way_leaves_this_machine_is_refused_and_never_opened(
    monkeypatch: pytest.MonkeyPatch, way: str
) -> None:
    """A folder of this machine's own that is a link is followed by its name alone."""
    linked = Path(r"D:\linked")
    looked: list[Path] = []
    monkeypatch.setattr(source_run, "drive_kind", lambda drive: 4 if drive == "Z:" else 3)
    monkeypatch.setattr(Path, "is_symlink", lambda one: looked.append(one) or one == linked)
    monkeypatch.setattr(Path, "is_junction", lambda _: False)
    monkeypatch.setattr(Path, "readlink", lambda _: Path(r"\\?\UNC\server\share"))
    monkeypatch.setattr(Path, "open", lambda *_: pytest.fail("the file was opened"))

    with pytest.raises(StagingRefused, match="another machine"), OwnFile(way).ask(ASKS_FILE):
        pass

    assert not any("server" in str(one) for one in looked)


@pytest.mark.proves("task_control.database_source_declares_one_endpoint")
def test_database_source_declares_one_endpoint_and_its_encryption() -> None:
    """The declaration names one target and a remote connection requires verified TLS by default."""
    endpoint = {
        "engine": "postgres",
        "host": "rates.example.org",
        "port": 5434,
        "database": "figures",
        "select": "SELECT * FROM source.public.rates WHERE name = ANY($names)",
    }
    remote = _source(reach=[], terms=None, database=endpoint)
    assert remote.database is not None and remote.database.tls and remote.asks_network
    assert remote.database.endpoint == "rates.example.org:5434/figures"
    loopback = _source(reach=[], terms=None, database=endpoint | {"host": "::1"})
    assert loopback.database is not None and not loopback.database.tls and loopback.asks_network
    assert loopback.database.endpoint == "[::1]:5434/figures"
    with pytest.raises(ValueError, match="one host, port and database"):
        _source(reach=[], terms=None, database=endpoint | {"file": "/tmp/second.sqlite"})
    with pytest.raises(ValueError, match="database host is localhost"):
        _source(
            reach=[],
            terms=None,
            database=endpoint | {"host": "host1.example.org,host2.example.org"},
        )
    with pytest.raises(ValueError, match="database supplies one JSON row set"):
        _source(database=endpoint)


@pytest.mark.proves("task_control.database_source_timeout_names_its_progress")
def test_database_reader_timeout_names_the_limit_and_received_rows() -> None:
    """The timeout refusal states the declared deadline and the last observed row count."""
    stopped = source_run.database_limit_refused("seconds", 10, 2048)
    assert stopped.code == "task_control.source_database_limit"
    assert stopped.next_step.startswith("its seconds limit is 10. 2048 rows received")
