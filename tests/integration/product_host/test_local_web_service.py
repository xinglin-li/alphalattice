"""Local Web transport, lifecycle and product routes."""

from __future__ import annotations

import ctypes
import http.client
import http.cookiejar
import json
import os
import shutil
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from contextlib import ExitStack, closing, nullcontext, suppress
from datetime import UTC, date, datetime, timedelta
from http.client import HTTPConnection, HTTPException, HTTPMessage
from io import BytesIO
from pathlib import Path
from sqlite3 import connect
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.page_frame import TRYOUT_LABEL
from alphalattice.capabilities.domain_contracts.project_layout import command_prefix
from alphalattice.capabilities.domain_contracts.waits import wait_until
from alphalattice.control.product_host.composition.local_web_session import (
    HANDLED_OPERATION_ROUTES,
    OPERATION_ROUTES,
    LocalPortfolioWebSession,
    LocalWebSessionError,
)
from alphalattice.control.product_host.composition.portfolio_research_operations import (
    PortfolioRunCommand,
)
from alphalattice.control.product_host.composition.research_workspace import (
    initialize_research_workspace,
    publish_research_workspace_manifest,
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.research_authoring.factor_inputs import (
    bind_factor_inputs,
    factor_input_paths,
    read_factor_bundle,
)
from alphalattice.control.task_control.queue import write_queue_setting
from alphalattice.control.task_control.registry import TaskQueueFull
from alphalattice.control.workspace_runtime.content_store import full_content_proof
from alphalattice.foundation.data_layer import create_data_root
from alphalattice.foundation.data_layer.log import COMMIT_TIMER, HostLog
from alphalattice.foundation.data_layer.upgrade import Family, UpgradeRunner
from alphalattice.interface.local_application import client, native_bridge, workbench_assets
from alphalattice.interface.local_application.answers import continuation_problem
from alphalattice.interface.local_application.cli_contract import (
    CLIENT_HEADER,
    INSTANCE_HEADER,
    WORKSPACE_HEADER,
    WORKSPACE_PURPOSE_HEADER,
    RequestProvenance,
    join,
    refusal_words,
    shell,
    worded_refusal,
)
from alphalattice.interface.local_application.dispatcher import CommandAdmission
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchRequestDocument as PortfolioResearchAgentRequest,
)
from alphalattice.interface.local_application.web import (
    BROWSER_REFUSED_PORTS,
    CONTENT_SECURITY_POLICY,
    LAUNCH_PATH,
    OPEN_THE_REPORT,
    OPEN_THE_WORKBENCH,
    REOPEN_FROM_LAUNCH_URL,
    SESSION_COOKIE,
    SESSION_HEADER,
    AdmittedRequest,
    LocalWebApplication,
    LocalWebResponse,
    LocalWebService,
    bind_browser_safe,
    session_cookie_name,
)
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    PortfolioResearchSpec,
)
from alphalattice.investment.portfolio_strategy_lab.application.task import (
    PortfolioResearchTaskAdapter,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.static import (
    format_book_change,
    format_book_weight,
)
from alphalattice.kernel import storage
from alphalattice.kernel.identity import blake3_filename
from alphalattice.protocols.research_authoring.contracts import AuthoringError
from tests._support.identity_fixtures import fixture_digest
from tests._support.workspace_reporting import assert_tryout_page
from tests.portfolio_strategy_lab.host_requests import _json, _request
from tests.portfolio_strategy_lab.local_web_support import (
    _agent,
    _manifest,
    _raw,
    _resolved,
    _Resolver,
    _run_to_completion,
)
from tests.researcher_methodology_surface.factor_web_support import _session
from tests.researcher_methodology_surface.real_workspace import (
    build_real_risk_workspace,
    publish_causal_outcomes,
)
from tests.workspace_task_runner.task_control_support import task_log


@pytest.fixture(autouse=True)
def _host_priority_recorded(monkeypatch):
    """An in-process Host lowers its own process as it enters serving; here that process is the
    test runner's, so the lowering is recorded instead of kept for the rest of the session."""
    from alphalattice.capabilities.domain_contracts import spawn

    lowered: list[str] = []
    monkeypatch.setattr(spawn, "lower_worker_priority", lambda: lowered.append("lowered"))
    return lowered


def test_every_response_carries_the_local_only_headers(
    read_only_live: LocalPortfolioWebSession,
) -> None:
    status, headers, body = _request(read_only_live, "/")
    assert status == 200
    assert headers["Content-Security-Policy"] == CONTENT_SECURITY_POLICY
    assert "connect-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["Cross-Origin-Opener-Policy"] == "same-origin"
    assert "Access-Control-Allow-Origin" not in headers
    assert "Set-Cookie" not in headers
    assert "<title>AlphaLattice · Local Web</title>" in body.decode("utf-8")


def test_assets_are_cached_by_content_hash_and_nothing_else_is(
    read_only_live: LocalPortfolioWebSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    "Assets are cached by content hash and nothing else is."
    built_assets = workbench_assets.built_files(workbench_assets.ROOT)
    manifest = json.loads(built_assets["workbench-manifest.json"])
    _status, headers, body = _request(read_only_live, "/")
    page = body.decode("utf-8")
    assert headers.get("Cache-Control") == "no-store"
    for name in ("workbench-prelude.js", "workbench.css", "workbench.js"):
        hashed = manifest[name]
        assert hashed in page, (name, hashed)
        status, hashed_headers, hashed_body = _request(read_only_live, hashed)
        assert status == 200
        assert hashed_headers.get("Cache-Control") == "public, max-age=31536000, immutable"
        status, plain_headers, plain_body = _request(read_only_live, f"/{name}")
        assert status == 200
        assert plain_headers.get("Cache-Control") == "no-store"
        assert plain_body == hashed_body
    assert manifest["workbench.zh.js"] not in page
    assert _request(read_only_live, manifest["workbench.zh.js"])[0] == 200
    before_links = page.split("<link", 1)[0]
    assert "workbench-prelude" in before_links, "the prelude runs before the stylesheet"
    assert _request(read_only_live, "/api/session")[1].get("Cache-Control") == "no-store"
    routes = _json(read_only_live, "/api/session")["routes"]
    assert routes == {
        op: {"method": m, "path": p} for m, p, op in (*OPERATION_ROUTES, *HANDLED_OPERATION_ROUTES)
    }
    assert read_only_live.web is not None
    assert len(routes) == len(OPERATION_ROUTES) + len(HANDLED_OPERATION_ROUTES)
    for operation, route in routes.items():
        assert (route["method"], route["path"]) in read_only_live.web.application.routes, operation
    assert routes["EVIDENCE_LEDGER"] == {"method": "GET", "path": "/api/evidence-cro/ledger"}
    assert routes["DATA_UPDATE_RUN"] == {"method": "POST", "path": "/api/data-update/run"}
    assert routes["RESEARCH_UPDATE_AUTOMATION_CONFIGURE"] == {
        "method": "POST",
        "path": "/api/research-update/automation",
    }
    assert {"EVIDENCE_REFRESH", "EVIDENCE_SELECT", "CRO_REVIEW", "EVIDENCE_CRO_EXPORT"} <= set(
        routes
    )
    from alphalattice.control.product_host.composition import local_web_session as owner

    copied = tmp_path / "assets"
    shutil.copytree(owner.ASSET_ROOT, copied, ignore=shutil.ignore_patterns("workbench-source"))
    (copied / "workbench.js").write_bytes(b"stale")
    read_only_live.stop()
    with monkeypatch.context() as patch:
        patch.setattr(owner, "ASSET_ROOT", copied)
        with pytest.raises(ValueError, match=r"^local_web\.assets_stale$"):
            read_only_live.start()
    read_only_live.start()
    words = refusal_words("local_web.assets_stale")
    assert words["next_action"] == "BUILD_LOCAL_WEB_ASSETS_AND_SERVE_AGAIN"
    assert native_bridge.WORKBENCH_BUILD in words["detail"]  # the doctor's own command


def test_no_asset_reaches_outside_the_machine(read_only_live: LocalPortfolioWebSession) -> None:
    "No CDN, font host, analytics beacon or absolute URL anywhere in the page."
    pages = []
    for path in ("/", "/workbench.css", "/workbench.js"):
        _status, _headers, body = _request(read_only_live, path)
        pages.append(body.decode("utf-8"))
    joined = "\n".join(pages)
    joined = joined.replace("http://www.w3.org/2000/svg", "")
    for marker in ("http://", "https://", "//cdn", "googleapis", "analytics", "fonts."):
        assert marker not in joined, marker


@pytest.mark.parametrize(
    ("label", "kwargs", "expected"),
    [
        pytest.param("bad host", {"host": "evil.example"}, "host_not_allowed", id="bad-host"),
        pytest.param(
            "bad origin", {"origin": "http://evil.example"}, "origin_not_allowed", id="bad-origin"
        ),
        pytest.param(
            "absent origin", {"omit_origin": True}, "origin_absent_on_mutation", id="absent-origin"
        ),
        pytest.param(
            "form content type",
            {"content_type": "application/x-www-form-urlencoded"},
            "content_type_not_json",
            id="form-body",
        ),
        pytest.param("absent token", {"token": None}, "session_token_absent", id="absent-token"),
        pytest.param("absent cookie", {"cookie": None}, "session_token_absent", id="absent-cookie"),
        pytest.param("wrong token", {"token": "0" * 43}, "session_token_invalid", id="wrong-token"),
        pytest.param(
            "wrong cookie", {"cookie": "0" * 43}, "session_token_invalid", id="wrong-cookie"
        ),
    ],
)
def test_a_mutation_is_refused_before_any_application_work(
    read_only_live: LocalPortfolioWebSession, label: str, kwargs: dict[str, Any], expected: str
) -> None:
    "Eight ways to be unauthorised, and no task admitted by any of them."
    admissions_before = read_only_live.dispatcher.admissions
    before = len(_json(read_only_live, "/api/tasks")["tasks"])
    status, legacy_headers, body = _request(
        read_only_live, "/api/run", method="POST", payload={}, **kwargs
    )
    assert status == 403, (status, body[:300])
    assert expected in json.loads(body)["refused"]
    if label == "absent token":
        opted_status, headers, opted_body = _request(
            read_only_live,
            "/api/run",
            method="POST",
            payload={},
            accept="application/problem+json",
            **kwargs,
        )
        assert opted_status == status and opted_body == body
        assert headers["Content-Type"] == legacy_headers["Content-Type"]
    assert read_only_live.dispatcher.admissions == admissions_before
    assert len(_json(read_only_live, "/api/tasks")["tasks"]) == before


def test_a_refused_write_ends_its_connection_without_a_reset(
    read_only_live: LocalPortfolioWebSession,
) -> None:
    "A refused write ends its connection without a reset."
    body = json.dumps({"padding": "x" * 4096}).encode("utf-8")
    port = read_only_live.web.bound_port
    head = "\r\n".join(
        (
            "POST /api/experiments/handoff HTTP/1.1",
            f"Host: 127.0.0.1:{port}",
            f"Origin: http://127.0.0.1:{port}",
            "Content-Type: application/json",
            f"Content-Length: {len(body)}",
            "",
            "",
        )
    ).encode("ascii")
    for _ in range(5):
        with socket.create_connection(("127.0.0.1", port), timeout=10) as client:
            client.sendall(head)
            time.sleep(0.2)
            client.sendall(body)
            received = b""
            while chunk := client.recv(65536):
                received += chunk
        assert received.startswith(b"HTTP/1.1 403"), received[:200]
        assert b"session_token_absent" in received, received[-300:]


def _launch_path(live: LocalPortfolioWebSession) -> str:
    selected = urlsplit(live.launch_url)
    return selected.path + ("?" + selected.query if selected.query else "")


def test_only_the_launch_url_gives_a_browser_the_session(
    read_only_live: LocalPortfolioWebSession,
) -> None:
    "Only the launch URL gives a browser the session."
    token = read_only_live.web.application.session_token
    for path in ("/", "/workbench.html"):
        status, headers, _body = _request(read_only_live, path)
        assert status == 200 and "Set-Cookie" not in headers, path
    status, _headers, body = _request(read_only_live, "/api/session", cookie=None)
    refused = json.loads(body)
    assert status == 403 and refused["refused"] == "local_web.session_token_absent"
    assert refused["next_action"] == "REOPEN_FROM_LAUNCH_URL"
    assert token.encode() not in body
    status, _headers, body = _request(read_only_live, "/api/session", cookie="stale")
    assert status == 403 and json.loads(body)["refused"] == "local_web.session_token_invalid"
    for path in ("/launch", "/launch?key=guess", _launch_path(read_only_live) + "&key=again"):
        status, headers, body = _request(read_only_live, path)
        assert status == 403 and "Set-Cookie" not in headers, path
        assert json.loads(body)["refused"] == "local_web.launch_key_invalid"
    status, headers, _body = _request(read_only_live, _launch_path(read_only_live))
    assert status == 303 and headers["Location"] == "/workbench.html"
    assert f"{read_only_live.web.application.cookie_name}={token};" in headers["Set-Cookie"]
    assert "HttpOnly" in headers["Set-Cookie"] and "SameSite=Strict" in headers["Set-Cookie"]
    status, _headers, body = _request(read_only_live, "/api/session", cookie="valid")
    assert status == 200 and json.loads(body)["session_token"] == token


_REVIEWED: dict[str, object] = {
    "review_publication_hash": "blake3:review",
    "update_task_id": "day",
    "update_publication_hash": "blake3:positions",
    "position_basis": "CONDITIONAL_ESTIMATE",
}


@pytest.mark.proves("local_application.a_days_report_opens_in_the_workbench")
def test_a_used_link_opens_again_only_in_the_browser_already_signed_in(
    read_only_live: LocalPortfolioWebSession,
) -> None:
    """A link the Host offered signs one browser in. Pressed again it opens the page there, and
    gives nobody a session: not another browser, not a stale one, and no unknown key."""
    offer = read_only_live.web.application.workbench_link({}, {})["workbench"]
    opened = urlsplit(offer["launch_url"])
    link = f"{opened.path}?{opened.query}"
    status, headers, _body = _request(read_only_live, link, cookie=None)
    assert status == 303 and "Set-Cookie" in headers
    for cookie in (None, "stale"):
        status, headers, body = _request(read_only_live, link, cookie=cookie)
        assert status == 403 and "Set-Cookie" not in headers, cookie
        assert json.loads(body)["refused"] == "local_web.launch_key_invalid"
    status, headers, _body = _request(read_only_live, link, cookie="valid")
    assert (status, headers["Location"]) == (303, "/workbench.html")
    assert "Set-Cookie" not in headers
    status, _headers, _body = _request(read_only_live, "/launch?key=guess", cookie="valid")
    assert status == 403


@pytest.mark.proves("local_application.a_days_report_opens_in_the_workbench")
def test_a_used_link_is_still_known_once_a_first_start_has_upgraded() -> None:
    """The browser an upgrading Host signed in opens its used link again on the Host that follows
    on the same socket, and that link still gives a session to nobody else."""
    hosts = frozenset({"127.0.0.1:8123"})
    service = LocalWebService(LocalWebApplication(allowed_hosts=hosts))
    offered = urlsplit(service.application.workbench_link({}, {})["workbench"]["launch_url"])
    link, bare = f"{offered.path}?{offered.query}", {"Host": "127.0.0.1:8123"}
    first = service.application.preflight(method="GET", target=link, headers=bare)
    assert isinstance(first, AdmittedRequest) and first.issues_session

    service.serve(LocalWebApplication())

    after = service.application
    signed_in = {**bare, "Cookie": f"{after.cookie_name}={after.session_token}"}
    again = after.preflight(method="GET", target=link, headers=signed_in)
    assert isinstance(again, AdmittedRequest) and not again.issues_session
    stranger = after.preflight(method="GET", target=link, headers=bare)
    assert isinstance(stranger, LocalWebResponse) and stranger.status == 403


@pytest.mark.proves("local_application.a_days_report_opens_in_the_workbench")
@pytest.mark.parametrize(
    ("references", "ends_on_a_report"),
    [
        ([("REPORT", {"result_hash": "blake3:study"})], False),
        ([("RESEARCH_UPDATE_READBACK", {"task_id": "day"})], False),
        ([("REPORT", {"result_hash": "blake3:study"}), ("EVIDENCE_CRO_EXPORT", _REVIEWED)], True),
        ([("EVIDENCE_CRO_EXPORT", {**_REVIEWED, "review_publication_hash": None})], False),
    ],
    ids=["a study's result", "an unreviewed day", "a reviewed day", "a day with no review named"],
)
def test_only_a_completion_that_names_a_reviewed_day_ends_the_reply_on_its_report(
    references: list[tuple[str, dict[str, object]]], ends_on_a_report: bool
) -> None:
    """A closed Goal's link says that a report opens there only where its page will open one."""
    web = LocalWebApplication(
        allowed_hosts=frozenset({"127.0.0.1:4100"}),
        workbench_session=lambda who, goal: who.session == "fixture" and goal == "g",
    )
    rows = [{"reference": {"request": {"operation": o, **q}}} for o, q in references]
    closed = {"status": "COMPLETE", "goal_id": "g", "goal_hash": "blake3:g"}
    sent = RequestProvenance(vendor="codex", session="fixture")
    offer = web._offer_workbench(
        {**closed, "report": {"references": rows}}, sent, operation="GOAL_SUBMIT"
    )["workbench"]
    assert offer["launch_url"].endswith("#follow=goal%3Ag")
    assert offer["words"] == (OPEN_THE_REPORT if ends_on_a_report else OPEN_THE_WORKBENCH)
    unread = web._offer_workbench(closed, sent, operation="GOAL_SUBMIT")["workbench"]
    assert unread["words"] == OPEN_THE_WORKBENCH
    # A bundle key suppresses the offer even when the Session is otherwise eligible.
    web.route("POST", "/completed", traced=False)(lambda _query, _payload: closed)
    route = web.routes["POST", "/completed"]
    operation = {"operation": "GOAL_SUBMIT"}
    key = "1" * 32
    for query, payload in (
        ({}, {**operation, "committee_key": key}),
        ({"committee_key": [key]}, operation),
    ):
        body = json.dumps(payload).encode()
        admitted = AdmittedRequest(route, None, query, len(body), False, provenance=sent)
        assert json.loads(web.dispatch(admitted, body).body) == closed


def test_browser_session_cookies_are_port_scoped_and_restart_replaces_only_its_own():
    "behavior: shared localhost cookie jars keep concurrent Hosts independent by port."

    def application(label):
        web = LocalWebApplication()
        web.add_asset("/workbench.html", label.encode(), "text/html")

        @web.route("GET", "/api/session", session=True)
        def session(_query, _payload):
            return {"session_token": web.session_token, "label": label}

        @web.route("POST", "/api/write", mutates=True)
        def write(_query, _payload):
            return {"written_by": label}

        return web

    def open_url(opener, url):
        request = urllib.request.Request(url)
        try:
            with opener.open(request, timeout=5) as response:
                body = response.read()
                try:
                    value = json.loads(body or b"{}")
                except json.JSONDecodeError:
                    value = body.decode("utf-8", "replace")
                return (response.status, value)
        except urllib.error.HTTPError as error:
            return (error.code, json.loads(error.read() or b"{}"))

    def write_url(opener, url, token):
        origin = url.split("/api/", 1)[0]
        request = urllib.request.Request(
            url,
            data=b"{}",
            method="POST",
            headers={SESSION_HEADER: token, "Origin": origin, "Content-Type": "application/json"},
        )
        try:
            with opener.open(request, timeout=5) as response:
                return (response.status, json.loads(response.read() or b"{}"))
        except urllib.error.HTTPError as error:
            return (error.code, json.loads(error.read() or b"{}"))

    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar)
    )
    first = LocalWebService(application("first"))
    second = LocalWebService(application("second"))
    services = [first, second]
    try:
        first_url = first.start().rstrip("/")
        second_url = second.start().rstrip("/")
        first_port, second_port = (first.bound_port, second.bound_port)
        assert first_port != second_port
        for service, base in ((first, first_url), (second, second_url)):
            status, _ = open_url(opener, f"{base}/launch?key={service.application.launch_key}")
            assert status == 200
        first_cookie = session_cookie_name(first_port)
        second_cookie = session_cookie_name(second_port)
        assert first_cookie != second_cookie
        assert {cookie.name for cookie in jar} >= {first_cookie, second_cookie}
        first_status, first_session = open_url(opener, f"{first_url}/api/session")
        second_status, second_session = open_url(opener, f"{second_url}/api/session")
        first_token = first.application.session_token
        second_token = second.application.session_token
        assert first_status == second_status == 200
        assert first_session["session_token"] == first_token
        assert second_session["session_token"] == second_token
        assert write_url(opener, f"{first_url}/api/write", first_token)[0] == 200
        assert write_url(opener, f"{second_url}/api/write", second_token)[0] == 200
        status, refused = write_url(opener, f"{first_url}/api/write", second_token)
        assert status == 403 and refused["refused"] == "local_web.session_token_invalid"
        first.stop()
        replacement = LocalWebService(application("replacement"), port=first_port)
        services.append(replacement)
        replacement_url = replacement.start().rstrip("/")
        assert replacement.bound_port == first_port
        old_token = first_token
        new_token = replacement.application.session_token
        assert new_token != old_token
        status, _ = open_url(
            opener, f"{replacement_url}/launch?key={replacement.application.launch_key}"
        )
        assert status == 200
        assert open_url(opener, f"{replacement_url}/api/session")[1]["session_token"] == new_token
        old_cookie_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        old_cookie_request = urllib.request.Request(f"{replacement_url}/api/session")
        old_cookie_request.add_header("Cookie", f"{first_cookie}={old_token}")
        with pytest.raises(urllib.error.HTTPError) as error:
            old_cookie_opener.open(old_cookie_request, timeout=5)
        assert error.value.code == 403
        assert open_url(opener, f"{second_url}/api/session")[1]["session_token"] == second_token
        assert write_url(opener, f"{replacement_url}/api/write", new_token)[0] == 200
    finally:
        for service in reversed(services):
            service.stop(timeout=5)


