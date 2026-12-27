"""The example workspace: how its files open pages, and the research an agent reads of it."""

import io
import json
import lzma
import sys
import threading
from dataclasses import replace

import pytest

from alphalattice.interface.local_application import example_host, example_pack
from alphalattice.interface.local_application.cli_contract import client_refusal, worded
from alphalattice.interface.local_application.example_host import (
    example_application,
    open_example,
)
from alphalattice.interface.local_application.example_pack import (
    MOST_CHARACTERS,
    SCHEMA,
    ExamplePack,
    example_research,
    example_site,
    read_example,
    read_key,
)
from alphalattice.interface.local_application.web import (
    AdmittedRequest,
    LocalWebApplication,
    LocalWebResponse,
)

TEST_SOURCE = "src/alphalattice/interface/local_application/example_pack.py"
ADDRESSES = {
    "workbench.css": "/workbench.0123456789.css",
    "workbench.js": "/workbench.0123456789.js",
    "fonts/inter-latin.woff2": "/fonts/inter-latin.0123456789.woff2",
}
FACE = ADDRESSES["fonts/inter-latin.woff2"]
BUILT = {
    "workbench-manifest.json": json.dumps(ADDRESSES).encode(),
    "workbench.html": (
        f'<head><link rel="stylesheet" href="{ADDRESSES["workbench.css"]}">'
        f'<script src="{ADDRESSES["workbench.js"]}" defer></script></head>'
    ).encode(),
    "workbench.css": f"@font-face {{ src: url({FACE}) }}".encode(),
    "workbench.js": b"start();",
    "fonts/inter-latin.woff2": b"face",
}
"""A page as its build leaves it, of one sheet, one script and one face."""
PACK = ExamplePack(
    version="0.3.1",
    days={"en": "2026-12-23", "zh": "2026-12-24"},
    research={},
    reads={
        "en /api/workbench/company?company=APA&date=2026-12-23": "answers/0.3.1/0.json",
        "en /report/day?update=1": "answers/0.3.1/1.html",
    },
    files={
        "answers/0.3.1/0.json": b'{"ticker": "APA"}',
        "answers/0.3.1/1.html": b"<!doctype html><style>p{}</style><p>Day</p>",
    },
)


def _kept(tmp_path, **changed):
    """A pack in its file."""
    files = {name: raw.decode() for name, raw in PACK.files.items()}
    said = {"schema": SCHEMA, "version": PACK.version, "days": PACK.days, "research": {}}
    said |= {"reads": PACK.reads, "files": files} | changed
    path = tmp_path / "example.json.xz"
    path.write_bytes(lzma.compress(json.dumps(said).encode()))
    return path


@pytest.mark.proves("local_application.the_example_opens_every_page_from_files")
def test_a_pack_gives_each_read_its_answer(tmp_path):
    assert read_example(_kept(tmp_path)) == PACK
    assert read_key("/api/workbench/company?date=2026-12-23&company=APA", "en") in PACK.reads
    assert read_key("/api/activity?limit=2&after=x&watch=a%2Cb", "zh") == "zh /api/activity?limit=2"
    assert read_key("/api/session", "en") == "en /api/session"


@pytest.mark.proves("local_application.the_example_opens_every_page_from_files")
def test_a_pack_that_is_none_is_refused_by_name(tmp_path):
    broken = tmp_path / "broken.xz"
    broken.write_bytes(b"not a pack")
    for path in (tmp_path / "absent.xz", broken, _kept(tmp_path, files={})):
        with pytest.raises(ValueError, match=r"^example\.unreadable$"):
            read_example(path)


@pytest.mark.proves("local_application.the_example_opens_every_page_from_files")
@pytest.mark.parametrize(
    "name",
    [
        "../0.json",
        "answers/0.3.1/../../0.json",
        "/answers/0.3.1/0.json",
        "//another.host/0.json",
        "https://another.host/0.json",
        "C:/0.json",
        "index.html",
        "example.0.3.1.js",
        "answers/0.3.0/0.json",
        "answers/0.3.1/0.js",
    ],
)
def test_a_pack_holds_answers_by_their_own_names_alone(tmp_path, name):
    """A name decides where a file is laid and what the page asks for, so none leads elsewhere or
    takes the place of a file the example makes itself."""
    changed = {"reads": {"en /api/session": name}, "files": {name: "{}"}}
    with pytest.raises(ValueError, match=r"^example\.unreadable$"):
        read_example(_kept(tmp_path, **changed))


