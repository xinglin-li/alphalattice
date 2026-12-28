"""Raw HTTP round trips to a live Local Web Host, every checked header exposed.

Kept apart from local_web_support's Portfolio fixtures, so a change to those fixtures does not
select every test that only sends a request.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable
from subprocess import TimeoutExpired
from time import monotonic
from typing import Any
from uuid import UUID

from alphalattice.control.product_host.composition.local_web_session import (
    LocalPortfolioWebSession,
)
from alphalattice.control.task_control.registry import DuckDbTaskControlRegistry
from alphalattice.control.workspace_runtime.mutation_gate import request_deadline
from alphalattice.interface.local_application.shown_pages import PAGE_HEADER
from alphalattice.interface.local_application.web import (
    SESSION_COOKIE,
    SESSION_HEADER,
)


class _ReadRedirects(urllib.request.HTTPRedirectHandler):
    """The launch URL's 303 is read, not followed: its cookie is the evidence."""

    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        return None


_OPENER = urllib.request.build_opener(_ReadRedirects)


def _request(
    session: LocalPortfolioWebSession,
    path: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    host: str | None = None,
    origin: str | None = None,
    omit_origin: bool = False,
    content_type: str = "application/json",
    accept: str | None = None,
    token: str | None = "valid",
    cookie: str | None = "valid",
    page: str | None = None,
    timeout: float = 30.0,
) -> tuple[int, dict[str, str], bytes]:
    """One raw HTTP round trip, with every header this service checks exposed."""

    web = session.web
    assert web is not None, "the Host serves no web application"
    application = web.application
    base = session.url.rstrip("/")
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(f"{base}{path}", data=body, method=method)
    request.add_header("Host", host or f"127.0.0.1:{web.bound_port}")
    if origin is not None:
        request.add_header("Origin", origin)
    elif method == "POST" and not omit_origin:
        request.add_header("Origin", f"http://127.0.0.1:{web.bound_port}")
    if accept is not None:
        request.add_header("Accept", accept)
    if body is not None:
        request.add_header("Content-Type", content_type)
    resolved_token = application.session_token if token == "valid" else token
    resolved_cookie = application.session_token if cookie == "valid" else cookie
    if resolved_token is not None:
        request.add_header(SESSION_HEADER, resolved_token)
    if resolved_cookie is not None:
        request.add_header("Cookie", f"{SESSION_COOKIE}={resolved_cookie}")
    if page is not None:
        request.add_header(PAGE_HEADER, page)
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read()


def _json(session: LocalPortfolioWebSession, path: str, **kwargs: Any) -> dict[str, Any]:
    status, _headers, body = _request(session, path, **kwargs)
    assert status == 200, (status, body[:400])
    return json.loads(body)


def _activation_result(
    session: LocalPortfolioWebSession,
    start: str | Callable[[float], dict[str, Any]],
    *,
    deadline: float | None = None,
) -> dict[str, Any]:
    """Admit an activation and follow its Task within one deadline."""
    from tests.portfolio_strategy_lab.cli_support import _cli

    deadline = monotonic() + 300.0 if deadline is None else deadline
    registry = session.session.task_control_registry
    remaining = deadline - monotonic()
    assert remaining > 0, with_lifecycle({}, registry, None)
    try:
        with request_deadline(deadline):
            admission = (
                _json(
                    session,
                    "/api/strategy/activate",
                    method="POST",
                    payload={"task_id": start},
                    timeout=remaining,
                )
                if isinstance(start, str)
                else start(remaining)
            )
    except TimeoutError as error:
        raise AssertionError(with_lifecycle({"request": str(error)}, registry, None)) from error
    offered = admission.get("next_requests", {}).get("status")
    task = admission.get("task_id")
    remaining = deadline - monotonic()
    assert remaining > 0, with_lifecycle(admission, registry, task)
    if offered is None:
        return admission
    assert task and offered == {"operation": "STATUS", "task_id": task}, admission
    try:
        _code, envelope, _stdout = _cli(
            session.workspace,
            "activity",
            "wait",
            "--task",
            task,
            "--max-wait",
            str(remaining),
            timeout=remaining,
        )
    except TimeoutExpired as error:
        raise AssertionError(with_lifecycle(admission, registry, task)) from error
    answer = {
        **{key: envelope[key] for key in ("status", "task_id", "failure_code") if key in envelope},
        **envelope["data"],
    }
    assert (
        answer.get("wait_event", {}).get("event") != "MAX_WAIT_REACHED" and monotonic() < deadline
    ), with_lifecycle(answer, registry, task)
    return {**answer, **answer.get("activation_result", {})}


def with_lifecycle(answer: dict, registry: DuckDbTaskControlRegistry, task: str | None) -> str:
    """A wait's answer whole, as text, beside its Task's lifecycle as Task Control holds it at
    the same instant: the lifecycle the answer read, its wait event and incident, so
    a Task read as running after it ended is told from an incident's wake."""
    held = None if task is None else registry.task(UUID(task)).lifecycle.value
    return json.dumps({"registry_lifecycle": held, "answer": answer}, indent=1, default=str)