def test_an_unknown_route_is_not_a_filesystem_path(
    read_only_live: LocalPortfolioWebSession,
) -> None:
    "No route opens a path, a store or a database, including by traversal."
    for path in (
        "/../pyproject.toml",
        "/etc/passwd",
        "/runtime/artifacts",
        "/api/../app.js%00",
        "/api/store",
    ):
        status, _headers, _body = _request(read_only_live, path)
        assert status in {403, 404}, (path, status)


@pytest.mark.parametrize("prepared_input", [None, "b" * 64])
def test_a_session_portfolio_replan_keeps_its_optional_input_choice(
    read_only_live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch, prepared_input
) -> None:
    "A session portfolio replan keeps its optional input choice."
    admissions_before = read_only_live.dispatcher.admissions
    task_rows_before = _json(read_only_live, "/api/tasks")["tasks"]
    assert read_only_live.operations is not None and read_only_live.operations.updates is not None
    owner = read_only_live.operations.updates
    original = owner.plan
    seen = []

    def plan(package_id, input_hash, observed_through):
        seen.append((package_id, input_hash, observed_through))
        return original(package_id, input_hash, observed_through)

    monkeypatch.setattr(owner, "plan", plan)
    route = _json(read_only_live, "/api/session")["routes"]["PORTFOLIO_UPDATE_PLAN"]
    payload = {
        "strategy_package_id": "synthetic-uninstalled",
        "prepared_input_hash": prepared_input,
        "observed_through": "2026-09-30",
    }
    answer = _json(read_only_live, route["path"], method=route["method"], payload=payload)
    assert answer["status"] == "REFUSED", answer
    assert seen == [("synthetic-uninstalled", prepared_input, date(2026, 9, 30))]
    for invalid in (
        {**payload, "strategy_package_id": None},
        {**payload, "observed_through": None},
        {**payload, "prepared_input_hash": 1},
        {**payload, "unknown": "value"},
    ):
        status, _headers, body = _request(
            read_only_live, route["path"], method=route["method"], payload=invalid
        )
        assert status == 400, body
        assert json.loads(body)["refused"] == "portfolio_update.plan_fields_invalid"
    assert len(seen) == 1
    assert (
        read_only_live.dispatcher is not None
        and read_only_live.dispatcher.admissions == admissions_before
    )
    assert _json(read_only_live, "/api/tasks")["tasks"] == task_rows_before


def test_run_admission_returns_before_the_work_and_the_task_progresses(
    live: LocalPortfolioWebSession, monkeypatch
) -> None:
    "The whole point of the dispatcher: an answer now, a task that moves after."
    published, allow_work, release = (threading.Event(), threading.Event(), threading.Event())
    execute = PortfolioRunCommand.execute

    def hold_after_publication(command, task_id):
        assert allow_work.wait(30), "test did not release the command to run"
        execute(command, task_id)
        published.set()
        assert release.wait(30), "test did not release the completed command"

    monkeypatch.setattr(PortfolioRunCommand, "execute", hold_after_publication)
    try:
        admitted = _json(live, "/api/run", method="POST", payload={})
        assert admitted["disposition"] == "ADMITTED"
        assert admitted["task_id"]
        assert admitted["lifecycle"] in {"QUEUED", "RUNNING"}
        assert not published.is_set(), "admission returned after the work completed"
        allow_work.set()
        assert published.wait(30)
        assert _json(live, "/api/results")["results"]
        held = _json(live, f"/api/status?task_id={admitted['task_id']}")
        assert held["lifecycle"] == "RUNNING"
        assert held["task_id"] == admitted["task_id"]
        cutoff = live.dispatcher._last_needed + 901
        monkeypatch.setattr(
            "alphalattice.interface.local_application.dispatcher.monotonic", lambda: cutoff
        )
        assert not live.dispatcher._idle_expired(900, lambda: False)
    finally:
        allow_work.set()
        release.set()
    live.dispatcher.drain_for_tests()
    final = _json(live, f"/api/status?task_id={admitted['task_id']}")
    assert final["lifecycle"] == "SUCCEEDED"
    assert final["verified_stage_count"] == final["total_stage_count"]
    assert final["worker_failure"] is None

    assert not live.dispatcher._idle_expired(900, lambda: False)


def test_an_invalid_strategy_declaration_offers_its_real_repair_route(live):
    """Invalid declarations offer a verbatim repair route before research parents are read."""
    publish_research_workspace_manifest(live.workspace, live.workspace_manifest)
    request = PortfolioResearchAgentRequest(
        operation="RESEARCH_STRATEGY_PLAN", experiment_document={}
    ).to_operation_request()
    body = live.operations._execute(request, caller="HUMAN", agent_execution=None)
    assert body["failure_code"] == "research_strategy.declaration_invalid"
    assert ["alpha_task_ids"] in body["fields"]
    assert body["next_action"] == "CORRECT_DECLARATION_AND_REPLAN"
    offer = body.get("next_requests", {}).get("controls")
    assert offer == {"operation": "RESEARCH_STRATEGY_CONTROLS"}
    parsed = PortfolioResearchAgentRequest.model_validate(offer).to_operation_request()
    controls = live.operations.execute(parsed)
    assert controls["status"] == "AVAILABLE"
    assert "alpha_task_ids" in controls["declaration_schema"]["properties"]


@pytest.mark.proves("product_host.plugin_activation_answers_share_person_authority")
@pytest.mark.parametrize("surface", ["cli", "host", "workbench"])
def test_each_answer_surface_resolves_the_same_plugin_decision(
    live, surface, capsys, monkeypatch, native_host_services
):
    """A person answers the exact question once through any existing surface."""
    from alphalattice.interface.local_application.cli import main
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
    )

    decisions = live.operations.goals.store.decisions
    fingerprint = fixture_digest("activation through the public answer surfaces")
    allowed, question = decisions.plugin_confirmation(
        "a-custom-factor", fingerprint, ("result",), attended=True
    )
    assert not allowed and question is not None
    if surface == "workbench":
        # An older workspace filed the question's fingerprint and effects without its words.
        with closing(connect(decisions.path)) as connection, connection:
            connection.execute(
                "UPDATE decision SET request = json_remove(request, '$.words') WHERE id = ?",
                (str(question.id),),
            )
    [pending] = [
        row
        for row in _json(live, "/api/decisions")["decisions"]
        if row["kind"] == "PLUGIN_ACTIVATION"
    ]
    assert pending["waits_on"] == "PERSON" and pending["detail"] == question.words
    offer = pending["next_requests"]["approve"]
    assert offer["decision_id"] == str(question.id)
    request = PortfolioResearchOperationRequest(
        operation="DECISION_ANSWER", decision_id=question.id, decision_answer="approve"
    )
    agent = live.operations.execute(request, caller="INSTALLED_AGENT")
    assert agent["status"] == "REFUSED" and agent["failure_code"] == "door.person_required"

    if surface == "cli":
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", str(uuid4()))
        command = [
            "--workspace",
            str(live.workspace),
            "--view",
            "full",
            "decision",
            "answer",
            "--decision",
            str(question.id),
            "--answer",
            "approve",
            "--person-said",
            "Yes, go ahead.",
            "--asked",
        ]
        wrong = main([*command, "May I enable network access?"], serve=lambda _: 99)
        mismatch = json.loads(capsys.readouterr().out)["data"]
        assert wrong == 2, mismatch
        assert mismatch["failure_code"] == "person_confirmation.question_words_differ"
        assert decisions.pending_plugin_activations(question.id) == (question,)
        code = main([*command, question.words], serve=lambda _: 99)
        answered = json.loads(capsys.readouterr().out)["data"]
        assert code == 0, answered
    elif surface == "host":
        answered = live.operations.execute(request)
    else:
        answered = _json(live, "/api/decisions/answer", method="POST", payload=offer)
    assert answered["status"] == "DECISION_ANSWERED" and answered["decision_id"] == str(question.id)
    if surface == "workbench":
        with closing(connect(decisions.path)) as connection:
            recorded = connection.execute(
                "SELECT answer, json_extract(request, '$.words') FROM decision WHERE id = ?",
                (str(question.id),),
            ).fetchone()
        assert recorded == ("CONFIRMED", pending["detail"])
    duplicate = _json(live, "/api/decisions/answer", method="POST", payload=offer)
    assert duplicate["status"] == "REFUSED"
    assert duplicate["failure_code"] == "door.decision_not_pending"
    assert decisions.plugin_confirmation(
        "a-custom-factor", fingerprint, ("result",), attended=True
    ) == (True, None)


def test_read_routes_and_registered_read_requests_do_not_refresh_activity(live, monkeypatch):
    from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
    from contextlib import contextmanager

    from alphalattice.control.workspace_runtime.database import open_workspace_database
    from alphalattice.control.workspace_runtime.writer_lease import WorkspaceWriterLease
    from alphalattice.foundation.data_layer import recall
    from alphalattice.foundation.data_layer.reading import LogReader
    from alphalattice.interface.local_application import dispatcher
    from alphalattice.kernel import storage

    def served() -> None:
        """Wait out the last request's serving scope, which ends after its client has the answer:
        a trim judges the Host idle only once it ends, as the resident launcher's deadline does."""
        wait_until(
            lambda _left: live.dispatcher.seconds_to_trim(120, 1800) is not None,
            timeout=20,
            what="the served request's scope to end",
        )

    served()  # the start's own last call marks its end by the clock that is moved next
    before = live.dispatcher._last_needed
    ticks = [before + 100]
    monkeypatch.setattr(dispatcher, "monotonic", lambda: ticks[0])
    assert _json(live, "/api/session")["workspace_id"] == live.workspace_manifest.workspace_id
    client.LocalResearchClient(live.workspace).request({"operation": "OPERATION_LIST"})
    assert live.dispatcher._last_needed == before
    trim = getattr(live, "trim_idle", None)
    assert callable(trim)

    lease, address = live.session.writer_lease, live.url
    store = live.workspace / "qa-resident-trim.duckdb"

    def read_store():
        with open_workspace_database(store, read_only=False) as connection:
            assert connection.execute("SELECT 1").fetchone() == (1,)

    read_store()
    opened = storage.opens()[str(store.resolve())]
    assert not trim() and lease.held  # less than two idle minutes
    read_store()
    assert storage.opens()[str(store.resolve())] == opened
    served()
    ticks[0] = before + 120
    released, finish_trim, arrived = (threading.Event() for _ in range(3))
    close, scope = WorkspaceWriterLease.close, live.web.application.request_scope

    def held_close(current):
        close(current)
        if current is lease and not released.is_set():
            released.set()
            assert finish_trim.wait(20)

    @contextmanager
    def entered_request():
        arrived.set()
        with scope():
            assert finish_trim.is_set()
            yield

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as calls:
        patch.setattr(WorkspaceWriterLease, "close", held_close)
        patch.setattr(live.web.application, "request_scope", entered_request)
        trimming = calls.submit(trim)
        try:
            assert released.wait(20) and not lease.held
            other = WorkspaceWriterLease.acquire(live.workspace)
            try:
                read_store()
                assert storage.opens()[str(store.resolve())] == opened + 1
            finally:
                other.close()
            reading = calls.submit(_json, live, "/api/session")
            assert arrived.wait(20) and not reading.done()
        finally:
            finish_trim.set()
        assert trimming.result(timeout=20)
        assert reading.result(timeout=20)["workspace_id"] == live.workspace_manifest.workspace_id
    assert live.session.writer_lease is lease and lease.held and live.url == address

    pressure_trims, read_in_transition = [], []
    floor = {"private_bytes": 7, "kinds": {"host": 7}, "unlabelled": [], "unread": []}

    def reading() -> dict:  # taken while the dispatcher still holds admission
        read_in_transition.append(live.dispatcher._handing_over)
        return floor

    with monkeypatch.context() as patch:
        patch.setattr(recall, "close", lambda: pressure_trims.append(ticks[0]))
        patch.setattr(
            "alphalattice.evidence.alternative_evidence.runtime.execution.memory_reading", reading
        )
        served()
        assert trim(memory_pressure=True) and lease.held
        assert not trim(memory_pressure=True)
        assert pressure_trims == [before + 120] and read_in_transition == [True]
        log = live.workspace / "runtime" / "execution" / "memory.jsonl"
        kept = json.loads(log.read_bytes().splitlines()[-1])
        assert (kept["boundary"], kept["private_bytes"]) == ("deep_retirement", 7)
        assert not live.dispatcher.worker_alive
        assert _json(live, "/api/session")["workspace_id"] == live.workspace_manifest.workspace_id

    live.web.application.route("POST", "/api/qa-write", mutates=True)(lambda *_: {"written": True})
    assert _json(live, "/api/qa-write", method="POST", payload={})["written"]
    assert live.dispatcher._last_needed == ticks[0]
    served()

    dispatcher = live.dispatcher
    application = live.application
    assert application is not None
    releasing = Future[None]()
    finish_release, task_arrived = threading.Event(), threading.Event()
    release_settled = threading.Event()
    close_reader, admit = LogReader.close, PortfolioRunCommand.admit

    def close_while_idle(reader):
        assert dispatcher._handing_over
        if not releasing.done():  # the Host has two readers, the agents' beside the pages'
            releasing.set_result(None)
        assert finish_release.wait(20)
        close_reader(reader)
        release_settled.set()

    def admit_after_release(command):
        assert release_settled.is_set()
        return admit(command)

    def submit_after_arrival():
        task_arrived.set()
        return dispatcher.submit(
            PortfolioRunCommand(
                application=application, spec=PortfolioResearchSpec.create(top_k=20)
            )
        )

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as calls:
        patch.setattr(LogReader, "close", close_while_idle)
        patch.setattr(PortfolioRunCommand, "admit", admit_after_release)
        trimming = calls.submit(trim, memory_pressure=True)
        try:
            done, _ = wait((releasing, trimming), timeout=20, return_when=FIRST_COMPLETED)
            assert releasing in done, "Deep trim did not release the history reader"
            releasing.result()
            submitting = calls.submit(submit_after_arrival)
            assert task_arrived.wait(20) and not submitting.done()
        finally:
            finish_release.set()
        assert trimming.result(timeout=20)
        assert submitting.result(timeout=20).disposition == "ADMITTED"
    dispatcher.drain_for_tests()

    # A due pressure trim is not lost to an incidental read (a supervision pass) it meets.
    read_held, finish_read = threading.Event(), threading.Event()

    def incidental_read():
        read_held.set()
        assert finish_read.wait(20)

    with ThreadPoolExecutor(max_workers=2) as calls:
        observing = calls.submit(dispatcher.observe_while_awake, incidental_read)
        try:
            assert read_held.wait(20)
            trimming = calls.submit(trim, memory_pressure=True)
            wait((trimming,), timeout=2)
        finally:
            finish_read.set()
        observing.result(timeout=20)
        assert trimming.result(timeout=20)

    from alphalattice.interface.local_application import cli_contract

    ticks[0] += 901

    def admission_wins():
        assert _json(live, "/api/qa-write", method="POST", payload={})["written"]
        served()  # its scope ends at this tick, never at a later one the looks below read
        ticks[0] += 901
        return False

    assert not live.dispatcher._idle_expired(900, admission_wins)

    def unreadable():
        raise OSError("synthetic owner read")

    ticks[0] += 901
    assert not live.dispatcher._idle_expired(900, unreadable)
    ticks[0] += 901
    assert not live.dispatcher._idle_expired(0, lambda: False)
    assert live.dispatcher._idle_expired(900, lambda: False)
    admitted = live.dispatcher.admissions
    live.dispatcher._begin_drain()
    status, _, raw = _request(live, "/api/qa-write", method="POST", payload={})
    refused = json.loads(raw)
    assert status == 400 and refused["status"] == "REFUSED"
    assert refused["failure_code"] == "local_application.dispatcher_closed"
    assert refused["next_action"]
    words = cli_contract.runtime_json("config/registries/messages.json")["entries"]["host.closing"][
        "words"
    ]
    assert refused["detail"] == words["en"]
    assert refused["terminal_command"] == [
        *command_prefix(),
        "--workspace",
        str(live.workspace),
        "serve",
        "--no-browser",
        "--detach",
    ]
    from alphalattice.interface.local_application.cli import main

    assert main(refused["terminal_command"][1:], serve=lambda _: 99) == 99
    from alphalattice.capabilities.domain_contracts import project_layout
    from alphalattice.interface.local_application.web import AdmittedRequest

    with monkeypatch.context() as unavailable:
        from unittest.mock import Mock

        unavailable.setattr(
            project_layout,
            "bundle_tool_command",
            Mock(side_effect=ValueError("local_client.bundle_launcher_unavailable")),
        )
        application = live.web.application
        admitted_request = AdmittedRequest(
            application.routes["POST", "/api/qa-write"],
            None,
            {},
            2,
            False,
            provenance=cli_contract.RequestProvenance(vendor="codex", session="fixture"),
        )
        response = application.dispatch(admitted_request, b"{}")
        answer = json.loads(response.body)
        assert response.status == 400
        assert answer["failure_code"] == "local_application.dispatcher_closed"
        assert "terminal_command" not in answer
    denied, _, private = _request(live, "/api/qa-write", method="POST", payload={}, token=None)
    assert denied == 403 and "terminal_command" not in json.loads(private)
    for language, locale in (("en", "en"), ("zh", "zh-CN")):
        token = cli_contract.ANSWER_LANGUAGE.set(language)
        try:
            assert cli_contract.worded(refused["detail"]) == words[locale]
        finally:
            cli_contract.ANSWER_LANGUAGE.reset(token)
    assert live.dispatcher.admissions == admitted