@pytest.mark.proves("local_application.the_example_opens_every_page_from_files")
@pytest.mark.parametrize("version", ["", "../0.3.1", "0.3.1/x", "latest"])
def test_a_pack_of_no_release_is_refused(tmp_path, version):
    with pytest.raises(ValueError, match=r"^example\.unreadable$"):
        read_example(_kept(tmp_path, version=version, reads={}, files={}))


@pytest.mark.proves("local_application.the_example_opens_every_page_from_files")
def test_its_page_stands_in_any_folder():
    """Every address in it is relative, and the script that names its reads comes first."""
    site = example_site(PACK, BUILT)
    page = site["index.html"][0].decode()
    scripts = [part.split('"')[0] for part in page.split('<script src="')[1:]]
    assert scripts[0].startswith("example.") and set(scripts) <= site.keys()
    assert 'src="/' not in page and 'href="/' not in page
    sheet = next(body for name, (body, _) in site.items() if name.endswith(".css")).decode()
    assert (
        "url(/" not in sheet
        and site["answers/0.3.1/0.json"][0] == PACK.files["answers/0.3.1/0.json"]
    )


@pytest.mark.proves("local_application.the_example_opens_every_page_from_files")
def test_settings_names_the_release_that_shows_the_example(monkeypatch):
    """A pack is kept from one release to the next, and Settings, Version said the old one."""
    monkeypatch.setattr(example_pack, "version", {"alphalattice": "9.8.7"}.get)
    name, recorded = "answers/0.3.1/2.json", b'{"installed": {"version": "0.3.0", "notes": null}}'
    pack = replace(PACK, reads={"en /api/upgrade": name}, files={name: recorded})
    said = json.loads(example_site(pack, BUILT)[name][0])
    assert said == {"installed": {"version": "9.8.7", "notes": None}}


def _asked(application, target):
    host = {"Host": "127.0.0.1:1"}
    admitted = application.preflight(method="GET", target=target, headers=host)
    if isinstance(admitted, LocalWebResponse):
        return admitted
    return application.dispatch(admitted, b"")


@pytest.mark.proves("local_application.the_example_opens_every_page_from_files")
def test_the_hosts_own_application_serves_the_example_and_takes_no_write():
    application = example_application(PACK, BUILT)
    application.allowed_hosts = frozenset({"127.0.0.1:1"})
    page = _asked(application, "/")
    assert page.status == 200 and b"example." in page.body and not page.framed
    report = _asked(application, "/" + PACK.reads[read_key("/report/day?update=1", "en")])
    assert b"Day" in report.body and report.framed
    assert "sha256-" in (report.content_security_policy or ""), "its own style, and no other"
    plain = LocalWebApplication()
    assert application.routes.keys() == plain.routes.keys(), "no route of its own, so no write"


class _Service:
    """A service that stands on no port, and passes on what it serves."""

    url = "http://127.0.0.1:1/"

    def __init__(self, application, port):
        self.application, self.port = application, port

    def start(self):
        if self.port == 80:
            raise PermissionError(13, "another program has it")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None


class _Pipe(io.StringIO):
    """What an agent reads a command by: it gets what was printed once that is passed on."""

    read = ""

    def flush(self):
        self.read = self.getvalue()


@pytest.mark.proves("local_application.the_example_opens_every_page_from_files")
def test_the_example_ends_half_an_hour_after_its_last_read(monkeypatch, tmp_path):
    """And not after it last looked: read once five seconds in, it ends at 30:05."""
    clock, service, waited = [0.0], [], []

    class Reader(threading.Event):
        def wait(self, timeout=None):
            assert "http://127.0.0.1:1/" in pipe.read
            if not waited:
                served = service[0].application
                served.allowed_hosts = frozenset({"127.0.0.1:1"})
                clock[0] = 5.0
                assert _asked(served, "/").status == 200
                clock[0] = 9.0
                sent_on = served.dispatch(
                    AdmittedRequest(None, None, {}, 0, False, launch=True), b""
                )
                assert sent_on.status == 303, "which reads nothing"
                clock[0] = 0.0
            waited.append(timeout)
            clock[0] += timeout
            return False

    def stands(application, port):
        service.append(_Service(application, port))
        return service[0]

    pipe = _Pipe()
    monkeypatch.setattr(example_host, "built_files", lambda _root: BUILT)
    monkeypatch.setattr(example_host, "LocalWebService", stands)
    monkeypatch.setattr(example_host, "monotonic", lambda: clock[0])
    monkeypatch.setattr(sys, "stdout", pipe)
    assert open_example(browser=False, path=_kept(tmp_path), stopped=Reader()) == 0
    assert waited == [1800, 5] and clock == [1805]
    said = pipe.read.splitlines()
    assert "http://127.0.0.1:1/" in said[0] and "2026-12-23" in said[0] and "30" in said[1]