def test_capacity_is_the_workspaces_own_and_is_reported_truthfully(
    live: LocalPortfolioWebSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    "Capacity is the workspace's own and is reported truthfully."
    application = live.application
    dispatcher = live.dispatcher
    assert application is not None and dispatcher is not None
    write_queue_setting(
        live.workspace / "runtime", 1, chosen_by="HUMAN", chosen_at=datetime.now(UTC)
    )
    entered, release = threading.Event(), threading.Event()
    execute = PortfolioRunCommand.execute

    def hold_first(command, task_id):
        entered.set()
        assert release.wait(30), "test did not release the queued command"
        return execute(command, task_id)

    monkeypatch.setattr(PortfolioRunCommand, "execute", hold_first)
    try:
        first = dispatcher.submit(
            PortfolioRunCommand(
                application=application, spec=PortfolioResearchSpec.create(top_k=20)
            )
        )
        assert entered.wait(30), "first command did not reach the worker"
        submissions = [first] + [
            dispatcher.submit(
                PortfolioRunCommand(
                    application=application, spec=PortfolioResearchSpec.create(top_k=20 + index)
                )
            )
            for index in range(1, 4)
        ]
        dispositions = [value.disposition for value in submissions]
        assert dispositions[0] == "ADMITTED"
        assert "REFUSED_QUEUE_FULL" in dispositions, dispositions
        assert dispositions.index("REFUSED_QUEUE_FULL") <= 2, dispositions
        for value in submissions:
            if value.disposition == "REFUSED_QUEUE_FULL":
                assert value.task_id is None
                assert value.refusal_detail
            else:
                assert value.task_id is not None
                assert value.lifecycle in {"QUEUED", "RUNNING"}
        assert dispatcher.admissions == dispositions.count("ADMITTED")
    finally:
        release.set()
    dispatcher.drain_for_tests()


def test_a_full_queue_refuses_a_run_before_its_plan(
    live: LocalPortfolioWebSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    "the RUN resolved its sources, scope and caches, then learned the"
    application = live.application
    assert application is not None and live.operations is not None
    registry = live.session.task_control_registry

    def full() -> None:
        raise TaskQueueFull("task_control.queue_full: 1 Tasks wait in the queue's 1 places")

    def never(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("a full queue planned the run")

    monkeypatch.setattr(registry, "check_capacity", full)
    monkeypatch.setattr(application, "plan", never)
    answer = _agent(live, PortfolioResearchAgentRequest(operation="RUN", spec={}))
    assert answer["disposition"] == "REFUSED_QUEUE_FULL" and answer["task_id"] is None
    assert "queue_full" in str(answer["refusal_detail"])
    key = "task_control.queue_full"
    assert answer["failure_code"] == key and answer["detail"] == refusal_words(key)["detail"]
    assert "person" not in answer["detail"]
    capacity = answer["next_requests"]["capacity"]
    assert capacity == {"operation": "CPU_BUDGET_SHOW"} and continuation_problem(answer) is None
    status, headers, encoded = _request(live, "/api/run", method="POST", payload={})
    assert status == 200 and headers["Content-Type"] == "application/json; charset=utf-8"
    legacy = json.loads(encoded)
    assert legacy["failure_code"] == key
    for accept in (
        "application/json",
        "application/*, */*",
        "application/problem+json;q=0, application/json",
        'application/json;note="text, application/problem+json"',
        'application/json;note="text, application/problem+json',
        'application/problem+json;note="text\\";q=1";q=0',
        'application/json, application/problem+json;profile="urn:client:other";q=0.8',
        'application/json, Application/Problem+Json;note="text\\";q=0";q=0.8',
    ):
        default_status, default_headers, default_body = _request(
            live, "/api/run", method="POST", payload={}, accept=accept
        )
        assert default_status == status
        assert default_headers["Content-Type"] == headers["Content-Type"]
        assert default_body == encoded
    status, headers, encoded_problem = _request(
        live,
        "/api/run",
        method="POST",
        payload={},
        accept="application/json, Application/Problem+Json;q=0.8",
    )
    assert status == 429 and headers["Content-Type"] == "application/problem+json"
    error = legacy["error_info"]
    assert json.loads(encoded_problem) == {
        "type": "urn:alphalattice:problem:RESOURCE_EXHAUSTED",
        "title": "Request could not be completed",
        "status": status,
        "detail": error["message"],
        "category": "RESOURCE_EXHAUSTED",
        "reason": key,
        "field_violations": error["field_violations"],
        "next_action": legacy["next_action"],
        "next_requests": legacy["next_requests"],
        "legacy_answer": legacy,
    }

    ok_status, ok_headers, ok_body = _request(
        live, "/api/controls", accept="application/problem+json"
    )
    assert ok_status == 200 and ok_headers["Content-Type"] == "application/json; charset=utf-8"
    assert "legacy_answer" not in json.loads(ok_body)

    def transport_full(_operations: object, _request: object) -> None:
        full()

    with monkeypatch.context() as transport:
        transport.setattr(type(live.operations), "execute", transport_full)
        transport_status, _, transport_body = _request(live, "/api/controls")
        opted_status, opted_headers, opted_body = _request(
            live, "/api/controls", accept="application/problem+json"
        )
    assert transport_status == opted_status == 400
    assert opted_headers["Content-Type"] == "application/problem+json"
    transport_problem = json.loads(opted_body)
    assert transport_problem["status"] == opted_status
    assert transport_problem["category"] == "RESOURCE_EXHAUSTED"
    assert transport_problem["legacy_answer"] == json.loads(transport_body)
    shown = _agent(live, PortfolioResearchAgentRequest(**capacity))
    assert shown["status"] == "CPU_BUDGET"
    changed = _agent(
        live, PortfolioResearchAgentRequest(operation="CPU_BUDGET_SET", tasks_waiting="2")
    )
    assert changed["task_queue"]["tasks_waiting"] == 2
    assert changed["task_queue"]["chosen_by"] == "EXTERNAL_AUTOMATION"


@pytest.mark.parametrize("unexpected_error", (False, True))
def test_cancellation_is_requested_not_enacted(
    live: LocalPortfolioWebSession, monkeypatch, unexpected_error
) -> None:
    "The dispatcher forwards; the runner decides at its own stage boundary."
    from alphalattice.control.task_control.runner import TaskControlRunner

    run_next = TaskControlRunner.run_next
    cancellations = []

    def cancel_before_claim(runner, *, expected_task_id=None, expected_task_hash=None):
        status, headers, body = _request(
            live,
            "/api/cancel",
            method="POST",
            payload={"task_id": str(expected_task_id)},
            accept="application/problem+json" if unexpected_error else None,
        )
        cancellations.append((status, headers["Content-Type"], json.loads(body)))
        if unexpected_error:
            raise ValueError("unrelated_worker_defect")
        return run_next(
            runner, expected_task_id=expected_task_id, expected_task_hash=expected_task_hash
        )

    monkeypatch.setattr(TaskControlRunner, "run_next", cancel_before_claim)
    admitted = _json(live, "/api/run", method="POST", payload={})
    live.dispatcher.drain_for_tests()
    assert len(cancellations) == 1
    status, content_type, cancelled = cancellations[0]
    assert status == 200 and content_type == "application/json; charset=utf-8"
    assert cancelled["cancel_requested"] is True and cancelled["task_id"] == admitted["task_id"]
    status, headers, encoded = _request(
        live, f"/api/status?task_id={admitted['task_id']}", accept="application/problem+json"
    )
    assert status == 200 and headers["Content-Type"] == "application/json; charset=utf-8"
    final = json.loads(encoded)
    assert final["lifecycle"] == "CANCELLED"
    assert final["worker_failure"] == (
        "ValueError: unrelated_worker_defect" if unexpected_error else None
    )
    if unexpected_error:
        assert live.operations is not None
        failure = "storage.managed_capacity_exceeded"
        projection = {
            **final,
            "lifecycle": "BLOCKED",
            "status": "REFUSED",
            "failure_code": failure,
            "latest_failure_code": failure,
        }

        def blocked(
            _operations: object, task_id: UUID, *, wait_seconds=None, awaited_request=None
        ) -> dict[str, Any]:
            assert str(task_id) == admitted["task_id"] and wait_seconds is None
            return projection

        monkeypatch.setattr(type(live.operations), "status", blocked)
        status, headers, encoded = _request(
            live, f"/api/status?task_id={admitted['task_id']}", accept="application/problem+json"
        )
        assert status == 200 and headers["Content-Type"] == "application/json; charset=utf-8"
        stopped = json.loads(encoded)
        assert stopped["lifecycle"] == "BLOCKED" and stopped["failure_code"] == failure


@pytest.mark.parametrize("failure", ["socket", "upgrade-verify", "upgrade-backup", "timer-start"])
def test_a_failed_start_leaves_no_lease_worker_or_socket(
    tmp_path: Path, failure: str, monkeypatch
) -> None:
    """A stopped upgrade never serves; a completed one is reused after a later bind failure. A
    start that fails before its timer starts (an upgrade), after (the socket) or as the system
    refuses the timer's thread leaves no thread, and a stop called twice answers as the first."""
    from alphalattice.foundation.data_layer import history_runtime

    # An experience render runs only once the failed start's check has run, as a slow one on a
    # loaded runner would: a start that fails must have started none.
    checked, rendered, render = (
        threading.Event(),
        threading.Event(),
        history_runtime.render_experiences,
    )

    def render_late() -> list[str]:
        checked.wait(30)
        made = render()
        rendered.set()
        return made

    monkeypatch.setattr(history_runtime, "render_experiences", render_late)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    blocker = socket.socket()
    blocker.bind(("127.0.0.1", 0))
    blocker.listen(1)
    taken = int(blocker.getsockname()[1])
    root = tmp_path / "data"
    create_data_root(root)
    checks = {"backup": failure != "upgrade-backup", "verify": failure != "upgrade-verify"}
    steps: list[str] = []
    log = HostLog.open(root)
    upgrade = UpgradeRunner(
        root,
        log,
        (workspace,),
        (Family("fixture", lambda _: steps.append("step"), lambda _: checks["verify"]),),
        lambda root, workspaces, recorded: (
            {"fixture": "verified backup"} if checks["backup"] else {}
        ),
    )
    # The threads themselves, not their names: one an earlier test left running is not this one's.
    before = set(threading.enumerate())
    session = LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=_manifest("qa-failed-start"),
        resolver=_Resolver(_resolved()),
        port=taken,
        upgrade=upgrade,
    )
    if failure == "timer-start":  # the system refuses the timer's thread at its first arming

        class Refused(threading.Thread):
            def start(self) -> None:
                raise RuntimeError("can't start new thread")

        monkeypatch.setattr("alphalattice.kernel.execution.timers.Thread", Refused)
    try:
        expected = {"socket": OSError, "timer-start": RuntimeError}.get(failure, DataError)
        with pytest.raises(
            expected,
            match=r"[Aa]ddress|socket|port|Upgrade family|pre-upgrade backup|can't start new",
        ):
            session.start()
        monkeypatch.setattr("alphalattice.kernel.execution.timers.Thread", threading.Thread)
        assert session.session is None
        assert session.dispatcher is None
        assert session.web is None
        # A Host a wider fixture serves may share this process's log, whose batch timer is its own.
        assert {thread.name for thread in set(threading.enumerate()) - before} <= {COMMIT_TIMER}
        session.stop()
        session.stop()
        checked.set()
        assert steps == ([] if failure == "upgrade-backup" else ["step"])
        checks.update(backup=True, verify=True)
        second = LocalPortfolioWebSession(
            workspace=workspace,
            workspace_manifest=_manifest("qa-failed-start"),
            resolver=_Resolver(_resolved()),
            upgrade=upgrade,
        )
        second.start()
        try:
            # the start that serves renders what earlier Hosts left awaiting their experience
            assert rendered.wait(20)
            assert _json(second, "/api/session")["workspace_id"] == "qa-failed-start"
            assert steps == (["step", "step"] if failure == "upgrade-verify" else ["step"])
        finally:
            second.stop()
        second.stop()
        assert "timers" not in {thread.name for thread in set(threading.enumerate()) - before}
    finally:
        checked.set()
        blocker.close()
        log.close()


@pytest.mark.parametrize("held", ["handler", "source"])
def test_shutdown_joins_a_slow_authenticated_handler(
    live: LocalPortfolioWebSession, monkeypatch, held: str
) -> None:
    """The Host waits for a live request and can refuse a RUN still reading its sources."""
    entered, release = threading.Event(), threading.Event()
    order: list[str] = []
    answers: list[tuple[int, dict[str, str], bytes]] = []

    def slow_handler(_query: object, _payload: object) -> object:
        entered.set()
        assert release.wait(10)
        order.append("handler")
        return {"slow": True}

    def call():
        if held == "handler":
            answers.append(_request(live, "/api/qa-slow"))
        else:
            answers.append(_request(live, "/api/run", method="POST", payload={"spec": {}}))

    def stop() -> None:
        live.stop()
        order.append("stop")

    live.web.application.route("GET", "/api/qa-slow")(slow_handler)
    if held == "source":
        from alphalattice.capabilities.domain_contracts import source_identity
        from alphalattice.control.product_host.composition import portfolio_operations_plans

        source_package = Path(source_identity.__file__).resolve().parents[2]
        source_version = source_identity.FileDigestTrust.version
        reading_source = False

        def watch_source_admission(check):
            entered_scope = False

            def mark_source_read():
                nonlocal entered_scope, reading_source
                check()
                reading_source = entered_scope
                entered_scope = True

            # The RUN reads as its Host process's first read would: a process holds the role it
            # read first, so after an earlier test in this worker it would read no source.
            stack = ExitStack()
            stack.enter_context(source_identity.source_read_admission(mark_source_read))
            stack.enter_context(source_identity.observe_source_closures(lambda _closure: None))
            return stack

        def finish_one_source_read(path):
            facts = source_version(path)
            if (
                reading_source
                and threading.current_thread().name == "local-web-request"
                and facts[0]
                and path.suffix == ".py"
                and path.is_relative_to(source_package)
            ):
                if entered.is_set():
                    raise ValueError("qa.source_read_continued")
                entered.set()
                assert release.wait(10)
            return facts

        monkeypatch.setattr(
            portfolio_operations_plans, "source_read_admission", watch_source_admission
        )
        monkeypatch.setattr(
            source_identity.FileDigestTrust, "version", staticmethod(finish_one_source_read)
        )

    dispatcher = live.dispatcher
    before = dispatcher.admissions
    caller = threading.Thread(target=call, daemon=True)
    stopper = threading.Thread(target=stop, daemon=True)
    caller.start()
    try:
        assert entered.wait(10)
        dispatcher._begin_drain()
        stopper.start()
        stopper.join(0.1)
        assert stopper.is_alive() and live.session is not None
    finally:
        release.set()
        caller.join(15)
        if stopper.ident is not None:
            stopper.join(15)
    assert not caller.is_alive() and not stopper.is_alive()
    status, _, raw = answers[0]
    if held == "source":
        answer = json.loads(raw)
        assert answer.get("failure_code") == "local_application.dispatcher_closed", answer
        assert status == 400 and answer["status"] == "REFUSED"
        assert dispatcher.admissions == before
        assert order == ["stop"]
    else:
        assert status == 200
        assert order == ["handler", "stop"]
    assert live.web is None
    assert live.session is None


@pytest.mark.proves("product_host.host_stop_keeps_finishing_visible")
@pytest.mark.parametrize(
    "path",
    [
        "command",
        "held",
        "host_stop",
    ],
)
def test_a_bounded_stop_will_not_release_the_lease_while_a_command_runs(
    tmp_path, monkeypatch, path
):
    "The old bounded join returned with the worker alive. Now it refuses to."
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    options = {"workspace": workspace, "workspace_manifest": _manifest("qa-bounded")}
    session = LocalPortfolioWebSession(**options, resolver=_Resolver(_resolved()))
    host_stopping = threading.Event()
    session.stop_requested = host_stopping.is_set
    if path == "host_stop":
        write_queue_setting(
            workspace / "runtime",
            1,
            chosen_by="HUMAN",
            chosen_at=datetime.now(UTC),
            field="tasks_running",
        )
    session.start()
    running, release = threading.Event(), threading.Event()
    executed = threading.Event()
    queued_called = threading.Event()
    stop_errors: list[BaseException] = []

    def stopping() -> None:  # the default stop, its refusal kept for the assertion
        try:
            session.stop()
        except BaseException as error:
            stop_errors.append(error)

    stopper = threading.Thread(target=stopping, daemon=True)

    class _SlowCommand:
        command_kind = "qa_slow_command"

        def admit(self) -> CommandAdmission:
            return CommandAdmission(task_id=uuid4(), lifecycle="QUEUED")

        def execute(self, task_id: UUID) -> None:
            del task_id
            executed.set()
            running.set()
            release.wait(timeout=60.0)

    try:
        if path == "held":
            owner = session.operations.automation
            owner.hold(session.clock(), lambda: _SlowCommand().execute(uuid4()))
        else:
            active_task = session.dispatcher.submit(_SlowCommand()).task_id
        assert running.wait(timeout=20.0)
        if path == "host_stop":

            class Queued(_SlowCommand):
                def execute(self, task_id: UUID) -> None:
                    queued_called.set()

            waiting = session.dispatcher.submit(Queued())
            assert waiting.task_id != active_task
            host_stopping.set()
            session.dispatcher._begin_drain()
        cutoff = session.dispatcher._last_needed + 901
        monkeypatch.setattr(
            "alphalattice.interface.local_application.dispatcher.monotonic", lambda: cutoff
        )
        assert not session.dispatcher._idle_expired(900, lambda: False)
        with pytest.raises(LocalWebSessionError):
            session.stop(timeout=0.05)
        assert session.session is not None
        assert session.dispatcher is not None
        if path == "host_stop":
            try:
                status = _json(session, "/api/session")
            except (OSError, ValueError):
                status = {}
            assert status.get("workspace_id") == "qa-bounded"
            assert session.dispatcher.finishing() == [str(active_task)]
        if path == "command":
            assert session.dispatcher.worker_alive
        contender = LocalPortfolioWebSession(**options, resolver=_Resolver(_resolved()))
        with pytest.raises(RuntimeError, match="writer_already_owned"):
            contender.start()
        # The owner whose close joins the held writer: the automation's for a held update, the
        # dispatcher's for a running command (local_web_session._teardown).
        holder = session.operations._automation if path == "held" else session.dispatcher
        joining, close = threading.Event(), holder.close

        def joined_close(*args, **kwargs):
            if threading.current_thread() is stopper:
                joining.set()  # the stop is at the join that holds the writer
            return close(*args, **kwargs)

        monkeypatch.setattr(holder, "close", joined_close)
        stopper.start()
        assert joining.wait(timeout=30.0), "the default stop never reached the writer's join"
        release.set()  # the command ends: the join it held returns and the stop finishes
        stopper.join(timeout=30.0)
        assert not stopper.is_alive() and stop_errors == []
        assert executed.is_set()
        if path == "host_stop":
            assert not queued_called.is_set()
        session.stop()
        assert session.session is None
    finally:
        release.set()
        with suppress(Exception):
            session.stop()
        if stopper.ident is not None:
            stopper.join(timeout=30.0)
    successor = LocalPortfolioWebSession(**options, resolver=_Resolver(_resolved()))
    successor.start()
    try:
        assert _json(successor, "/api/session")["workspace_id"] == "qa-bounded"
    finally:
        successor.stop()


def test_shutdown_drains_current_request_without_admitting_keepalive_followups():
    from alphalattice.interface.local_application.web import LocalWebApplication, LocalWebService

    app = LocalWebApplication()
    entered, release = (threading.Event(), threading.Event())
    calls = []

    @app.route("GET", "/api/session")
    def read(_query, _body):
        calls.append("read")
        entered.set()
        assert release.wait(5)
        return {"status": "READ"}

    service = LocalWebService(app)
    service.start()
    connection = HTTPConnection("127.0.0.1", service.bound_port, timeout=3)
    headers = {"Cookie": f"{app.cookie_name}={app.session_token}"}
    try:
        connection.request("GET", "/api/session", headers=headers)
        assert entered.wait(3)
        assert not service.stop(timeout=0.05)
        release.set()
        response = connection.getresponse()
        assert response.status == 200
        response.read()
        with pytest.raises((OSError, HTTPException)):
            connection.request("GET", "/api/session", headers=headers)
            connection.getresponse().read()
        assert calls == ["read"]
    finally:
        release.set()
        connection.close()
        assert service.stop(timeout=5)


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(BrokenPipeError, id="BrokenPipeError"),
        pytest.param(ConnectionResetError, id="ConnectionResetError"),
        pytest.param(ConnectionAbortedError, id="ConnectionAbortedError"),
    ],
)
def test_disconnected_response_closes_transport_without_retrying_or_masking_application_errors(
    failure, monkeypatch
):
    from alphalattice.interface.local_application.web import (
        AdmittedRequest,
        LocalWebApplication,
        LocalWebResponse,
        _Handler,
    )

    application = LocalWebApplication()
    response = LocalWebResponse(200, b"committed result", "application/json")
    admitted = AdmittedRequest(None, None, {}, 0, False)
    calls = []
    monkeypatch.setattr(application, "preflight", lambda **_: admitted)

    def dispatch(*_args):
        calls.append("dispatch")
        return response

    monkeypatch.setattr(application, "dispatch", dispatch)
    handler = object.__new__(_Handler)
    handler.server = SimpleNamespace(application=application, stopping=threading.Event())
    handler.close_connection = False
    handler.path, handler.headers, handler.rfile = ("/", HTTPMessage(), BytesIO())
    handler.send_response = lambda *_: None
    handler.send_header = lambda *_: None
    handler.end_headers = lambda: None

    def disconnected(_body):
        calls.append("write")
        raise failure("closed transport")

    handler.wfile = SimpleNamespace(write=disconnected)
    handler._serve("GET")
    assert calls == ["dispatch", "write"] and handler.close_connection
    monkeypatch.setattr(
        application, "dispatch", lambda *_: (_ for _ in ()).throw(ValueError("owner failure"))
    )
    with pytest.raises(ValueError, match="owner failure"):
        handler._serve("GET")


def _handcrafted(session: LocalPortfolioWebSession, *, token: str, length: str) -> bytes:
    port = session.web.bound_port
    lines = (
        "POST /api/run HTTP/1.1",
        f"Host: 127.0.0.1:{port}",
        f"Origin: http://127.0.0.1:{port}",
        "Content-Type: application/json",
        f"{SESSION_HEADER}: {token}",
        f"Cookie: {SESSION_COOKIE}={token}",
        f"Content-Length: {length}",
        "",
        "",
    )
    return "\r\n".join(lines).encode("ascii")


def test_an_oversized_body_is_refused_before_it_is_read(
    read_only_live: LocalPortfolioWebSession,
) -> None:
    "The bound is checked against the declared length, not the bytes received."
    task_rows_before = _json(read_only_live, "/api/tasks")["tasks"]
    token = read_only_live.web.application.session_token
    started = time.perf_counter()
    status, payload = _raw(
        read_only_live, _handcrafted(read_only_live, token=token, length=str(200 * 1024 * 1024))
    )
    elapsed = time.perf_counter() - started
    assert status == 413, payload[:300]
    assert b"local_web.body_too_large" in payload
    assert b"Connection: close" in payload
    assert elapsed < 4.0
    assert _json(read_only_live, "/api/tasks")["tasks"] == task_rows_before


def test_an_unauthorised_oversized_request_does_no_application_work(
    read_only_live: LocalPortfolioWebSession,
) -> None:
    "Refused on authorisation -- before the length, the body and the handler."
    task_rows_before = _json(read_only_live, "/api/tasks")["tasks"]
    result_rows_before = _json(read_only_live, "/api/results")["results"]
    application = read_only_live.web.application
    served_before = application.served
    status, payload = _raw(
        read_only_live, _handcrafted(read_only_live, token="not-the-token", length="104857600")
    )
    assert status == 403, payload[:300]
    assert b"local_web.session_token_invalid" in payload
    assert b"Connection: close" in payload
    assert _json(read_only_live, "/api/tasks")["tasks"] == task_rows_before
    assert _json(read_only_live, "/api/results")["results"] == result_rows_before
    assert application.served == served_before + 2
    deadline = time.monotonic() + 10.0
    while read_only_live.web.live_request_threads() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert read_only_live.web.live_request_threads() == ()


@pytest.mark.parametrize("declared", ["-5", "abc", "12 34", "1.5"])
def test_a_malformed_content_length_is_refused_with_a_stable_reason(
    read_only_live: LocalPortfolioWebSession, declared: str
) -> None:
    "Negative, fractional and non-numeric all fail the same named way."
    task_rows_before = _json(read_only_live, "/api/tasks")["tasks"]
    token = read_only_live.web.application.session_token
    status, payload = _raw(
        read_only_live, _handcrafted(read_only_live, token=token, length=declared)
    )
    assert status == 400, payload[:300]
    assert b"local_web.content_length_invalid" in payload
    assert _json(read_only_live, "/api/tasks")["tasks"] == task_rows_before


@pytest.mark.parametrize("phase", ("WORK", "CANCEL"))
def test_local_web_reopens_after_forced_process_death(tmp_path: Path, phase: str) -> None:
    from tests.portfolio_strategy_lab.process_death import forced_process

    key = uuid4().hex
    # Carrying the child's tasks looks up the folder in the worker's longer-lived log.
    workspace = tmp_path / f"work-{key[:12]}"
    publish_research_workspace_manifest(workspace, _manifest(f"qa-hard-stop-{key}"))
    with forced_process(workspace, __name__, phase) as interrupted:
        pass
    manifest = read_research_workspace_manifest(workspace)
    if phase == "WORK":  # a stop during start resumes nothing, and its stop removes the connection
        early = LocalPortfolioWebSession(
            workspace=workspace,
            workspace_manifest=manifest,
            resolver=_Resolver(_resolved()),
        )
        early.stop_requested = lambda: True
        early.start()
        published = early.client_connection
        assert early.resumed_task_ids == () and published is not None
        assert published.path(Path(published.workspace)).exists()  # published early: the fence
        early.stop()
        assert not published.path(Path(published.workspace)).exists()
    resolver = _Resolver(_resolved())
    service = LocalPortfolioWebSession(
        workspace=workspace, workspace_manifest=manifest, resolver=resolver
    )
    service.start()
    try:
        service.dispatcher.drain_for_tests()
        task_id = interrupted["task_id"]
        listed = _json(service, "/api/tasks")["tasks"]
        assert len(listed) == 1
        assert listed[0]["lifecycle"] == ("CANCELLED" if phase == "CANCEL" else "SUCCEEDED")
        status = _json(service, f"/api/status?task_id={task_id}")
        task = service.session.task_control_registry.task(UUID(task_id))
        assert task.input.input_hash == interrupted["input_hash"]
        assert len(service.session.task_control_registry.tasks()) == 1
        results = _json(service, "/api/results")["results"]
        if phase == "CANCEL":
            assert status["lifecycle"] == "CANCELLED" and results == []
            assert service.resumed_task_ids == () and resolver.numerical_calls == 0
        else:
            assert service.resumed_task_ids == (UUID(task_id),)
            assert status["lifecycle"] == "SUCCEEDED" and len(results) == 1
            result_hash = results[0]["result_hash"]
            assert _json(service, f"/api/report?result_hash={result_hash}")
            assert _json(service, f"/api/export?result_hash={result_hash}")
            if phase == "RESULT_PUBLISHED":
                assert result_hash == interrupted["result_hash"] and resolver.numerical_calls == 0
    finally:
        service.stop()


def test_process_cleanup_does_not_adopt_children_of_reused_parent_ids() -> None:
    from tests.portfolio_strategy_lab.process_death import _creation_filtered_tree

    parents = {20: 10, 30: 20, 40: 30, 50: 20}
    births = {10: 100, 20: 101, 30: 50, 40: 105, 50: 102}
    assert _creation_filtered_tree(10, parents, births.get) == (10, 20, 50)
    births[20] = 90
    assert _creation_filtered_tree(10, parents, births.get) == (10,)


def test_export_round_trips_from_workspace_id_and_a_spec_path(
    completed_host: LocalPortfolioWebSession, tmp_path: Path
) -> None:
    "The manifest is enough to ask the same question again, and nothing more."
    result_hash = _run_to_completion(completed_host)
    manifest = _json(completed_host, f"/api/export?result_hash={result_hash}")
    assert manifest["workspace_id"] == completed_host.workspace_manifest.workspace_id
    assert manifest["result_hash"] == result_hash
    assert manifest["command"] == join(
        ["alphalattice", "--workspace", "<dir>", "strategy-book", "run", "--file", "<spec.json>"],
        shell(),
    )
    for banned in ("--root", "--result", "--report-hash", "--program-hash"):
        assert banned not in manifest["command"], banned
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(manifest["spec"]), encoding="utf-8")
    reloaded = json.loads(spec_path.read_text(encoding="utf-8"))
    replayed = _json(completed_host, "/api/plan", method="POST", payload={"spec": reloaded})
    assert replayed["spec_hash"] == manifest["spec_hash"]
    assert replayed["exact_cache_hit"] is True
    assert replayed["cached_result_hash"] == result_hash


def test_export_describes_the_result_not_whatever_is_in_the_form(
    completed_host: LocalPortfolioWebSession,
) -> None:
    "A later plan must not change what an earlier result exports."
    result_hash = _run_to_completion(completed_host)
    exported = _json(completed_host, f"/api/export?result_hash={result_hash}")
    moved_on = _json(completed_host, "/api/plan", method="POST", payload={"spec": {"top_k": 22}})
    assert moved_on["spec_hash"] != exported["spec_hash"]
    again = _json(completed_host, f"/api/export?result_hash={result_hash}")
    assert again["spec_hash"] == exported["spec_hash"]
    assert again["spec"] == exported["spec"]
    assert again["result_hash"] == result_hash
    assert again["spec"]["top_k"] != 22


def test_an_unfrozen_candidate_reports_not_frozen(read_only_live: LocalPortfolioWebSession) -> None:
    candidate_hash = fixture_digest("unfrozen candidate")
    status = _json(read_only_live, f"/api/finalization?candidate_hash={candidate_hash}")
    assert status["disposition"] == "NOT_FROZEN"
    assert status["candidate"] is None


def test_development_replay_copy_makes_no_forward_claim(
    completed_host: LocalPortfolioWebSession,
) -> None:
    """No `current holdings`, no `intended trades`, anywhere a user reads, and no `today` but the
    name of the Workbench's page, which holds no day of a replay."""
    result_hash = _run_to_completion(completed_host)
    claims = ("current holdings", "intended trade", "will trade", "recommended trade")
    session = _json(completed_host, "/api/session")
    assert session["execution_mode"] == "DEVELOPMENT_REPLAY"
    for path, barred in (
        ("/", ("today", *claims)),
        ("/workbench.js", claims),
        (f"/report?result_hash={result_hash}", ("today", *claims)),
    ):
        lowered = _request(completed_host, path)[2].decode("utf-8").lower()
        for claim in barred:
            assert claim not in lowered, (path, claim)
    assert _json(completed_host, "/api/workbench/today") == {"status": "NO_BOOK", "date": None}


def test_compare_names_differences_without_selecting(live: LocalPortfolioWebSession) -> None:
    first = _run_to_completion(live)
    admitted = _json(
        live,
        "/api/run",
        method="POST",
        payload={"spec": {**_default_spec_document(live), "cost_bps_per_side": "10"}},
    )
    assert admitted["disposition"] == "ADMITTED"
    live.dispatcher.drain_for_tests()
    results = [item["result_hash"] for item in _json(live, "/api/results")["results"]]
    second = next(value for value in results if value != first)
    body = _json(live, f"/api/compare?left={first}&right={second}")
    assert body == _agent(
        live,
        PortfolioResearchAgentRequest(
            operation="COMPARE", left_result_hash=first, right_result_hash=second
        ),
    )
    assert body["disposition"] == "DECLARED_PATH_COMPARISON_NO_SELECTION"
    assert "cost_bps_per_side" in body["differing_controls"]
    assert body["shares_execution_ledger"] is True
    assert [dimension["dimension"] for dimension in body["dimensions"]] == [
        "HOLDINGS",
        "CONCENTRATION",
        "COST",
        "TURNOVER",
        "PERFORMANCE",
        "RISK",
        "LIMITATIONS",
    ]
    by_dimension = {item["dimension"]: item["metrics"] for item in body["dimensions"]}
    assert {item["label"] for item in by_dimension["HOLDINGS"]} >= {
        "Names held",
        "Absolute weight change",
    }
    assert {item["label"] for item in by_dimension["CONCENTRATION"]} >= {"Effective N"}
    assert {item["label"] for item in by_dimension["COST"]} >= {"Cost per side"}
    assert {item["label"] for item in by_dimension["TURNOVER"]} >= {"Mean one-way turnover"}
    assert {item["label"] for item in by_dimension["PERFORMANCE"]} >= {"Cumulative net wealth"}
    assert {item["label"] for item in by_dimension["RISK"]} >= {"Predicted volatility"}
    assert {item["label"] for item in by_dimension["LIMITATIONS"]} == {"Declared limitations"}
    encoded = json.dumps(body).lower()
    for word in ("winner", "ranked", "preferred", "recommend", "better", "score_rank"):
        assert word not in encoded, word
    assert body["kind"] == "INSTALLED_RESULT_COMPARISON"
    assert set(body) == {
        "kind",
        "disposition",
        "shares_execution_ledger",
        "differing_controls",
        "left",
        "right",
        "dimensions",
    }


def test_plan_leads_with_strategy_work_limits_and_lawful_actions(
    live: LocalPortfolioWebSession,
) -> None:
    plan = _json(live, "/api/plan", method="POST", payload={})
    assert plan["strategy"]["strategy_package_id"] == plan["strategy_package_id"]
    assert plan["strategy"]["package_hash"] == plan["strategy_package_hash"]
    assert plan["available_interval"] == {
        "start": plan["coverage"]["common_watermark_start"],
        "end": plan["coverage"]["common_watermark_end"],
        "sessions": plan["coverage"]["common_session_count"],
        "selected_start": plan["coverage"]["common_watermark_start"],
        "selected_end": plan["coverage"]["common_watermark_end"],
    }
    assert plan["cache"]["state"] == "FULL_NUMERICAL_MISS"
    assert plan["estimated_work"]["basis"] == "UPPER_BOUND_OVER_CANDIDATE_SUPPORT"
    assert plan["estimated_work"]["optimizer_calls"] == 0
    assert plan["limitations"]["capacity"] == "NOT_MODELED"
    assert plan["limitations"]["refused_capability_count"] == len(live.service.controls.refusals)
    assert plan["next_lawful_actions"][0] == "ADMIT_DECLARED_PATH_RUN"
    assert {control["control_id"] for control in plan["available_controls"]} == {
        control.control_id for control in live.service.controls.controls
    }
    exit_rank = next(
        control for control in plan["available_controls"] if control["control_id"] == "exit_rank"
    )
    assert exit_rank["min"] == str(PortfolioResearchSpec.default().top_k)
    assert exit_rank["max"]


def _default_spec_document(live: LocalPortfolioWebSession) -> dict[str, Any]:
    manifest_spec = PortfolioResearchSpec.default()
    return {
        "top_k": manifest_spec.top_k,
        "tranches": manifest_spec.tranches,
        "exit_rank": manifest_spec.exit_rank,
        "weight_rule": manifest_spec.weight_rule,
        "cost_bps_per_side": str(manifest_spec.cost.cost_bps_per_side),
        "secondary_benchmark_view": manifest_spec.secondary_benchmark_view,
        "report_unit": manifest_spec.report_unit,
        "study_start": None,
        "study_end": None,
    }


@pytest.mark.proves("local_application.workspace_reads_require_session")
def test_sessions_are_required_for_posted_reads_and_upgrade_progress() -> None:
    """A posted read and a withheld upgrade answer need the same credential as a GET."""
    application = LocalWebApplication(
        allowed_hosts=frozenset({"127.0.0.1:8123"}),
        external_workspace_id="workspace",
        withheld=lambda: {"failure_code": "upgrade.in_progress"},
    )
    application.route("POST", "/lookup")(lambda _query, _payload: {"found": True})
    bare = {"Host": "127.0.0.1:8123"}
    browser = {**bare, "Cookie": f"{application.cookie_name}={application.session_token}"}
    client = {
        **bare,
        WORKSPACE_HEADER: "workspace",
        INSTANCE_HEADER: application.external_instance,
        CLIENT_HEADER: application.external_token,
    }
    for headers in (bare, {**client, CLIENT_HEADER: "wrong-é"}):
        for method, path in (("POST", "/lookup"), ("GET", "/upgrade-progress")):
            response = application.preflight(method=method, target=path, headers=headers)
            assert isinstance(response, LocalWebResponse) and response.status == 403
    for headers in (browser, client):
        request = application.preflight(method="POST", target="/lookup", headers=headers)
        assert isinstance(request, AdmittedRequest)
        progress = application.preflight(method="GET", target="/upgrade-progress", headers=headers)
        assert isinstance(progress, LocalWebResponse) and progress.status == 503


@pytest.mark.proves("local_application.workspace_reads_require_session")
def test_every_registered_workspace_route_requires_its_session(
    read_only_live: LocalPortfolioWebSession,
) -> None:
    """Every registered route refuses missing or wrong credentials while the shell opens."""
    application = read_only_live.web.application
    host = next(name for name in application.allowed_hosts if name.startswith("127.0.0.1"))
    bare = {"Host": host}
    assert application.external_workspace_id is not None
    client = {
        **bare,
        WORKSPACE_HEADER: application.external_workspace_id,
        INSTANCE_HEADER: application.external_instance,
        CLIENT_HEADER: application.external_token,
    }
    wrong_cookie = {
        **bare,
        "Cookie": f"{application.cookie_name}=wrong",
        SESSION_HEADER: "wrong",
        "Origin": f"http://{host}",
        "Content-Type": "application/json",
    }
    wrong_client = {**client, CLIENT_HEADER: "wrong"}
    shell = {path for _method, path in application.routes if path in application.assets}
    assert shell == {"/", "/workbench.html"}
    for method, path in application.routes:
        for headers in () if path in shell else (bare, wrong_cookie, wrong_client):
            answer = application.preflight(method=method, target=path, headers=headers)
            assert isinstance(answer, LocalWebResponse) and answer.status == 403, (method, path)

    for path in application.assets:
        for headers in (bare, wrong_cookie):
            asset = application.preflight(method="GET", target=path, headers=headers)
            assert isinstance(asset, AdmittedRequest) and not asset.issues_session, path
    for headers in (bare, wrong_cookie):
        live = application.preflight(method="GET", target="/api/liveness", headers=headers)
        assert isinstance(live, LocalWebResponse) and live.status == 200
        assert json.loads(live.body) == {
            "status": "HOST_HERE",
            "instance": application.external_instance,
        }

    launch = application.preflight(method="GET", target=LAUNCH_PATH, headers=bare)
    assert isinstance(launch, LocalWebResponse) and launch.status == 403
    assert json.loads(launch.body)["refused"] == "local_web.launch_key_invalid"
    offered = application.preflight(method="GET", target=_launch_path(read_only_live), headers=bare)
    assert isinstance(offered, AdmittedRequest) and offered.issues_session
    absent = application.preflight(method="GET", target="/api/results", headers=bare)
    assert isinstance(absent, LocalWebResponse)
    assert json.loads(absent.body)["failure_code"] == "local_web.session_token_absent"
    assert json.loads(absent.body)["next_action"] == REOPEN_FROM_LAUNCH_URL
    client_read = application.preflight(
        method="GET", target="/api/activity/external", headers=client
    )
    assert isinstance(client_read, AdmittedRequest)
    browser = application.preflight(method="GET", target="/api/session", headers=client)
    assert isinstance(browser, LocalWebResponse) and browser.status == 403