@pytest.mark.proves("local_application.the_example_opens_every_page_from_files")
def test_a_port_another_program_has_is_refused_by_name(monkeypatch, tmp_path):
    monkeypatch.setattr(example_host, "built_files", lambda _root: BUILT)
    monkeypatch.setattr(example_host, "LocalWebService", _Service)
    with pytest.raises(ValueError, match=r"^example\.port_taken$"):
        open_example(80, browser=False, path=_kept(tmp_path))
    refusal = client_refusal("example.port_taken")
    assert refusal.outcome == "REFUSED" and "--port" in str(worded(refusal.detail))


WORK = {
    "id": "work",
    "asked": "Do last year's winners beat their list?",
    "sentence": "test whether holding last year's winners works",
    "tries": 2,
    "considered": None,
    "tries_list": [
        {
            "trial": "t1",
            "name": "Winners",
            "value": "-1.2 points a year",
            "word": "none",
            "left": "Fees.",
        },
        {
            "trial": "t2",
            "name": "Slower",
            "change": "Hold a month",
            "lead": 0.00441,
            "value": "+0.4 points a year versus the equal-weight benchmark",
            "word": "failed",
            "left": "t 0.21, below the threshold of 2.54; the excess is not significant.",
        },
    ],
    "conclusion": "They did not, after costs.",
    "found": ["Turnover took the lead."],
    "taught": [{"line": "Ask of the costs first.", "at": "2026-12-23"}],
    "next": [],
    "not_done": [],
    "next_requests": {"goal": {"operation": "GOAL_SHOW"}},
}


def _of(work, **changed):
    """The pack whose research `work` is, of the reader's own language unless told."""
    reads, files = {"en /api/workbench/record?id=work": "w.json"}, {"w.json": json.dumps(work)}
    kept = {"research": {"en": "work"}, "reads": reads} | changed
    raw = {name: text.encode() for name, text in files.items()}
    return ExamplePack(version=PACK.version, days=PACK.days, files=raw, **kept)


@pytest.mark.proves("local_application.an_agent_reads_the_examples_research_whole")
def test_an_agent_reads_the_research_from_its_question_to_what_it_taught():
    """With nothing that opens a workspace there is none of."""
    shown = example_research(_of(WORK), "en")
    assert (shown["asked"], shown["conclusion"]) == (WORK["sentence"], WORK["conclusion"])
    assert shown["tries"]["columns"] == ("name", "change", "lead_points_a_year", "word")
    assert shown["tries"]["rows"] == [
        ["Winners", None, "Fees.", "none"],
        ["Slower", "Hold a month", 0.4, "failed"],
    ]
    assert shown["taught"] == ["Ask of the costs first."] and "next_requests" not in shown


@pytest.mark.proves("local_application.an_agent_reads_the_examples_research_whole")
def test_a_language_whose_own_work_is_open_reads_the_one_that_was_ended():
    """With the day it was recorded at, and not the reader's own."""
    shown = example_research(_of(WORK), "zh")
    assert (shown["day"], shown["conclusion"]) == ("2026-12-23", WORK["conclusion"])
    with pytest.raises(ValueError, match=r"^example\.unreadable$"):
        example_research(_of(WORK, research={}), "zh")


@pytest.mark.proves("local_application.an_agent_reads_the_examples_research_whole")
def test_a_research_longer_than_an_agent_should_read_is_shown_to_none():
    long = WORK | {"found": ["x" * MOST_CHARACTERS]}
    with pytest.raises(ValueError, match=r"^example\.unreadable$"):
        example_research(_of(long), "en")