@pytest.mark.proves("local_application.workspace_reads_require_session")
def test_a_stranger_gets_the_shell_and_no_word_of_the_workspace(tmp_path: Path) -> None:
    """Over HTTP, no answer to a reader without a credential says that this workspace is a trial,
    and no asset does to anyone, since a cache may keep it for the next reader."""
    workspace = tmp_path / "trial"
    initialize_research_workspace(workspace, purpose="TRYOUT")
    application = LocalWebApplication(external_workspace_id="workspace", workspace_purpose="TRYOUT")
    workbench_assets.serve_assets(application, workbench_assets.ROOT, workspace=workspace)
    application.route("GET", "/api/read")(lambda _query, _payload: {"read": True})
    service = LocalWebService(application)
    service.start()
    client = {
        WORKSPACE_HEADER: "workspace",
        INSTANCE_HEADER: application.external_instance,
        CLIENT_HEADER: application.external_token,
    }
    browser = {"Cookie": f"{application.cookie_name}={application.session_token}"}
    wrong = {"Cookie": f"{application.cookie_name}=wrong", CLIENT_HEADER: "wrong"}

    def get(path: str, headers: dict[str, str]) -> tuple[int, str | None, str]:
        with closing(HTTPConnection("127.0.0.1", service.bound_port, timeout=3)) as connection:
            connection.request("GET", path, headers=headers)
            answer = connection.getresponse()
            purpose = answer.getheader(WORKSPACE_PURPOSE_HEADER)
            return answer.status, purpose, answer.read().decode("utf-8", "replace")

    pages = ("/", "/workbench.html")
    others = {"/workbench.css": 200, "/api/liveness": 200, "/api/read": 403, LAUNCH_PATH: 403}
    try:
        for headers in ({}, wrong):
            for path, expected in {**dict.fromkeys(pages, 200), **others, "/absent": 404}.items():
                status, purpose, body = get(path, headers)
                assert (status, purpose) == (expected, None), path
                assert TRYOUT_LABEL not in body, path
        for path in pages:
            status, purpose, body = get(path, browser)
            assert (status, purpose) == (200, "TRYOUT")
            assert_tryout_page(body)
        kept = {path for path, (_, _, cache) in application.assets.items() if cache} - {*pages}
        assert kept
        for headers in (browser, client):
            assert get("/api/read", headers)[:2] == (200, "TRYOUT")
            assert get("/absent", headers)[:2] == (404, "TRYOUT")
            for path in (*kept, "/workbench.css"):
                assert get(path, headers)[:2] == (200, None), path
    finally:
        service.stop()


def test_every_registered_route_answers(live: LocalPortfolioWebSession) -> None:
    "Every registered route answers."
    result_hash = _run_to_completion(live)
    frozen = _json(live, "/api/freeze", method="POST", payload={"result_hash": result_hash})
    application = live.web.application
    query = {
        "/api/status": f"?task_id={_json(live, '/api/tasks')['tasks'][0]['task_id']}",
        "/api/report": f"?result_hash={result_hash}",
        "/api/export": f"?result_hash={result_hash}",
        "/report": f"?result_hash={result_hash}",
        "/api/compare": f"?left={result_hash}&right={result_hash}",
        "/api/finalization": f"?candidate_hash={frozen['candidate_hash']}",
    }
    answered: dict[str, int] = {}
    for method, path in sorted(application.routes):
        if method != "GET":
            continue
        if path.startswith("/api/client/"):
            from alphalattice.interface.local_application.client import LocalResearchClient

            client = LocalResearchClient(live.workspace)
            client_body = client.activity() if path == "/api/client/activity" else client.request()
            assert client_body["workspace_id"] == live.workspace_manifest.workspace_id
            assert "refused" not in client_body
            answered[path] = 200
            continue
        status, _headers, body = _request(live, f"{path}{query.get(path, '')}")
        answered[path] = status
        assert status in {200, 400}, (path, status, body[:200])
        if status == 400:
            assert "handler_failed" not in json.loads(body)["refused"], path
    assert answered["/api/controls"] == 200
    assert answered["/api/session"] == 200
    assert answered["/api/results"] == 200
    assert answered["/api/report"] == 200
    assert answered["/api/finalization"] == 200
    for path in ("/", "/workbench.html", "/workbench.css", "/workbench.js"):
        assert _request(live, path)[0] == 200, path


def test_the_control_catalog_projection_matches_the_installed_catalog(
    read_only_live: LocalPortfolioWebSession,
) -> None:
    "The HTTP catalog carries the installed catalog's identity and ordered control ids."
    body = _json(read_only_live, "/api/controls")
    catalog = read_only_live.service.controls
    assert body["catalog_hash"] == catalog.catalog_hash
    assert [item["control_id"] for item in body["controls"]] == [
        item.control_id for item in catalog.controls
    ]
    assert [item["control_id"] for item in body["refused"]] == [
        item.control_id for item in catalog.refusals
    ]


def _crash_child(workspace: str, phase: str) -> None:
    root = Path(workspace)
    resolver = _Resolver(_resolved())
    service = LocalPortfolioWebSession(
        workspace=root, workspace_manifest=read_research_workspace_manifest(root), resolver=resolver
    )
    resolve = resolver.resolve
    verify = PortfolioResearchTaskAdapter.verify_stage

    def stop(result_hash=None):
        registry = service.session.task_control_registry
        task = registry.active_task()
        assert task is not None
        if phase == "CANCEL":
            task, _ = registry.request_cancel(
                task_id=task.task_id,
                expected_task_hash=task.record_hash,
                observed_at=service.clock(),
            )
        print(
            "CRASH_BOUNDARY:"
            + json.dumps(
                {
                    "pid": os.getpid(),
                    "task_id": str(task.task_id),
                    "record_hash": task.record_hash,
                    "input_hash": task.input.input_hash,
                    "result_hash": result_hash,
                }
            ),
            flush=True,
        )
        threading.Event().wait()

    def resolve_or_stop(**kwargs):
        if phase in {"WORK", "CANCEL"}:
            stop()
        return resolve(**kwargs)

    def verify_or_stop(self, **kwargs):
        if phase == "RESULT_PUBLISHED":
            stop(kwargs["evidence"][0].content_hash)
        return verify(self, **kwargs)

    resolver.resolve = resolve_or_stop
    PortfolioResearchTaskAdapter.verify_stage = verify_or_stop
    service.start()
    _json(service, "/api/run", method="POST", payload={})
    service.dispatcher.drain_for_tests()
    service.stop()


def test_a_published_input_refreshes_every_manifest_holder(live: LocalPortfolioWebSession) -> None:
    "A published input refreshes every manifest holder."
    operations = live.operations
    assert operations is not None and operations.automation is not None
    applications = (
        operations.experiments,
        operations.data_update,
        operations.scoring,
        operations.calibration,
        operations.updates,
    )
    assert all(application is not None for application in applications)
    current = SimpleNamespace(manifest_hash="b" * 64)
    operations._hold(current)
    assert operations.workspace_manifest is current
    assert all(application.manifest is current for application in applications)
    assert operations.automation.manifest is current


@pytest.mark.untyped_failure
def test_a_genuine_fault_stays_a_fault_at_every_web_owner_entry(
    read_only_live, live, monkeypatch, caplog
) -> None:
    "each public handler dependency and the activation owner still"
    from tests.portfolio_strategy_lab.web_refusal_support import exercise_untyped_fault_matrix

    exercise_untyped_fault_matrix(read_only_live, monkeypatch, activation_live=live, caplog=caplog)


def test_a_port_the_browser_refuses_is_never_the_workbenchs():
    "Windows gave a port-0 bind 1720, which Chromium refuses"

    class Bound:
        def __init__(self, port: int) -> None:
            self.server_address = ("127.0.0.1", port)
            self.closed = False

        def server_close(self) -> None:
            self.closed = True

    ports = iter((1720, 6000, 49152))
    made: list[Bound] = []

    def bind() -> Bound:
        made.append(Bound(next(ports)))
        return made[-1]

    kept = bind_browser_safe(bind, assigned=True)
    assert kept.server_address[1] == 49152 and (not kept.closed)
    assert [(server.server_address[1], server.closed) for server in made[:-1]] == [
        (1720, True),
        (6000, True),
    ]
    assert {1720, 5060, 6000, 10080} <= BROWSER_REFUSED_PORTS
    asked = bind_browser_safe(lambda: Bound(1720), assigned=False)
    assert asked.server_address[1] == 1720 and (not asked.closed)


def test_human_and_agent_share_plan_task_status_report_and_freeze(
    live: LocalPortfolioWebSession,
) -> None:
    sampled_at = live.dispatcher.clock()
    live.dispatcher.clock = lambda: sampled_at
    spec: dict[str, object] = {"top_k": 22, "exit_rank": 45, "cost_bps_per_side": "13"}
    selected = spec
    resolver = live.resolver
    assert isinstance(resolver, _Resolver)
    before_numerical = resolver.numerical_calls
    assert resolver.numerical_calls == 0
    browser_plan = _json(live, "/api/plan", method="POST", payload={"spec": spec})
    agent_plan = _agent(live, PortfolioResearchAgentRequest(operation="PLAN", spec=spec))
    assert agent_plan == browser_plan
    plan = browser_plan
    assert plan["optimizer_call_count"] == 0
    assert resolver.numerical_calls == before_numerical
    assert _json(live, "/api/tasks")["tasks"] == []
    assert live.dispatcher.admissions == 0
    assert plan["legal_recovery"]
    request = dict(plan["next_requests"]["run"])
    assert request["operation"] == "RUN"
    assert all((str(request["spec"][key]) == str(value) for key, value in selected.items()))
    assert request["spec"]["strategy_package_id"] == plan["strategy_package_id"]
    assert request["spec"]["score_source_mode"] == plan["score_source_mode"]
    assert request.pop("operation") == "RUN"
    admitted = _agent(live, PortfolioResearchAgentRequest(operation="RUN", spec=spec))
    assert admitted["disposition"] == "ADMITTED" and admitted["task_id"], admitted
    assert live.dispatcher.admissions == 1
    task_id = UUID(str(admitted["task_id"]))
    live.dispatcher.drain_for_tests()
    agent_status = _agent(live, PortfolioResearchAgentRequest(operation="STATUS", task_id=task_id))
    browser_status = _json(live, f"/api/status?task_id={task_id}")
    assert agent_status == browser_status
    assert agent_status["lifecycle"] == "SUCCEEDED"
    agent_results = _agent(live, PortfolioResearchAgentRequest(operation="RESULTS"))
    assert agent_results == _json(live, "/api/results")
    assert len(agent_results["results"]) == 1
    result_hash = str(agent_results["results"][0]["result_hash"])
    report = _agent(
        live, PortfolioResearchAgentRequest(operation="REPORT", result_hash=result_hash)
    )
    assert report == _json(live, f"/api/report?result_hash={result_hash}")
    assert report["review_selector"] == {"result_hash": result_hash}
    assert report["next_requests"]["evidence_preview"] == {
        "operation": "EVIDENCE_PREVIEW",
        "result_hash": result_hash,
    }
    assert {request["operation"] for request in report["next_requests"].values()} == {
        "EVIDENCE_CRO",
        "EVIDENCE_PREVIEW",
    }
    assert report["next_requests"]["review"] == {
        "operation": "EVIDENCE_CRO",
        "result_hash": result_hash,
    }
    resolver = live.resolver
    assert isinstance(resolver, _Resolver)
    before = resolver.numerical_calls
    admissions = live.dispatcher.admissions
    tasks = _json(live, "/api/tasks")
    plan = _json(live, "/api/plan", method="POST", payload={"spec": spec})
    assert plan["exact_cache_hit"] is True
    assert plan["estimated_score_replays"] == 0
    assert plan["estimated_risk_surface_builds"] == 0
    request = dict(plan["next_requests"]["run"])
    assert request.pop("operation") == "RUN"
    route = _json(live, "/api/session")["routes"]["RUN"]
    reused = _json(live, route["path"], method=route["method"], payload=request)
    assert reused["disposition"] == "REUSED_EXACT"
    assert reused["result_hash"] == result_hash
    assert reused["task_id"] is None
    assert resolver.numerical_calls == before
    assert live.dispatcher.admissions == admissions
    assert _json(live, "/api/tasks") == tasks
    assert resolver.numerical_calls - before == 0
    frozen = _agent(
        live, PortfolioResearchAgentRequest(operation="FREEZE", result_hash=result_hash)
    )
    assert frozen["development_result_hash"] == result_hash
    assert frozen["development_task_id"]
    assert frozen["development_run_hash"]
    assert frozen["control_receipt_hash"]
    assert frozen["pre_protected_state_hash"]
    frozen_status = _json(live, f"/api/finalization?candidate_hash={frozen['candidate_hash']}")
    assert frozen_status["disposition"] == "AWAITING_PROTECTED_AUTHORITY"
    assert frozen_status["next_lawful_action"] == "WAIT_FOR_PROTECTED_AUTHORITY"
    assert frozen_status["stage_11_action_available"] is False
    assert frozen_status["handoff_hash"] is None
    assert frozen_status["released_result_hash"] is None
    assert "protected" in frozen_status["detail"]
    candidate_hash = str(frozen["candidate_hash"])
    agent_finalization = _agent(
        live, PortfolioResearchAgentRequest(operation="FINALIZATION", candidate_hash=candidate_hash)
    )
    assert agent_finalization == _json(live, f"/api/finalization?candidate_hash={candidate_hash}")
    assert agent_finalization["disposition"] == "AWAITING_PROTECTED_AUTHORITY"
    assert agent_finalization["stage_11_action_available"] is False
    assert _agent(
        live, PortfolioResearchAgentRequest(operation="EVIDENCE_CRO", result_hash=result_hash)
    ) == _json(live, f"/api/evidence-cro?result_hash={result_hash}")
    spec = {"top_k": 500}
    before = _agent(live, PortfolioResearchAgentRequest(operation="TASKS"))
    status, _headers, body = _request(live, "/api/plan", method="POST", payload={"spec": spec})
    assert status == 400
    browser_refusal = json.loads(body)
    agent_refusal = _agent(live, PortfolioResearchAgentRequest(operation="PLAN", spec=spec))
    as_it_leaves = worded_refusal(agent_refusal, workspace=live.workspace)
    assert as_it_leaves["detail"] and as_it_leaves.items() <= browser_refusal.items()
    assert "TOP_K_OUTSIDE_ADMITTED_RANGE" in agent_refusal["refused"]
    assert _agent(live, PortfolioResearchAgentRequest(operation="TASKS")) == before


@pytest.mark.parametrize(
    "association", ["indexed", "legacy", "redirected", "missing-keys", "wrong-shape"]
)
def test_results_selects_reused_task_metadata_without_scanning_reports(
    live: LocalPortfolioWebSession, monkeypatch, association: str
) -> None:
    "the selected Task's sealed association is exact, and damage is a named refusal."
    from alphalattice.control.product_host.publication.portfolio_research import (
        PortfolioResearchPipelineManifest,
    )
    from alphalattice.interface.local_application.answers import answer_problem

    assert live.application is not None and live.operations is not None
    pipeline = live.application.pipeline
    from alphalattice.control.task_control.contracts import TaskEvidence, TaskStageReceipt
    from alphalattice.investment.portfolio_strategy_lab.application.task import (
        PortfolioResearchTaskAdapter,
    )

    application = live.application
    registry = live.session.task_control_registry
    admitted = application.admit(spec=PortfolioResearchSpec.create())
    task = registry.task(admitted.task_id)
    adapter = PortfolioResearchTaskAdapter(
        workspace_id=application.workspace_id,
        spec=admitted.spec,
        program=admitted.program,
        resolved=admitted.resolve_once,
        coverage=admitted.authorities.coverage,
        authorities_hash=admitted.authorities.authorities_hash,
        admission_hash=admitted.planned.preview.admission_hash,
        workspace_manifest_hash=admitted.planned.preview.workspace_manifest_hash,
        strategy_catalog_hash=application.resolver.strategy_catalog_hash,
        selected_strategy_package_id=admitted.authorities.strategy_package_id,
        executor=application.executor,
        publish_result=application._publish_task_result,
    )
    started = registry.start_next(
        compatibility=adapter.compatibility(task),
        worker_instance_id=uuid4(),
        observed_at=task.admitted_at,
        expected_task_id=task.task_id,
    )
    if started is None:
        raise RuntimeError("metadata fixture could not claim its admitted Task")
    task, execution = started
    (definition,) = task.plan.work_items
    item = registry.begin_work_item(
        task_id=task.task_id,
        execution_id=execution.execution_id,
        stage_id=definition.stage_id,
        observed_at=task.admitted_at,
    )
    result_hash = fixture_digest("metadata result")
    evidence = (
        TaskEvidence(
            evidence_kind=definition.required_evidence_kinds[0],
            reference=f"fixture://portfolio-result/{result_hash}",
            content_hash=result_hash,
        ),
    )
    registry.mark_ready(
        task_id=task.task_id,
        execution_id=execution.execution_id,
        stage_id=definition.stage_id,
        evidence=evidence,
        observed_at=task.admitted_at,
    )
    completed = registry.verify_work_item(
        TaskStageReceipt.from_identity(
            receipt_id=uuid4(),
            task_id=task.task_id,
            execution_id=execution.execution_id,
            stage_id=definition.stage_id,
            work_item_definition_hash=item.definition_hash,
            verifier_id=definition.verifier_id,
            evidence=evidence,
            status="VERIFIED",
            failure_code=None,
            observed_at=task.admitted_at,
        )
    )
    first = completed.task_id
    reused = uuid4()
    moment = datetime(2026, 10, 2, tzinfo=UTC)
    values = [
        PortfolioResearchPipelineManifest.create(
            workspace_id=live.operations.workspace_manifest.workspace_id,
            task_id=task,
            task_record_hash=completed.record_hash
            if task == first
            else fixture_digest(("reused task", index)),
            program_hash=fixture_digest("metadata program"),
            result_hash=result_hash,
            report_hash=fixture_digest("metadata report"),
            completed_at=moment + timedelta(minutes=index),
        )
        for index, task in enumerate((first, reused), start=1)
    ]
    for value in values:
        pipeline.publish(value)

    def no_report(*_args, **_kwargs):
        raise AssertionError("Result metadata opened a report")

    monkeypatch.setattr(type(live.operations), "report", no_report)
    collection = _json(live, "/api/results")
    assert next(row for row in collection["results"] if row["result_hash"] == result_hash)[
        "task_id"
    ] == str(first)
    index_path = pipeline._task_index(reused)
    if association == "legacy":
        index_path.unlink()
    elif association == "redirected":
        index_path.write_text(
            json.dumps({"task_id": str(reused), "manifest_hash": values[0].manifest_hash}),
            encoding="utf-8",
        )
    elif association in {"missing-keys", "wrong-shape"}:
        index_path.write_text("{}" if association == "missing-keys" else "[]", encoding="utf-8")
    bad_hash = fixture_digest("damaged result index")
    pipeline._result_index(bad_hash).write_text("{", encoding="utf-8")
    browser = _json(live, f"/api/results?task_id={reused}")
    agent = _agent(live, PortfolioResearchAgentRequest(operation="RESULTS", task_id=reused))
    assert agent == browser
    assert answer_problem("RESULTS", browser, {"task_id": str(reused)}) is None
    if association in {"indexed", "legacy"}:
        (row,) = browser["results"]
        assert row == {
            "result_hash": values[1].result_hash,
            "report_hash": values[1].report_hash,
            "program_hash": values[1].program_hash,
            "task_id": str(reused),
            "completed_at": values[1].completed_at.isoformat(),
        }
        assert not browser.get("refusals")
    else:
        assert browser["results"] == []
        (refusal,) = browser["refusals"]
        assert refusal["status"] == "REFUSED" and refusal["task_id"] == str(reused)
        assert refusal["record_id"] == f"task:{reused}"
        assert refusal["next_requests"]["task"] == {"operation": "STATUS", "task_id": str(reused)}
        assert refusal["detail"] and "handler_failed" not in refusal["failure_code"]
        if association == "redirected":
            assert refusal["failure_code"] == "portfolio_application.pipeline_task_index_tampered"
    healthy_task_id = str(first)
    healthy_result = {"result_hash": values[0].result_hash}
    pipeline._result_index(bad_hash).write_text("{", encoding="utf-8")
    agent_results = _agent(live, PortfolioResearchAgentRequest(operation="RESULTS"))
    assert agent_results == _json(live, "/api/results")
    assert [row["result_hash"] for row in agent_results["results"]] == [
        healthy_result["result_hash"]
    ]
    (result_refusal,) = agent_results["refusals"]
    assert result_refusal["result_hash"] == bad_hash
    assert result_refusal["record_id"] == bad_hash
    assert result_refusal["entry_id"] == f"result:{bad_hash}"
    assert "task_id" not in result_refusal
    agent_history = _agent(
        live, PortfolioResearchAgentRequest(operation="RESEARCH_HISTORY", history_limit=50)
    )
    browser_history = _json(live, "/api/research-history?history_limit=50")
    assert agent_history == browser_history
    assert agent_history["status"] == "PARTIAL_METADATA_READBACK"
    (healthy_history,) = [
        row
        for row in agent_history["entries"]
        if row["entry_id"] == f"result:{healthy_result['result_hash']}"
    ]
    assert healthy_history["task_id"] == healthy_task_id
    assert healthy_history["status"] == "SUCCEEDED"
    blocked = next(
        row for row in agent_history["blocked_entries"] if row["result_hash"] == bad_hash
    )
    assert blocked["status"] == "REFUSED"
    assert blocked["kind"] == "INSTALLED_RESULT"
    assert blocked["entry_id"] == f"result:{bad_hash}"
    assert "task_id" not in blocked
    status, _headers, encoded = _request(live, "/api/results?task_id=not-a-task")
    body = json.loads(encoded)
    assert status == 400
    assert body["failure_code"] == "local_web.task_id_invalid"
    assert body["next_action"] == "COPY_FULL_TASK_ID_FROM_HISTORY"


_ACTIVATION_REFUSAL_BATCHES = 8
_REGISTERED_REFUSAL_BATCHES = 4


@pytest.mark.parametrize(
    "group",
    (
        ("deactivation", None),
        ("observed", None),
        ("manifest", None),
        *(("registered", batch) for batch in range(_REGISTERED_REFUSAL_BATCHES)),
        *(("queued", batch) for batch in range(_ACTIVATION_REFUSAL_BATCHES)),
    ),
    ids=lambda group: group[0] if group[1] is None else f"{group[0]}-{group[1] + 1}",
)
def test_every_web_handler_preserves_every_typed_owner_exception(
    request, monkeypatch, group
) -> None:
    "Synchronous handlers and queued activation preserve every typed owner exception."
    from tests.portfolio_strategy_lab.typed_owner_refusals import typed_owner_cases
    from tests.portfolio_strategy_lab.web_refusal_support import (
        RouteProbe,
        exercise_activation_owner_matrix,
        exercise_matrix,
        exercise_observed_owner_matrix,
        exercise_registered_handler_matrix,
    )

    cases = typed_owner_cases()
    path, batch = group
    if path == "manifest":
        (manifest,) = (case for case in cases if case.name.endswith(".ManifestNotRegistered"))
        live = request.getfixturevalue("live")
        automation = RouteProbe(
            live.web.application.routes[("POST", "/api/research-update/automation")],
            {"automation_enabled": False, "automation_package_ids": []},
            "configure",
            "RESEARCH_UPDATE_AUTOMATION_CONFIGURE",
        )
        exercise_matrix(live, monkeypatch, (automation,), (manifest,), 400)
        for operation in ("STRATEGY_ACTIVATE", "STRATEGY_DEACTIVATE"):
            exercise_activation_owner_matrix(live, monkeypatch, (manifest,), operation)
        return
    if path == "queued":
        # Each case creates a real Task. Bound the number of Tasks one test starts.
        live = request.getfixturevalue("live")
        exercise_activation_owner_matrix(
            live, monkeypatch, cases[batch::_ACTIVATION_REFUSAL_BATCHES], "STRATEGY_ACTIVATE"
        )
        return
    read_only_live = request.getfixturevalue("read_only_live")
    if path == "registered":
        exercise_registered_handler_matrix(
            read_only_live, monkeypatch, cases[batch::_REGISTERED_REFUSAL_BATCHES]
        )
    elif path == "deactivation":
        exercise_activation_owner_matrix(read_only_live, monkeypatch, cases, "STRATEGY_DEACTIVATE")
    else:
        exercise_observed_owner_matrix(read_only_live, monkeypatch, cases)


def test_report_html_is_the_sealed_page_read_back(completed_host: LocalPortfolioWebSession) -> None:
    "Immediately inspectable, and not re-rendered by the service."
    result_hash = _run_to_completion(completed_host)
    status, headers, body = _request(completed_host, f"/report?result_hash={result_hash}")
    page = body.decode("utf-8")
    sealed = completed_host.service.open_html(result_hash)
    assert status == 200
    assert headers["Content-Type"].startswith("text/html")
    assert page == sealed
    policy = headers["Content-Security-Policy"]
    assert "style-src 'self' 'sha256-" in policy
    assert "unsafe-inline" not in policy
    assert policy.startswith("default-src 'none'")
    assert "connect-src 'self'" in policy


def test_every_visible_number_equals_a_typed_fact(completed_host: LocalPortfolioWebSession) -> None:
    "The browser renders values; it does not produce them."
    result_hash = _run_to_completion(completed_host)
    body = _json(completed_host, f"/api/report?result_hash={result_hash}")
    report = completed_host.service.report(result_hash)
    readouts = completed_host.service.readouts(result_hash)
    assert body["readouts"]["distinct_names_held"] == report.window_end_distinct_names
    assert body["readouts"]["effective_n"] == report.window_end_effective_n
    assert body["readouts"]["cumulative_net_wealth"] == report.window_cumulative_net_wealth
    assert body["readouts"]["cost_bps_per_side"] == readouts.cost_bps_per_side
    assert body["readouts"]["cost_bps_round_trip"] == readouts.cost_bps_round_trip
    assert body["window"]["selected_session_count"] == report.window_guard.selected_session_count
    assert [tuple(v) for v in body["controls"]] == list(report.control_receipt.selected)
    book = body["book"]
    sealed = completed_host.service.report(result_hash)
    assert book["formation_session"] == sealed.window_end_book.formation_session.isoformat()
    assert book["held_count"] == sealed.window_end_book.held_count
    assert book["held_count"] == body["readouts"]["distinct_names_held"]
    assert len(book["positions"]) == len(sealed.window_end_book.positions)
    assert book["change_boundary"] == sealed.window_end_book.change_boundary
    assert book["change_boundary"] in {
        "PRECEDING_FORMATION",
        "SEALED_CONTINUATION_BOUNDARY",
        "FLAT_PATH_OPENING",
    }
    assert book["preceding_formation_session"] == (
        None
        if sealed.window_end_book.preceding_formation_session is None
        else sealed.window_end_book.preceding_formation_session.isoformat()
    )
    for projected, position in zip(
        book["positions"], sealed.window_end_book.positions, strict=True
    ):
        assert projected["listing_id"] == position.listing_id
        assert projected["weight"] == format_book_weight(position.weight)
        assert projected["weight_change_bp"] == format_book_change(position.weight_change)
        assert projected["disposition"] == position.disposition
    assert book["absolute_weight_change_total"] == format_book_weight(
        sealed.window_end_book.absolute_weight_change_total
    )


def test_the_evidence_and_cro_section_names_why_it_waits(
    completed_host: LocalPortfolioWebSession,
) -> None:
    "The Host's book review names its typed missing-authority state and refusal."
    result_hash = _run_to_completion(completed_host)
    body = _json(completed_host, f"/api/evidence-cro?result_hash={result_hash}")
    assert body["state"] == "EVIDENCE_AUTHORITY_NOT_ADMITTED"
    preview = _json(completed_host, f"/api/evidence/preview?result_hash={result_hash}")
    assert preview["failure_code"] == "REFUSED_NO_ADMITTED_EVIDENCE_AUTHORITY", preview


def test_storage_cleanup_offers_its_exact_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cleanup preview with nothing to clean says so and asks nothing; one with a target
    offers its exact confirmation and asks the person once."""
    import pyarrow as pa

    from alphalattice.capabilities.domain_contracts.identity import canonical_hash
    from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
    from alphalattice.foundation.data_layer.panel_storage import PanelArtifactResolver
    from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository
    from tests._support.surfaces_0210 import keep_legacy_panel_part
    from tests.portfolio_strategy_lab.node_runner import read_in_chinese

    with LocalPortfolioWebSession.from_workspace(tmp_path) as live:
        empty = _json(live, "/api/workspace/storage/plan", method="POST", payload={})
        assert (empty["status"], empty["next_requests"], empty["ask_now"]) == (
            "NOTHING_TO_CLEAN",
            {},
            "",
        )
        nothing = _json(
            live,
            "/api/workspace/storage/confirm",
            method="POST",
            payload={"storage_plan_hash": empty["plan_hash"]},
        )
        assert nothing["status"] == "COMPLETED" and nothing["plan_hash"] == empty["plan_hash"]
        # One published Panel generation, current, and a chunk no generation published.
        panel = tmp_path / "artifacts/feature-panel"
        current = "blake3:" + "c" * 64
        (panel / "manifests").mkdir(parents=True)
        (panel / "manifests" / f"{blake3_filename(current)}.json").write_text("{}")
        part = keep_legacy_panel_part(
            PanelArtifactResolver(tmp_path / "artifacts"),
            table=pa.table({"fixture": [current]}),
            content_hash=current,
            metadata={},
        )
        kept = panel / "chunks" / f"{blake3_filename(current)}.parquet"
        orphan = panel / "chunks" / f"{blake3_filename('blake3:' + 'e' * 64)}.parquet"
        orphan.write_bytes(b"a chunk no Panel generation published")
        monkeypatch.setattr(
            PanelStateRepository,
            "feature_panel_snapshot_for_active",
            lambda *_: {"snapshot_hash": current},
        )
        monkeypatch.setattr(
            PanelStateRepository,
            "feature_panel_snapshot_lifecycles",
            lambda *_: ({"snapshot_hash": current, "lifecycle": "ACTIVE"},),
        )
        monkeypatch.setattr(
            ArtifactResolver,
            "load_feature_panel_manifest",
            lambda _self, _uri: {
                "chunks": [
                    {
                        "chunk_hash": part.content_hash,
                        "uri": part.uri,
                        "metadata_hash": part.metadata_hash,
                    }
                ]
            },
        )
        released = orphan.relative_to(tmp_path).as_posix()
        plan = _json(live, "/api/workspace/storage/plan", method="POST", payload={})
        assert list(plan["targets"]) == [released], plan
        offer = plan["next_requests"]["confirm"]
        assert offer == {"operation": "STORAGE_CONFIRM", "storage_plan_hash": plan["plan_hash"]}
        assert plan["ask_now"].count("?") == 1 and "\n" not in plan["ask_now"]
        chinese = read_in_chinese([plan["ask_now"]], missing="Node is required", required=True)
        assert chinese["missing"] == [] and chinese["read"][0] != plan["ask_now"]
        assert continuation_problem(plan) is None
        continued = client.continued("STORAGE_CONFIRM", plan, {}, frozenset({"storage_plan_hash"}))
        assert continued == offer  # applying it is the storage owner's, proved with real Panels
        assert orphan.exists() and kept.exists()  # a preview deletes nothing
        monkeypatch.undo()

        pending = tmp_path / "artifacts/storage-governance/input-cleanup-started"
        pending.mkdir(parents=True, exist_ok=True)
        intent = {"plan_hash": plan["plan_hash"]}
        (pending / f"{blake3_filename(canonical_hash(intent))}.json").write_text(
            json.dumps(intent), encoding="utf-8"
        )
        blocked = _json(
            live,
            "/api/workspace/storage/pin",
            method="POST",
            payload={"input_binding_hash": fixture_digest("input to pin"), "input_pinned": True},
        )
        assert blocked["status"] == "REFUSED"
        assert blocked["failure_code"] == "storage.cleanup_recovery_required"


def test_history_and_discovery_keep_peers_without_advancing_unreadable_authority(
    unreadable_task_records,
) -> None:
    "Discovery retains readable history and quarantines unreadable Tasks without continuations."
    data = unreadable_task_records
    live, damaged, peer = (data.live, data.damaged, data.peer)
    before, answers, healthy_result = (data.before, data.answers, data.healthy_result)
    history = answers["RESEARCH_HISTORY"]
    assert any(row["task_id"] == healthy_result for row in history["entries"])
    assert not any(row["task_id"] == str(damaged.task_id) for row in history["entries"])
    exact = _json(live, f"/api/research-history?history_entry_id=task:{damaged.task_id}")
    assert exact["task_id"] == str(damaged.task_id) and exact["status"] == "REFUSED"
    assert exact["next_requests"]["backups"] == {"operation": "WORKSPACE_BACKUPS"}
    assert any(row["task_id"] == str(peer.task_id) for row in answers["TASK_GUARDIAN"]["tasks"])
    assert answers["EXPERIMENTS"]["experiments"] == before["EXPERIMENTS"]["experiments"]
    assert answers["DATA_ISSUES"]["next_requests"] == {
        "pending": {"operation": "PENDING_DECISIONS"}
    }
    assert answers["DATA_ISSUES"]["continuations"] == []
    assert answers["DATA_ISSUES"]["delegations"] == []
    assert answers["DATA_ISSUES"]["task_refusals"]
    assert any(
        row.get("task_id") == str(damaged.task_id) and row["kind"] == "TASK_RECORD_UNREADABLE"
        for row in answers["PENDING_DECISIONS"]["decisions"]
    )


def test_task_pages_keep_session_refusals_and_admission_cursors(unreadable_task_records) -> None:
    "Task pages isolate session refusals while retaining the original admission cursors."
    data = unreadable_task_records
    live, damaged, peer = (data.live, data.damaged, data.peer)
    agent_session, other_session = (data.agent_session, data.other_session)
    before, answers, other_before = (data.before, data.answers, data.other_before)
    session_tasks = answers["SESSION_TASKS"]
    assert session_tasks["tasks"] == [before["SESSION_TASKS"]["tasks"][0]]
    assert session_tasks["next_cursor"] is None
    (session_refusal,) = session_tasks["refusals"]
    assert session_refusal["task_id"] == str(damaged.task_id)
    assert "attention" not in session_refusal
    first_page = _json(live, f"/api/tasks?agent_session={agent_session}&history_limit=1")
    assert first_page["tasks"] == session_tasks["tasks"]
    assert first_page["next_cursor"] == str(peer.task_id)
    assert not first_page.get("refusals")
    last_page = _json(
        live,
        f"/api/tasks?agent_session={agent_session}&history_limit=1&history_cursor={first_page['next_cursor']}",
    )
    assert last_page == {"tasks": [], "next_cursor": None, "refusals": [session_refusal]}
    assert _json(live, f"/api/tasks?agent_session={other_session}") == other_before


def test_task_record_collections_keep_readable_rows_and_offer_named_authority_routes(
    unreadable_task_records,
) -> None:
    "Collections retain readable peers and name unreadable authority without projecting it."
    data = unreadable_task_records
    damaged, peer, alien, answers = (data.damaged, data.peer, data.alien, data.answers)

    def named_refusals(value):
        if isinstance(value, dict):
            if value.get("task_id") == str(damaged.task_id) and value.get("status") == "REFUSED":
                yield value
            for item in value.values():
                yield from named_refusals(item)
        elif isinstance(value, list):
            for item in value:
                yield from named_refusals(item)

    for operation, answer in answers.items():
        refusals = list(named_refusals(answer))
        assert refusals, (operation, answer)
        for refusal in refusals:
            assert refusal["failure_code"] == "task_control.database_authority_unreadable"
            assert not {
                "lifecycle",
                "task_kind",
                "progress",
                "artifact_refs",
                "task_record_hash",
            }.intersection(refusal), refusal
            assert refusal["detail"] and refusal["next_action"]
            assert refusal["next_requests"]["workspace"] == {"operation": "WORKSPACE_SHOW"}
            assert refusal["next_requests"]["backups"] == {"operation": "WORKSPACE_BACKUPS"}
        assert str(alien.task_id) not in json.dumps(answer)
    assert any(row["task_id"] == str(peer.task_id) for row in answers["TASKS"]["tasks"])

    from alphalattice.control.product_host.composition import task_operations
    from alphalattice.control.product_host.composition.operation_route_families import (
        WorkspaceOperationCall,
    )
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
    )

    operations = data.live.operations
    request = PortfolioResearchOperationRequest(operation="TASKS")
    named_route = task_operations.route(WorkspaceOperationCall(operations, request, "HUMAN"))
    assert named_route["tasks"] == answers["TASKS"]["tasks"]
    assert named_route["refusals"] == answers["TASKS"]["refusals"]


def test_unreadable_task_authority_refuses_recovery_and_writes(unreadable_task_records) -> None:
    "Unreadable canonical authority refuses recovery and writes without changing stored records."

    from alphalattice.control.task_control.registry import TaskRecordAuthorityError
    from alphalattice.oversight.chief_risk_officer.runtime.portfolio_review_task import (
        TASK_KIND as REVIEW_TASK_KIND,
    )

    data = unreadable_task_records
    live, registry, damaged = (data.live, data.registry, data.damaged)
    answers, projection_before = (data.answers, data.projection_before)
    stored_before, projections_before = (data.stored_before, data.projections_before)
    assert registry.projection_collection((damaged.task_id,)) == projection_before
    assert "acknowledge" not in answers["UPGRADE_OVERVIEW"]["next_requests"]
    assert answers["UPGRADE_OVERVIEW"]["installed"]["notes"].endswith("/release-notes.md")
    assert live.review is not None
    assert REVIEW_TASK_KIND in live.review.recovery_commands(owed_only=False)
    assert REVIEW_TASK_KIND in live.recoverable_task_kinds()
    with pytest.raises(TaskRecordAuthorityError):
        live.review.recovery_commands()
    with pytest.raises(TaskRecordAuthorityError):
        live.resume()
    assert _json(live, "/api/session?context=1")["workspace_id"] == live.workspace_id
    _agent(live, PortfolioResearchAgentRequest(operation="WORKSPACE_SHOW"))
    _json(live, "/api/workspace/backup")
    acknowledgement = live.workspace / "runtime" / "upgrade-overview.json"
    acknowledgement_before = acknowledgement.read_bytes() if acknowledgement.exists() else None
    _status, _headers, body = _request(
        live,
        "/api/upgrade/acknowledge",
        method="POST",
        payload={"upgrade_set_hash": answers["UPGRADE_OVERVIEW"]["installed"]["set_hash"]},
    )
    refused = json.loads(body)
    assert refused["failure_code"] == "task_control.database_authority_unreadable"
    assert (
        acknowledgement.read_bytes() if acknowledgement.exists() else None
    ) == acknowledgement_before
    with pytest.raises(TaskRecordAuthorityError):
        registry.tasks()
    with pytest.raises(TaskRecordAuthorityError):
        live.operations.supervisor.supervise_once()
    with task_log() as connection:
        assert (
            connection.execute(
                "SELECT task_id, record_json FROM workspace_task ORDER BY admission_sequence"
            ).fetchall()
            == stored_before
        )
        assert (
            connection.execute(
                "SELECT task_id, projection_json FROM workspace_task_projection ORDER BY task_id"
            ).fetchall()
            == projections_before
        )


@pytest.fixture(params=["bad-json", "different-canonical-id"])
def unreadable_task_records(live: LocalPortfolioWebSession, request):
    """Build separate canonical corruption and readable peers for each collection requirement."""
    damage = request.param

    from alphalattice.control.task_control.contracts import (
        ResearchGoal,
        ResearchPlan,
        TaskInputEnvelope,
        TaskRecord,
    )
    from alphalattice.interface.local_application.cli_contract import (
        REQUEST_PROVENANCE,
        RequestProvenance,
    )
    from alphalattice.oversight.chief_risk_officer.runtime.portfolio_review_task import (
        TASK_KIND as REVIEW_TASK_KIND,
    )
    from tests.workspace_task_runner.task_control_support import task_contract

    assert live.operations is not None
    assert live.session is not None
    registry = live.session.task_control_registry
    write_queue_setting(
        live.workspace / "runtime", "4", chosen_by="HUMAN", chosen_at=datetime.now(UTC)
    )
    agent_session = "task-record-collection"
    other_session = "task-record-other-session"
    tasks = []
    for salt, session in (
        ("unreadable-canonical-record", agent_session),
        ("readable-queued-peer", agent_session),
        ("readable-other-session-peer", other_session),
    ):
        envelope, goal, plan = task_contract(salt=salt)
        if salt == "readable-queued-peer":
            envelope = TaskInputEnvelope.create(
                task_kind=REVIEW_TASK_KIND,
                input_schema_id="task-record-collection.review-fixture",
                payload={"prepared_submission": {}, "salt": salt},
            )
            goal = ResearchGoal.create(
                goal_kind="RUN_PORTFOLIO_REVIEW",
                input_hash=envelope.input_hash,
                deliverable_kind="PortfolioReview",
                summary="A queued review command retained beside unreadable authority.",
            )
            plan = ResearchPlan.create(
                goal_hash=goal.goal_hash,
                workflow_definition_hash=plan.workflow_definition_hash,
                verifier_catalog_hash=plan.verifier_catalog_hash,
                work_items=plan.work_items,
            )
        provenance = REQUEST_PROVENANCE.set(RequestProvenance(vendor="codex", session=session))
        try:
            tasks.append(
                registry.admit(
                    input_envelope=envelope, goal=goal, plan=plan, observed_at=datetime.now(UTC)
                ).record
            )
        finally:
            REQUEST_PROVENANCE.reset(provenance)
    damaged, peer, other_peer = tasks
    healthy_result = str(peer.task_id)
    damaged, _command = registry.request_cancel(
        task_id=damaged.task_id,
        expected_task_hash=damaged.record_hash,
        observed_at=datetime.now(UTC),
    )
    reads = {
        "RESEARCH_HISTORY": "/api/research-history?history_limit=50",
        "EXPERIMENTS": "/api/experiments",
        "PENDING_DECISIONS": "/api/decisions",
        "TASK_GUARDIAN": "/api/tasks/guardian",
        "UPGRADE_OVERVIEW": "/api/upgrade",
        "DATA_ISSUES": "/api/workspace/data-issues",
        "TASKS": "/api/tasks",
        "SESSION_TASKS": f"/api/tasks?agent_session={agent_session}",
    }
    before = {operation: _json(live, path) for operation, path in reads.items()}
    assert any(row["task_id"] == healthy_result for row in before["RESEARCH_HISTORY"]["entries"])
    assert any(row["task_id"] == str(peer.task_id) for row in before["TASK_GUARDIAN"]["tasks"])
    assert [row["task_id"] for row in before["SESSION_TASKS"]["tasks"]] == [
        str(peer.task_id),
        str(damaged.task_id),
    ]
    other_before = _json(live, f"/api/tasks?agent_session={other_session}")
    assert [row["task_id"] for row in other_before["tasks"]] == [str(other_peer.task_id)]
    projection_before = registry.projection_collection((damaged.task_id,))
    alien = TaskRecord.from_identity(
        **{**damaged.model_dump(exclude={"record_hash"}), "task_id": uuid4()}
    )
    replacement = '"damaged"' if damage == "bad-json" else alien.model_dump_json()
    with task_log() as connection:
        connection.execute(
            "UPDATE task SET record_json = ? WHERE task_id = ?",
            [replacement, str(damaged.task_id)],
        )
        stored_before = connection.execute(
            "SELECT task_id, record_json FROM workspace_task ORDER BY admission_sequence"
        ).fetchall()
        projections_before = connection.execute(
            "SELECT task_id, projection_json FROM workspace_task_projection ORDER BY task_id"
        ).fetchall()
    answers = {operation: _json(live, path) for operation, path in reads.items()}
    return SimpleNamespace(
        live=live,
        registry=registry,
        damaged=damaged,
        peer=peer,
        alien=alien,
        agent_session=agent_session,
        other_session=other_session,
        before=before,
        other_before=other_before,
        answers=answers,
        projection_before=projection_before,
        stored_before=stored_before,
        projections_before=projections_before,
        healthy_result=healthy_result,
    )


@pytest.mark.proves("composition.feature_extension_page_reads_its_number")
def test_a_feature_listing_page_is_read_as_its_number(tmp_path: Path) -> None:
    """regression (the UI pass's closing stills): over the Local Web a page number is a query
    string; the route reads `extensions_page` as the int it names, so a page past the last is
    refused by that name, not as an invalid field."""

    root = tmp_path / "workspace"
    # Pagination reads the extension records, not market rows or a bound study.
    publish_research_workspace_manifest(root, _manifest("feature-page"))
    with _session(root) as live:
        from alphalattice.control.product_host.composition import feature_operations
        from alphalattice.control.product_host.composition.operation_route_families import (
            WorkspaceOperationCall,
        )
        from alphalattice.interface.local_application.portfolio_research import (
            PortfolioResearchOperationRequest,
        )

        request = PortfolioResearchOperationRequest(operation="FEATURE_TRIALS")
        owned = feature_operations.route(WorkspaceOperationCall(live.operations, request, "HUMAN"))
        assert _json(live, "/api/feature-trials") == owned
        assert owned["trials"] == []

        first = _json(live, "/api/feature-research?extensions_page=1")
        assert (first["status"], first["page"]) == ("FEATURE_EXTENSIONS", 1)
        past = first["page_count"] + 1
        _status, _headers, body = _request(live, f"/api/feature-research?extensions_page={past}")
        refused = json.loads(body)
        assert (refused["status"], refused["failure_code"]) == (
            "REFUSED",
            f"feature_extension.extensions_page_out_of_range:{past} of {past - 1}",
        ), refused


@pytest.mark.proves("product_host.backup_listing_read_creates_no_generation")
def test_the_kept_backups_are_read_without_making_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """requirement: the Storage page reads the backup root and the kept generations at GET
    /api/workspace/backup (`workspace backups`), which makes none and waits for none being
    written: it says since when one is."""
    from concurrent.futures import ThreadPoolExecutor

    from alphalattice.control.product_host.storage import backup
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
    )

    root = tmp_path / "workspace"
    # This read uses the manifest and backup directory, not any study or market rows.
    publish_research_workspace_manifest(root, _manifest("backup-read"))
    with _session(root) as live:
        first = _json(live, "/api/workspace/backup")
        assert (first["status"], first["generation_hash"]) == ("READ", None), first
        assert first["backup_root"] and isinstance(first["generations"], list)
        again = _json(live, "/api/workspace/backup")
        assert again["generations"] == first["generations"]
        writing, ends = threading.Event(), threading.Event()

        def held_open(_workspace: Path) -> tuple[()]:
            writing.set()
            ends.wait(30)
            return ()

        monkeypatch.setattr(backup.history, "let_go_arrays", held_open)
        with ThreadPoolExecutor(max_workers=2) as pool:
            made = pool.submit(
                live.operations._backup_operation,
                PortfolioResearchOperationRequest(operation="WORKSPACE_BACKUP"),
            )
            try:
                assert writing.wait(10)
                read = pool.submit(_json, live, "/api/workspace/backup").result(timeout=10)
            finally:
                ends.set()
            assert made.result(timeout=10)["status"] == "BACKED_UP"
        assert read["generations"] == first["generations"]
        assert read["being_written"]["reason"] == "REQUEST" and read["being_written"]["since"]
        after = _json(live, "/api/workspace/backup")
        assert "being_written" not in after
        assert len(after["generations"]) == len(first["generations"]) + 1

        kept = backup.default_backup_root("machine") / "generations"
        for name in ("standing", "pruned"):
            (kept / name).mkdir(parents=True)
        is_folder = Path.is_dir

        def pruned_once_seen(path: Path) -> bool:
            """Whether it is a folder; a prune takes one right after it was seen."""
            found = is_folder(path)
            if path == kept / "pruned" and found:
                path.rmdir()
            return found

        monkeypatch.setattr(Path, "is_dir", pruned_once_seen)
        listed = _json(live, "/api/workspace/backup")
        assert [one["generation"] for one in listed["machine_backups"]["generations"]] == [
            "standing"
        ]
        assert not (kept / "pruned").exists()
        assert listed["generations"] == after["generations"]
        assert listed["restore_command"] == after["restore_command"]


@pytest.mark.proves("product_host.cpu_budget_answers_without_opening_the_review")
def test_the_cpu_budget_answers_without_opening_the_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """requirement: setting and showing the CPU budget answer the preparations running and the
    machine's load without opening the Evidence review."""
    from alphalattice.control.product_host.composition import local_web_session
    from alphalattice.evidence.alternative_evidence.runtime import execution

    root = tmp_path / "workspace"
    publish_research_workspace_manifest(root, _manifest("cpu-budget-set"))
    monkeypatch.setattr(execution, "busy_logical_processors", lambda **read: 1.0)  # no real wait
    opened: list[object] = []
    build = local_web_session.build_evidence_review_application
    monkeypatch.setattr(
        local_web_session,
        "build_evidence_review_application",
        lambda *args, **kwargs: opened.append("") or build(*args, **kwargs),
    )
    with _session(root) as live:  # its own setup sets two cores
        operations = live.operations
        assert operations is not None and operations.review_factory is not None
        cores = operations.set_cpu_budget("2", chosen_by="EXTERNAL_AUTOMATION")
        machine = cores["machine"]
        assert (cores["cpu_budget"], machine["busy_processors"]) == (2, 1.0)
        assert machine["preparations_running"] == 0
        assert cores["a_task_now"]["cores"] == min(2, machine["processors"])
        auto = operations.set_cpu_budget("auto", chosen_by="EXTERNAL_AUTOMATION")
        assert auto["machine"]["busy_processors"] == 1.0
        assert operations.cpu_budget()["machine"]["busy_processors"] == 1.0
        assert opened == []  # neither the session's own setup, a set nor show opened it


@pytest.mark.proves("research_program.factor_small_input_is_refused_before_a_task")
def test_small_input_reports_the_production_requirement_before_any_task(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The source's development standard sets a floor of ten, which its ten resolved listings
    # meet; the production requirement is the shipped standard's, so it judges the source.
    import alphalattice.control.product_host.research_authoring.factor_inputs as factor_inputs

    monkeypatch.setattr(factor_inputs, "factor_scale_policies", lambda *_args: {})
    # The outcome manifests belong to the same test as the catalog that holds their bodies.
    source = build_real_risk_workspace(tmp_path / "source")
    workspace = tmp_path / "research"
    publish_research_workspace_manifest(workspace, _manifest("small-factor"))
    outcome, _ref = publish_causal_outcomes(source, at=datetime(2026, 8, 2, tzinfo=UTC))
    seen, closed = [], factor_inputs.market_snapshots.closed_selection

    def observed(*args: object) -> object:  # the standalone bind's scratch, as its index sees it
        seen.append(factor_inputs.task_scratch_directory())
        return closed(*args)

    monkeypatch.setattr(factor_inputs.market_snapshots, "closed_selection", observed)
    bind_factor_inputs(workspace=workspace, source=source.workspace, outcome_snapshot_hash=outcome)
    owner = workspace.resolve() / "staging" / "task-scratch"
    assert seen and all(scratch is not None and scratch.parent == owner for scratch in seen)
    assert not any(owner.iterdir())  # its lease's scratch is gone with the bind
    with _session(workspace) as session:
        controls = _json(session, "/api/experiments/controls")
        result = _json(
            session,
            "/api/experiments/plan",
            method="POST",
            payload={"experiment_yaml": controls["yaml"]},
        )
        assert result["status"] == "REFUSED"
        assert result["failure_code"] == "research_experiment.insufficient_listing_support:10<100"
        assert session.session.task_control_registry.tasks() == ()


@pytest.mark.proves("composition.authored_declarations_cannot_move_identity")
def test_a_declaration_carries_no_identity_the_host_computes() -> None:
    """requirement (LAWS OP8): an authored ``envelope_hash`` or a foreign ``schema_id``
    is refused at PLAN, before it can shape a managed output path or move an identity."""

    from alphalattice.control.product_host.composition.research_experiments import (
        ENVELOPE_SCHEMA_ID,
        refuse_authored_identity,
    )

    section = {"kind": "factor.screening-development", "schema_id": ENVELOPE_SCHEMA_ID}
    refuse_authored_identity(section)
    with pytest.raises(AuthoringError, match="resolved_identity_authored:envelope_hash"):
        refuse_authored_identity({**section, "envelope_hash": "0" * 64})
    with pytest.raises(AuthoringError, match="schema_id_not_installed"):
        refuse_authored_identity({**section, "schema_id": "research-experiment-envelope-v2"})


@pytest.mark.proves("research_program.object_and_yaml_reject_python_paths")
def test_an_object_document_is_checked_as_a_yaml_one_is() -> None:
    """requirement: the object entry of PLAN runs the YAML entry's guard, so a document
    that names a module is refused whichever way it arrives."""

    from alphalattice.control.research_program.authoring.document import (
        load_authoring_document,
        require_authoring_document,
    )

    named = {"experiment": {"kind": "risk.covariance-development"}, "risk": {"module": "typo"}}
    with pytest.raises(AuthoringError, match="document_declares_python_path"):
        load_authoring_document(json.dumps(named))
    with pytest.raises(AuthoringError, match="document_declares_python_path"):
        require_authoring_document(named)
    with pytest.raises(AuthoringError, match="document_not_a_mapping"):
        require_authoring_document(["experiment"])
    plain = {"experiment": {"kind": "risk.covariance-development"}, "risk": {"estimator": {}}}
    assert require_authoring_document(plain) is plain


@pytest.mark.parametrize("input_seed", ["development"], indirect=True)
@pytest.mark.proves("feature_engine.factor_handoff_refuses_a_changed_input")
def test_binding_refuses_a_corrupt_copy_a_changed_source_and_a_tampered_kept_body(
    inputs: Path, tmp_path: Path, monkeypatch
):
    """Binding refuses corrupt or changed inputs."""
    from alphalattice.control.product_host.research_authoring import factor_inputs as owner

    original = read_research_workspace_manifest(inputs).experiment_inputs[0]
    bundle = read_factor_bundle(inputs, original.binding_hash)
    source = factor_input_paths(inputs, original.binding_hash)[0]
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    publish_research_workspace_manifest(workspace, _manifest("binding-boundaries"))
    bind = dict(
        workspace=workspace,
        source=source,
        panel_snapshot_hash=bundle.panel_snapshot_hash,
        outcome_snapshot_hash=bundle.outcome_snapshot_hash,
        include_alpha_handoff=True,
    )
    copy2 = owner.shutil.copy2

    def corrupt_copy(src, dst, *args, **kwargs):
        copy2(src, dst, *args, **kwargs)
        if Path(dst).name == "market-data.duckdb":
            Path(dst).write_bytes(b"{}")

    monkeypatch.setattr(owner.shutil, "copy2", corrupt_copy)
    with pytest.raises(AuthoringError, match="source_changed_during_binding"):
        bind_factor_inputs(**bind)
    monkeypatch.setattr(owner.shutil, "copy2", copy2)
    assert not any((workspace / "research-inputs").iterdir())  # nothing staged is left
    # A clean binding publishes; a kept body whose bytes no longer match its
    # digest is refused by a read, and by a later binding that would reuse it.
    # Each source is confirmed by its path once per binding, staged or kept: on Windows that
    # confirmation reads the file's change stamp, the census's stamp open. The held catalog
    # index is verified at its original path before staging.
    # A workspace on another volume than the data root reaches its sources through a folder
    # link, so a source is confirmed by that name or by the one it resolves to: each is counted
    # by the folder it resolves to, never by its spelling.
    stamped: Counter[str] = Counter()
    stamp = owner.FileDigestTrust.stamp
    once = {1} if os.name == "nt" else set()

    def resolved(folder: Path) -> Path:
        return Path(os.path.realpath(folder).removeprefix("\\\\?\\"))

    root = resolved(source)
    staged_names: list[Path] = []
    copy_input = owner._copy_input

    def observed_copy(workspace_, src, target):
        staged_names.append(target)
        copy_input(workspace_, src, target)

    def counted(path, *, handle=None):
        plain = resolved(Path(path).parent) / Path(path).name
        if handle is None and plain.is_relative_to(root):
            stamped[plain.relative_to(root).as_posix()] += 1
        return stamp(path, handle=handle)

    with monkeypatch.context() as counting:
        counting.setattr(owner, "_copy_input", observed_copy)
        counting.setattr(owner.FileDigestTrust, "stamp", staticmethod(counted))
        binding = bind_factor_inputs(**bind)
        assert bundle.market_selection is not None
        # Its database is its one file: its documents are bodies on the log.
        assert stamped == dict.fromkeys(["market-data.duckdb"] * len(once), 1)
        stamped.clear()
        assert bind_factor_inputs(**bind) == binding  # kept: its first proof, confirmed once
        assert set(stamped.values()) == once, stamped
    enhanced = read_factor_bundle(workspace, binding.binding_hash)
    assert bundle.panel_parts and all(part[3] for part in bundle.panel_parts)
    assert enhanced.panel_parts == bundle.panel_parts
    assert not any("feature-panel/chunks" in path.as_posix() for path in staged_names)
    view = factor_input_paths(workspace, binding.binding_hash)[0]
    kept = view / "market-data.duckdb"  # its documents are bodies on the log
    poisoned = kept.read_bytes()
    changed = poisoned[:-1] + bytes([poisoned[-1] ^ 1])
    kept.write_bytes(changed)
    try:
        # A body rewritten in place keeps its file's identity: the verification center's full
        # proof reads its current bytes and refuses them (FileDigestTrust.identity, EV2).
        with full_content_proof(), pytest.raises(AuthoringError, match="input_file_tampered"):
            read_factor_bundle(workspace, binding.binding_hash)
        other = tmp_path / "other"
        other.mkdir()
        publish_research_workspace_manifest(other, _manifest("binding-boundaries-other"))
        with pytest.raises(ValueError, match="input_file_tampered"):
            bind_factor_inputs(**{**bind, "workspace": other})
    finally:
        kept.write_bytes(poisoned)
    assert read_factor_bundle(workspace, binding.binding_hash) == enhanced
    # A body replaced by another file is a new identity: the next ordinary read proves it again
    # and refuses it.
    replacement = kept.with_name(kept.name + ".replacement")
    replacement.write_bytes(changed)
    os.replace(replacement, kept)
    try:
        with pytest.raises(AuthoringError, match="input_file_tampered"):
            read_factor_bundle(workspace, binding.binding_hash)
    finally:
        replacement.write_bytes(poisoned)
        os.replace(replacement, kept)
    assert read_factor_bundle(workspace, binding.binding_hash) == enhanced


@pytest.mark.proves("feature_engine.handoff_binds_logical_closure_without_mutating_inputs")
@pytest.mark.parametrize("input_seed", ["development"], indirect=True)
def test_handoff_binding_adds_logical_closure_without_mutating_factor_inputs(
    inputs: Path, tmp_path: Path
):
    from alphalattice.control.product_host.research_authoring.factor_inputs import (
        compatible_factor_inputs,
        logical_panel_owner,
    )

    original = read_research_workspace_manifest(inputs).experiment_inputs[0]
    bundle = read_factor_bundle(inputs, original.binding_hash)
    source = factor_input_paths(inputs, original.binding_hash)[0]
    target_workspace = tmp_path / "handoff"
    target_workspace.mkdir()
    publish_research_workspace_manifest(target_workspace, _manifest("handoff-inputs"))
    request = dict(
        workspace=target_workspace,
        source=source,
        panel_snapshot_hash=bundle.panel_snapshot_hash,
        outcome_snapshot_hash=bundle.outcome_snapshot_hash,
        include_alpha_handoff=True,
    )
    binding = bind_factor_inputs(**request)
    enhanced = read_factor_bundle(target_workspace, binding.binding_hash)
    assert enhanced.binding_version == bundle.binding_version == 3
    assert enhanced.outcomes == bundle.outcomes and enhanced.outcomes
    assert enhanced.panel_source_workspace_id == bundle.panel_source_workspace_id
    assert enhanced.panel_parts == bundle.panel_parts
    assert enhanced.market_catalog_snapshot == bundle.market_catalog_snapshot
    assert enhanced.market_index_hash == bundle.market_index_hash
    # A new workspace's selection must not be reused as the original workspace's selection.
    assert enhanced.market_selection != bundle.market_selection
    assert not compatible_factor_inputs(bundle, enhanced)
    assert {
        (name, digest) for name, digest in bundle.files if name != "market-data.duckdb"
    }.issubset(enhanced.files)
    assert binding.binding_hash != original.binding_hash
    target = factor_input_paths(target_workspace, binding.binding_hash)[0]
    logical_panel_owner(target).verify_snapshot(bundle.panel_snapshot_hash)
    assert not tuple(target.rglob("current.json"))
    assert bind_factor_inputs(**request) == binding
    assert read_factor_bundle(inputs, original.binding_hash) == bundle


@pytest.mark.proves("composition.bad_experiment_requests_do_not_admit_tasks")
@pytest.mark.proves("research_program.unknown_universe_is_refused")
@pytest.mark.parametrize("input_seed", ["development"], indirect=True)
def test_bad_requests_admit_no_task_and_do_not_affect_portfolio(inputs: Path) -> None:
    """Bad requests admit no Task and leave Portfolio controls available through the Host."""
    from alphalattice.control.product_host.research_authoring.authority import (
        WorkspaceResearchAuthorityResolver,
    )
    from alphalattice.protocols.research_authoring.contracts import ResearchExperimentEnvelope

    with _session(inputs) as session:
        controls = _json(session, "/api/experiments/controls")
        binding = read_research_workspace_manifest(inputs).experiment_inputs[0]
        workspace, _artifacts = factor_input_paths(inputs, binding.binding_hash)
        assert workspace is not None
        assert workspace.is_dir()
        experiment = dict(controls["template"]["experiment"])
        experiment.update(
            kind="risk.covariance-development",
            data_snapshot_handle="current",
            universe_handle="no-such-universe",
            baseline_workspace="workspaces/research/risk-baseline",
            output_workspace="workspaces/research/risk-development",
        )
        with pytest.raises(AuthoringError, match="universe_handle_unresolved"):
            WorkspaceResearchAuthorityResolver(workspace=workspace).resolve(
                ResearchExperimentEnvelope.create(**experiment)
            )
        before = len(session.session.task_control_registry.tasks())
        for payload in (
            {"experiment_yaml": 5},
            {"experiment_document": []},
            {"experiment_document": {"experiment": []}},
            {"experiment_yaml": "!!python/object:builtins.object {}"},
            {"experiment_yaml": controls["yaml"], "chosen_by": "INSTALLED_AGENT"},
        ):
            code, _headers, raw = _request(
                session, "/api/experiments/plan", method="POST", payload=payload
            )
            body = json.loads(raw)
            assert code == 400 or body.get("status") == "REFUSED", body
            assert code != 500
        document = controls["template"]
        document["experiment"]["output_workspace"] = "../outside"
        body = _json(
            session,
            "/api/experiments/plan",
            method="POST",
            payload={"experiment_document": document},
        )
        assert body["status"] == "REFUSED"
        assert len(session.session.task_control_registry.tasks()) == before
        assert _json(session, "/api/controls")["controls"]
        first = _json(
            session,
            "/api/experiments/plan",
            method="POST",
            payload={"experiment_yaml": controls["yaml"]},
        )
        alternate = json.loads(json.dumps(controls["template"]))
        alternate["experiment"]["output_workspace"] = "managed"
        alternate["factor"]["factor_ids"] = alternate["factor"]["factor_ids"][:2]
        _json(
            session,
            "/api/experiments/plan",
            method="POST",
            payload={"experiment_document": alternate},
        )
        # A second PLAN no longer displaces the first: both stay addressable by
        # their own hash, and only a hash this service never previewed is refused.
        retained = _json(
            session, f"/api/experiments/preview?experiment_plan_hash={first['plan_hash']}"
        )
        assert retained["status"] == "AVAILABLE" and retained["retained_previews"] == 2
        stale = _json(
            session,
            "/api/experiments/run",
            method="POST",
            payload={"experiment_plan_hash": fixture_digest("unpreviewed experiment plan")},
        )
        assert stale["status"] == "REFUSED" and "preview_required" in stale["failure_code"]
        assert len(session.session.task_control_registry.tasks()) == before
        document = controls["template"]
        document["experiment"]["output_workspace"] = "managed"
        sessions = document["experiment"]["sessions"]
        sessions["end"] = first["execution_preview"]["statistical_end"]
        sessions["as_of"] = {"session": sessions["end"], "phase": "OFFICIAL_CLOSE"}
        cutoff = _json(
            session,
            "/api/experiments/plan",
            method="POST",
            payload={"experiment_document": document},
        )
        assert (
            cutoff["status"] == "REFUSED"
            and "outcomes_after_declared_cutoff" in cutoff["failure_code"]
        )
        assert len(session.session.task_control_registry.tasks()) == before


@pytest.mark.proves("composition.cli_and_web_compile_same_experiment")
@pytest.mark.parametrize("input_seed", ["development"], indirect=True)
def test_cli_and_web_compile_the_same_bound_document(inputs: Path, tmp_path: Path) -> None:
    """CLI and web requests compile the same document through a running Host."""
    with _session(inputs) as session:
        controls = _json(session, "/api/experiments/controls")
        preview = _json(
            session,
            "/api/experiments/plan",
            method="POST",
            payload={"experiment_yaml": controls["yaml"]},
        )
        assert preview["status"] == "PLANNED", preview
    document = tmp_path / "experiment.yaml"
    document.write_text(controls["yaml"], encoding="utf-8")
    root = Path(__file__).resolve().parents[3]
    run = spawn.run(
        [
            sys.executable,
            "scripts/run_research_experiment.py",
            "--preflight",
            "--workspace",
            str(inputs),
            "--research-input",
            controls["input_id"],
            str(document),
        ],
        cwd=root,
        env={**os.environ, "ALPHALATTICE_NETWORK_DISABLED": "1"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )
    assert run.returncode == 0, (run.stdout, run.stderr)
    body = json.loads(run.stdout)
    assert body["program"]["program_hash"] == preview["program"]["program_hash"]
    assert body["document"] == preview["document"]


@pytest.mark.proves("alpha_research.sector_coverage_follows_panel_axis")
def test_alpha_sector_coverage_follows_the_selected_panel_axis(monkeypatch, tmp_path):

    from alphalattice.control.product_host.research_authoring import authority, execution

    revision = fixture_digest("source universe revision")
    sector_revision = fixture_digest("source sector revision")
    manifest = SimpleNamespace(profile=SimpleNamespace(market_profile_id="fixture"))
    seen = []

    def load(selected):
        seen.append(selected)
        return manifest

    rows = {"earlier-member": "A", "retained-member": "A"}
    state = SimpleNamespace(
        current_sector_state=lambda selected: SimpleNamespace(
            sector_revision=sector_revision, sector_by_listing_id={"retained-member": "A"}
        ),
        sector_classifications=lambda ids: {key: rows[key] for key in ids if key in rows},
    )
    monkeypatch.setattr(
        execution,
        "MarketDataRepository",
        lambda _: SimpleNamespace(
            database=None,
            load_universe_manifest_revision=load,
        ),
    )
    # Execution delegates to the Panel's historical Sector reader.
    monkeypatch.setattr(authority, "FeatureStateRepository", lambda *a, **k: state)
    arguments = {
        "workspace": tmp_path,
        "market_profile_id": "fixture",
        "panel_manifest": {
            "safe_summary": {
                "lineage": {
                    "manifest_revision": revision,
                    "sector_revision": sector_revision,
                }
            }
        },
    }
    axis = ("earlier-member", "retained-member")
    labels, first = execution._sector_by_listing_id(**arguments, listing_ids=axis)
    assert labels == rows and first is not None and seen == [revision]
    assert execution._sector_by_listing_id(**arguments, listing_ids=("retained-member",)) == (
        {"retained-member": "A"},
        None,
    )
    rows["earlier-member"] = "B"
    assert execution._sector_by_listing_id(**arguments, listing_ids=axis)[1] != first
    del rows["earlier-member"]
    with pytest.raises(ValueError, match="sector_coverage_incomplete"):
        execution._sector_by_listing_id(**arguments, listing_ids=axis)


@pytest.mark.proves("composition.capacity_blocked_study_resumes")
@pytest.mark.parametrize("input_seed", ["development"], indirect=True)
def test_a_capacity_block_reopens_the_same_study_only_after_capacity_is_restored(
    inputs: Path,
) -> None:
    """An operator cap stop retains the sealed plan and requires a current recovery confirmation."""
    from alphalattice.foundation.market_data_ops.storage import world

    binding = read_research_workspace_manifest(inputs)
    source = factor_input_paths(inputs, binding.experiment_inputs[0].binding_hash)[0]
    world.admit(source / "market-data.duckdb", binding.workspace_id)
    with _session(inputs) as live:
        controls = _json(
            live, "/api/experiments/controls?experiment_kind=risk.covariance-development"
        )
        assert controls["status"] == "READY", controls
        sessions = controls["template"]["experiment"]["sessions"]
        sessions["start"] = sessions["end"]  # one real Risk formation exercises the recovery path
        plan = _json(
            live,
            "/api/experiments/plan",
            method="POST",
            payload={"experiment_document": controls["template"]},
        )
        assert plan["status"] == "PLANNED", plan
        manifest = (inputs / "research-workspace.json").read_bytes()
        _json(live, "/api/workspace/storage/cap", method="POST", payload={"storage_cap_bytes": "1"})
        run = _json(
            live,
            "/api/experiments/run",
            method="POST",
            payload={"experiment_plan_hash": plan["plan_hash"]},
        )
        task = run["task_id"]
        live.dispatcher.drain_for_tests()
        view = _json(live, "/api/tasks/recovery?task_id=" + task)
        assert view["lifecycle"] == "BLOCKED", view
        assert view["stop"]["code"] == "storage.managed_capacity_exceeded"
        assert next(a for a in view["actions"] if a["action"] == "RECOVER")["available"]
        recover = {k: v for k, v in view["next_requests"]["recover"].items() if k != "operation"}
        refused = _json(live, "/api/recover", method="POST", payload=recover)
        assert refused["failure_code"] == "storage.managed_capacity_exceeded", refused
        unchanged = _json(live, "/api/tasks/recovery?task_id=" + task)
        assert unchanged["task_record_hash"] == view["task_record_hash"]
        assert unchanged["stages"] == view["stages"]
        _json(
            live,
            "/api/workspace/storage/cap",
            method="POST",
            payload={"storage_cap_bytes": str(20 * 1024**3)},
        )
        # Restored capacity cannot authorize a changed input. The same confirmed
        # Task remains blocked until the exact input bytes are restored too.
        source = factor_input_paths(inputs, controls["input_binding_hash"])[0]
        held = source / "market-data.duckdb"
        saved = held.read_bytes()
        try:
            # Rewritten in place, the input keeps its file's identity: the verification center's
            # full proof reads its current bytes and refuses them (FileDigestTrust.identity, EV2).
            with storage.outside(held, replacing=True):  # release the Host read handle
                held.write_bytes(b"{}")
            with (
                full_content_proof(),
                pytest.raises(AuthoringError, match="input_file_tampered"),
            ):
                read_factor_bundle(inputs, controls["input_binding_hash"])
        finally:
            with storage.outside(held, replacing=True):
                held.write_bytes(saved)
        # Replaced by another file, the input is a new identity: the recovery's ordinary read
        # proves it again and refuses it.
        replacement = held.with_name(held.name + ".replacement")
        try:
            replacement.write_bytes(b"{}")
            with storage.outside(held, replacing=True):
                os.replace(replacement, held)
            changed = _json(live, "/api/recover", method="POST", payload=recover)
            assert changed["disposition"] == "REFUSED", changed
            assert "input_file_tampered" in changed["failure_code"], changed
            still = _json(live, "/api/tasks/recovery?task_id=" + task)
            assert still["task_record_hash"] == view["task_record_hash"]
            assert still["stages"] == view["stages"]
        finally:
            replacement.write_bytes(saved)
            with storage.outside(held, replacing=True):
                os.replace(replacement, held)
        resumed = _json(live, "/api/recover", method="POST", payload=recover)
        assert resumed["resumed_task_ids"] == [task], resumed
        live.dispatcher.drain_for_tests()
        finished = _json(live, "/api/tasks/recovery?task_id=" + task)
        assert finished["lifecycle"] == "SUCCEEDED", finished
        assert finished["verified_stage_count"] == finished["total_stage_count"] == 2
        assert _json(live, "/api/recover", method="POST", payload=recover)["failure_code"] == (
            "local_application.confirmation_stale"
        )
        result = _json(live, "/api/experiments/readback?task_id=" + task)
        assert result["status"] == "EXPERIMENT_PUBLISHED", result
        assert result["document"] == plan["document"]
        assert (inputs / "research-workspace.json").read_bytes() == manifest
        reused = _json(
            live,
            "/api/experiments/run",
            method="POST",
            payload={"experiment_plan_hash": plan["plan_hash"]},
        )
        assert reused["status"] == "REUSED_EXACT" and reused["publication_task_id"] == task


@pytest.mark.proves("product_host.a_hosts_own_process_hands_its_heap_to_its_exit")
@pytest.mark.parametrize(
    ("own_process", "platform", "hard", "soft_at_start"),
    [
        pytest.param(True, "darwin", 32_768, 8192, id="raises-to-os-cap"),
        pytest.param(True, "darwin", 256, 256, id="hard-limit"),
        pytest.param(True, "win32", None, None, id="windows"),
        pytest.param(False, "darwin", 32_768, 256, id="embedded"),
    ],
)
def test_only_a_hosts_own_process_hands_its_heap_to_its_exit(
    tmp_path, monkeypatch, own_process, platform, hard, soft_at_start
):
    """Serving raises the owned Host's soft limit before startup and freezes its heap at exit."""
    from alphalattice.control.product_host import serving as web_launcher
    from alphalattice.control.product_host.composition import local_web_session
    from alphalattice.kernel import resources

    order: list[str] = []
    breach_paths: list[Path | None] = []

    def current_tree(kind, *, ended=None, host_instance=None):
        assert kind == "host" and len(host_instance) == 32
        breach_paths.append(ended)
        return nullcontext()

    limits = (256, hard) if hard is not None else None
    queried = []

    def get_limit(kind):
        assert limits is not None
        queried.append(kind)
        return limits

    def set_limit(kind, requested):
        nonlocal limits
        assert kind == 8 and requested == (8192, hard)
        limits = requested

    def sysctl(name, value, *_args):
        assert name == b"kern.maxfilesperproc"
        ctypes.cast(value, ctypes.POINTER(ctypes.c_int))[0] = 8192
        return 0

    monkeypatch.setattr(resources, "sys", SimpleNamespace(platform=platform), raising=False)
    monkeypatch.setattr(ctypes, "CDLL", lambda *_a, **_k: SimpleNamespace(sysctlbyname=sysctl))
    monkeypatch.setitem(
        sys.modules,
        "resource",
        SimpleNamespace(
            RLIMIT_NOFILE=8, RLIM_INFINITY=-1, getrlimit=get_limit, setrlimit=set_limit
        ),
    )

    class Session(SimpleNamespace):
        operations = dispatcher = None

        def start(self):  # stopped while starting: the launcher's own stop, then its finally
            assert limits == ((soft_at_start, hard) if hard is not None else None)
            self.stop_host()
            return "http://127.0.0.1:12345/"

        def stop(self, **_allowance):
            order.append("stopped")

    monkeypatch.delenv(web_launcher.LAUNCH_KEY_VARIABLE, raising=False)
    monkeypatch.delenv("ALPHALATTICE_HOST_RESIDENT", raising=False)
    monkeypatch.setattr(
        local_web_session.LocalPortfolioWebSession, "from_workspace", lambda *_a, **_k: Session()
    )
    monkeypatch.setattr(web_launcher.gc, "freeze", lambda: order.append("frozen"))
    monkeypatch.setattr(spawn, "current_tree", current_tree)
    arguments = ["--workspace", str(tmp_path), "--no-browser"]
    launched = web_launcher.main(
        arguments, own_process_tree=own_process, native_threads_prepared=True
    )
    assert launched == 0
    assert queried == ([8] if own_process and hard is not None else [])
    assert order == (["stopped", "frozen"] if own_process else ["stopped"])
    assert breach_paths == ([web_launcher.ended_path(tmp_path.resolve())] if own_process else [])
