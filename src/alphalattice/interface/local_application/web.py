"""One loopback HTTP service in front of the local application, and no more.

The browser is a projection. It holds no filesystem path, no store handle, no
permission, no recovery authority and no number it computed itself: every value
it renders arrives as a typed fact this service read from an owner. That is the
whole security model, and everything below exists to keep it true.

**Loopback only.** The socket binds `127.0.0.1`, so there is no LAN listener to
find. Port `0` is the default: the operating system picks a free one and the
launcher prints the resulting URL, which is safer than guessing a fixed port and
racing whatever already holds it.

**One writer.** The service is the sole application authority in the process. It
holds the workspace session, the dispatcher and the Task registry; a browser tab
is a reader that can ask for commands to be admitted.

**Reads are projections; writes are commands.** `GET` returns typed facts and
never mutates. `POST` carries a typed command envelope and is checked four ways
before the application is touched at all -- `Host`, `Origin`, content type and a
per-launch session token that must arrive in both a cookie and a header. Any one
of those failing refuses before a single owner is called.

**The session is the person's.** The cookie is issued only at the launch URL, which
carries a key the Host holds in memory and prints and opens for the person; the
token is read back only by a request that already holds the cookie. A local
program that knows the port learns that a Host is here and nothing of its
workspace: every other answer needs the cookie or the client's token, and the
client's token never takes an operation only a person may take (HB).

**Nothing leaves the machine.** Assets are inlined from local files, the CSP
forbids every remote origin including `connect-src`, and there is no font,
analytics, CDN or telemetry request to make. `Cross-Origin-Opener-Policy` and
`X-Frame-Options` keep the page out of frames it did not choose.

The implementation is `http.server` from the standard library. It is the
smallest thing that can serve a handful of routes to one local browser, it adds
no dependency, and a framework here would buy routing sugar in exchange for a
supply chain.
"""

from __future__ import annotations

import base64
import html
import json
import os
import re
import secrets
import threading
import time
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext, suppress
from dataclasses import InitVar, dataclass, field, replace
from email.message import Message
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BufferedReader
from pathlib import Path
from select import select
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol, cast
from urllib.parse import parse_qs, urlencode, urlsplit

from alphalattice.capabilities.domain_contracts import telemetry_names as telemetry
from alphalattice.capabilities.domain_contracts.page_frame import page_frame
from alphalattice.capabilities.domain_contracts.project_layout import (
    RELEASE_ROUTE_COMMANDS,
    ResponseCommands,
    WorkspacePurpose,
    command_prefix,
)
from alphalattice.interface.local_application.call_span import (
    CALL_PATH,
    REQUEST_CALL,
    CallSpan,
    application,
    ended,
    operation_inputs,
    record,
    request_call,
    resolving_inputs,
    tool_fields,
)
from alphalattice.interface.local_application.cli_contract import (
    BINDING_NOTICE,
    BROWSER_LANGUAGE,
    CLIENT_HEADER,
    CONTROL_OPERATIONS,
    INSTANCE_HEADER,
    LANGUAGE_HEADER,
    MAXIMUM_REQUEST_BODY_BYTES,
    REQUEST_LANGUAGE,
    REQUEST_PROVENANCE,
    WORKBENCH_LINK_PATH,
    WORKBENCH_OPEN_PATH,
    WORKBENCH_SHOW_PATH,
    WORKSPACE_HEADER,
    WORKSPACE_PURPOSE_HEADER,
    RequestProvenance,
    command_table,
    error_projection,
    refusal_words,
    refused,
    request_provenance,
    told_by_category,
    with_binding_notice,
    worded,
)
from alphalattice.interface.local_application.failure_codes import (
    bound_failure_details,
    owner_failure_code,
    public_failure,
)
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.native_usage import (
    NativeHostProfileReader,
    native_host_scope,
)
from alphalattice.interface.local_application.shown_pages import PAGE_HEADER, PAGE_SAYS
from alphalattice.kernel.config import AGENT_HOSTS, agent_app, consume_secret
from alphalattice.kernel.door import (
    CLI_OPERATION,
    OPERATIONS_PATH,
    DoorRefusal,
    answer_bytes,
    refusal_fields,
)
from alphalattice.kernel.execution import Loop
from alphalattice.kernel.identity import integrity_sha256_browser_style

if TYPE_CHECKING:
    from socket import socket

LOOPBACK_HOST = "127.0.0.1"
BROWSER_REFUSED_PORTS: Final = frozenset(
    {1, 7, 9, 11, 13, 15, 17, 19, 20, 21, 22, 23, 25, 37, 42, 43, 53, 69, 77, 79, 87, 95}
    | {101, 102, 103, 104, 109, 110, 111, 113, 115, 117, 119, 123, 135, 137, 139, 143, 161}
    | {179, 389, 427, 465, 512, 513, 514, 515, 526, 530, 531, 532, 540, 548, 554, 556, 563}
    | {587, 601, 636, 989, 990, 993, 995, 1719, 1720, 1723, 2049, 3659, 4045, 4190, 5060}
    | {5061, 6000, 6566, 6665, 6666, 6667, 6668, 6669, 6679, 6697, 10080}
)
"""The ports Chromium refuses to load (`ERR_UNSAFE_PORT`). Windows may assign one to a
port-0 bind, as the staged gate met at 1720, and the Workbench would not open."""
BROWSER_SAFE_REBINDS: Final = 16
"""How many refused ports one bind holds while it asks for another, before it keeps one."""
INGRESS_CAPACITY: Final = 32
"""Routed requests one Host runs at once: a browser's six connections, three Analysts and the
lead each in a long wait, with room to spare. Work past it is refused, never queued."""
CONNECTION_SLOTS: Final = 2 * INGRESS_CAPACITY
"""Connections the Host serves at once, each on its own thread until it ends or its handler's
idle timeout closes it: one past them is answered busy and closed, so connections cannot grow
its threads without bound."""
SESSION_COOKIE = "alphalattice_local_session"
"""Cookie-name prefix; browsers share cookies across ports on one loopback host."""
SESSION_HEADER = "X-Alphalattice-Session"
LAUNCH_PATH = "/launch"
"""The one route that issues the session cookie, with the Host's launch key."""
LIVENESS_PATH: Final = "/api/liveness"
"""A loopback probe answers only for this Host instance."""
REOPEN_FROM_LAUNCH_URL = "REOPEN_FROM_LAUNCH_URL"
"""The way on from a refused session: open the launch URL the Host printed."""
OPEN_THE_WORKBENCH: Final = catalog_words()["host.open_the_workbench"]["en"]
"""The step after a launch with `--no-browser`, and in each agent Session's first answer
(`workbench`): the person watches the Workbench."""
OPEN_THE_REPORT: Final = catalog_words()["host.open_the_report"]["en"]
"""The step with a completed Goal's link: its report opens there, and the reply ends with it."""


"""The token travels in both a cookie and a header.

A cookie alone is sent by the browser on any cross-site form post, which is the
forgery this is here to stop. A header alone survives, but only same-origin
script can set it -- so requiring both means a page on another origin can supply
at most one of them.
"""


_DATED_REPORT: Final = (
    "review_publication_hash",
    "update_task_id",
    "update_publication_hash",
    "position_basis",
)
"""What a reference names when it is a day's reviewed positions, as the Workbench opens them."""


def _names_a_dated_report(closed: Mapping[str, Any]) -> bool:
    """Whether a closed Goal's own references name a reviewed day, whose report its page opens."""
    rows = (closed.get("report") or {}).get("references") or ()
    return any(all(row["reference"]["request"].get(name) for name in _DATED_REPORT) for row in rows)


def session_cookie_name(port: int) -> str:
    """Return the cookie name scoped to one loopback service port."""
    return f"{SESSION_COOKIE}_{port}"


# A content-hashed asset never changes under its path.
IMMUTABLE_CACHE = "public, max-age=31536000, immutable"
CONTENT_SECURITY_POLICY = "; ".join(
    (
        "default-src 'none'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self' data:",
        "font-src 'self'",
        "connect-src 'self'",
        "frame-src 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
        "base-uri 'none'",
        "object-src 'none'",
    )
)
"""`default-src 'none'` and then only what the page actually uses.

`connect-src 'self'` is the load-bearing one: it is what makes "no telemetry" a
property of the page rather than a promise about its author. `frame-src 'self'` lets the
Workbench show a day's report, the one answer that lets itself be framed (`framed`).
"""


class LocalWebError(ValueError):
    """Stable refusal for a malformed or unauthorised local request."""

    def __init__(self, reason: str, *, next_action: str | None = None):
        """Carry a safe refusal reason and optional recovery action."""
        super().__init__(reason)
        self.next_action = next_action


@dataclass(frozen=True, slots=True)
class Route:
    """One method, one path, one handler, and whether it may write."""

    method: str
    path: str
    handler: Callable[[Mapping[str, list[str]], dict[str, Any]], object]
    mutates: bool = False
    external_client: bool = False
    session: bool = False
    """A browser-only read, such as the one that hands the Workbench its session token."""
    otlp: tuple[str, str] | None = None
    """Native signal and catalog workspace id, supplied together by the serving Host."""
    traced: bool = True
    """Whether a client's call opens a step span; a call's own end opens none."""
    workspace_admission: bool = True
    """Whether the transport admits this route before calling its handler."""
    control: bool = False
    """A stop, cancel or a call's end: never held behind the ingress capacity."""

    def admits_read(self, operation: object, declared_reads: Collection[str]) -> bool:
        """Recognize a registered read or the bounded carrier at its authenticated door."""
        return isinstance(operation, str) and (
            operation in declared_reads
            or (
                self.external_client and self.path == OPERATIONS_PATH and operation == CLI_OPERATION
            )
        )


@dataclass(frozen=True, slots=True)
class LocalWebResponse:
    """Encoded HTTP answer with route-specific security and cache policies."""

    status: HTTPStatus
    body: bytes
    content_type: str
    content_security_policy: str | None = None
    cache_control: str | None = None
    location: str | None = None
    """Where a redirect sends the browser (the launch route only)."""
    told: Callable[[], None] | None = field(default=None, compare=False, repr=False)
    """Run once the client has this answer: what it told the client's session."""
    framed: bool = False
    """Whether this origin's own pages may frame the answer; no other origin ever may."""
    """How long a browser may keep this response; `None` is `no-store`.

    Every API answer and the host page are `no-store`: the product's state is
    read from its owners, never from a cache. An asset served under its
    content-hashed path is the one exception: its bytes cannot
    change under that path, so it is `immutable` for a year and a warm load
    fetches nothing.
    """
    """A route-specific policy, when the default one would break the artifact.

    Used by the report routes alone: a sealed report page carries its stylesheet
    inline, and `style-src 'self'` forbids that. The answer is not to relax the
    policy for the whole service -- it is to let that response name the exact
    style it contains, by hash.
    """

    @classmethod
    def report(cls, workspace: Path, sealed_html: str) -> LocalWebResponse:
        """Serve a saved report with its workspace frame and exact style policy."""
        page = page_frame(workspace, sealed_html)
        return cls(
            HTTPStatus.OK,
            page.encode("utf-8"),
            "text/html; charset=utf-8",
            content_security_policy=report_policy(page),
        )


@dataclass(frozen=True, slots=True)
class AdmittedRequest:
    """A request that passed every check that can be made without its body.

    Carried rather than recomputed: the handler reads exactly `content_length`
    bytes and hands this back, so the route that was authorised and the route
    that runs cannot be two different routes.
    """

    route: Route | None
    asset: tuple[bytes, str, str | None] | None
    query: Mapping[str, list[str]]
    content_length: int
    issues_session: bool
    launch: bool = False
    provenance: RequestProvenance | None = None
    trace: tuple[tuple[str, str], ...] = ()
    otlp_type: str = "application/json"
    otlp_encoding: str = "identity"
    """The W3C `traceparent` and `baggage` headers the client sent, for its step's span."""
    language: Literal["en", "zh"] = "en"
    browser_language: Literal["en", "zh"] | None = None
    call: CallSpan | None = None
    """The CLI invocation an external request comes from, whose span its step is under."""
    page_says: str | None = field(default=None, repr=False)
    """What a page of the Workbench says it shows (`shown_pages`); no log or refusal repeats it."""
    mcp_fields: tuple[str, ...] | None = None
    app: str | None = None
    """The app the MCP connection named, used only on an observed request."""


TRACE_HEADERS: Final = ("traceparent", "baggage")


@contextmanager
def _step(
    route: Route,
    operation: object,
    admitted: AdmittedRequest,
    payload: Mapping[str, Any],
    *,
    traced: bool,
) -> Iterator[None]:
    """One span for a client's step or a write, in the trace its headers name, acting for the
    agent session and goal it names; a polling read opens none. The history, and with it the SDK,
    is imported only for a traced step."""
    if not traced:
        yield
        return
    from alphalattice.foundation.data_layer.calls import (  # lazy: Host call state
        tracking_price_reads,
    )
    from alphalattice.foundation.data_layer.history import step  # lazy: the Host's, never the CLI's
    from alphalattice.foundation.data_layer.history_runtime import (  # lazy: Host call state
        remember_call_inputs,
    )

    table = command_table()
    if isinstance(operation, str) and operation in table["fields"]:
        named = operation
    else:
        named = "unknown" if operation is not None or route.path == OPERATIONS_PATH else route.path
    who = admitted.provenance or RequestProvenance()
    fields = {
        telemetry.OPERATION: named,
        telemetry.ROUTE: f"{route.method} {route.path}",
        telemetry.PRICE_READ_TRACKED: "1",
    }
    app = admitted.app if admitted.call is None else None
    command = "" if admitted.call is None else admitted.call.command
    observes = app is not None or named in table["commands"].get(command, ())
    if app is not None:
        command = next(
            (form for form, ops in table["commands"].items() if named in ops),
            "",
        )
        fields |= {
            telemetry.AGENT_APP: who.vendor or app,
            telemetry.COMMAND: command or named,
        }
    with (
        step(
            telemetry.SPAN_HOST_REQUEST,
            dict(admitted.trace),
            caller=None if who.session is None else ("agent", who.session),
            goal=who.goal_id,
            **fields,
        ) as attribute,
        tracking_price_reads() as prices,
    ):
        resolved: dict[str, Any] = {}
        try:
            if observes:
                with resolving_inputs(payload, named) as resolved:
                    yield
            else:
                yield
        finally:
            if attribute is not None and prices.days is not None:
                attribute(telemetry.PRICE_READ_FIRST, prices.days[0].isoformat())
                attribute(telemetry.PRICE_READ_LAST, prices.days[1].isoformat())
            if resolved or (app is not None and attribute is not None):
                from alphalattice.foundation.data_layer.admit import secrets_in  # lazy: policy

                requested = (
                    payload
                    if admitted.mcp_fields is None
                    else {
                        field: payload[field] for field in admitted.mcp_fields if field in payload
                    }
                )
                inputs = operation_inputs(
                    command,
                    named,
                    requested,
                    agent=app is not None or who.vendor is not None,
                    resolved=resolved,
                    scan=secrets_in,
                )
                if admitted.call is not None:
                    remember_call_inputs(
                        admitted.call.trace,
                        admitted.call.span,
                        {
                            name: value
                            for name, value in inputs["values"].items()
                            if name in resolved
                        },
                    )
                elif attribute is not None:
                    if admitted.mcp_fields is not None:
                        inputs["left_out"] = sorted(
                            set(inputs["left_out"])
                            | (set(admitted.mcp_fields) - inputs["values"].keys())
                        )
                    attribute(
                        telemetry.CALL_INPUTS,
                        json.dumps(inputs, ensure_ascii=False, separators=(",", ":")),
                    )


DEFAULT_IDLE_TIMEOUT_SECONDS: Final = 900

LAUNCH_KEY_VARIABLE = "ALPHALATTICE_LAUNCH_KEY"
"""Where a detached launch hands the Host the launch key it made (`web_launcher`)."""


def _launch_key() -> str:
    handed = consume_secret(LAUNCH_KEY_VARIABLE)
    return (handed.reveal() if handed is not None else None) or secrets.token_urlsafe(32)


@dataclass
class LocalWebApplication:
    """Routing, authorisation and encoding. It owns no domain logic.

    Handlers receive parsed query values and a parsed JSON payload and return
    plain data; this class turns that into bytes and headers. Anything that
    needed a store, a path or a lock would have to be given one, and nothing here
    can give one.
    """

    session_token: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    launch_key: str = field(default_factory=_launch_key, repr=False)
    """Held in memory and put only in the launch URL; never on disk or in an answer. A detached
    launch makes it and hands it over in `LAUNCH_KEY_VARIABLE`, taken from the environment once."""
    page_seen: float = field(default=float("-inf"), init=False, repr=False)
    """When a page holding this Host's own session last asked it for anything."""
    offered: set[tuple[str, str]] = field(default_factory=set, init=False, repr=False)
    """The agent Sessions whose first answer offered the Workbench, once each per run."""
    offer_keys: set[str] = field(default_factory=set, init=False, repr=False)
    """The launch keys those offers carry: each opens the Workbench once, never the Host's key."""
    used_keys: set[str] = field(default_factory=set, init=False, repr=False)
    """Those keys once spent: pressed again, a link opens its page to the browser already signed
    in, and to no other."""
    _offers: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    external_token: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    external_instance: str = field(default_factory=lambda: secrets.token_hex(16))
    external_workspace_id: str | None = None
    workspace: Path | None = field(default=None, repr=False)
    workspace_purpose: WorkspacePurpose | None = None
    workbench_session: Callable[[RequestProvenance, str | None], bool] | None = field(
        default=None, repr=False
    )
    call_option_fields: InitVar[Callable[[str], Collection[str]] | None] = None
    mcp_tool_fields: Callable[[str], Collection[str]] | None = field(default=None, repr=False)
    cookie_name: str = field(default=SESSION_COOKIE, init=False, repr=False)
    routes: dict[tuple[str, str], Route] = field(
        default_factory=lambda: {
            ("POST", CALL_PATH): Route(
                "POST", CALL_PATH, ended, external_client=True, traced=False, control=True
            )
        }
    )
    """Each method and path's handler; a CLI call's end is the Host's own, before any other."""
    assets: dict[str, tuple[bytes, str, str | None]] = field(default_factory=dict)
    allowed_hosts: frozenset[str] = frozenset()
    refusals: int = 0
    served: int = 0
    admission: Callable[[Callable[[], object], bool], object] | None = field(
        default=None, repr=False
    )
    request_scope: Callable[[], AbstractContextManager[None]] = field(
        default=nullcontext, repr=False
    )
    native_hosts: NativeHostProfileReader | None = field(default=None, repr=False)
    wake_delivery: Callable[[str, str | None], dict[str, object] | None] | None = field(
        default=None, repr=False
    )
    session_asking: Callable[[str, str | None], AbstractContextManager[None]] | None = field(
        default=None, repr=False
    )
    """Held around each request of a Codex session until its answer is sent."""
    session_told: Callable[[str, dict[str, Any], str | None], Callable[[], None] | None] | None = (
        field(default=None, repr=False)
    )
    """What an answer tells the Codex session that asked, to settle once it is sent."""
    person_words: (
        Callable[[str, str], tuple[dict[str, object], Callable[[], None]] | None] | None
    ) = field(default=None, repr=False)
    """What the person said of finished work that no app's session was told of yet, by the vendor
    and the session that asks: the fields its answer carries, and the step that records it."""
    ingress: threading.BoundedSemaphore = field(
        default_factory=lambda: threading.BoundedSemaphore(INGRESS_CAPACITY), init=False, repr=False
    )
    """The routed requests running at once; a stop or cancel takes no place in it."""
    withheld: Callable[[], dict[str, object]] | None = field(default=None, repr=False)
    """While set, every path with no route or asset is refused with this refusal, not as
    unknown: a Host that serves only its upgrade's routes says why, with its progress."""

    def __post_init__(self, call_option_fields: Callable[[str], Collection[str]] | None) -> None:
        """Bind the command parser to the default call-end route when one is supplied."""
        if call_option_fields is not None and (route := self.routes.get(("POST", CALL_PATH))):
            self.routes[("POST", CALL_PATH)] = replace(
                route, handler=partial(ended, option_fields=call_option_fields)
            )

    def route(
        self,
        method: str,
        path: str,
        *,
        mutates: bool = False,
        external_client: bool = False,
        session: bool = False,
        otlp: tuple[str, str] | None = None,
        traced: bool = True,
        workspace_admission: bool = True,
        control: bool = False,
    ) -> Callable[
        [Callable[[Mapping[str, list[str]], dict[str, Any]], object]],
        Callable[[Mapping[str, list[str]], dict[str, Any]], object],
    ]:
        """Register a handler under one method, path, and access policy.

        Args:
            method: The HTTP method.
            path: The exact route path.
            mutates: Whether the handler may write product state.
            external_client: Whether the external client may call it.
            session: Whether a read is browser-only and accepts the session cookie
                alone as its credential (the session read hands that browser its token).
            otlp: Native signal and the Host's catalog workspace id, separate from its header key.
            traced: Whether a client's call opens a step span (a call's own end does not).
            workspace_admission: Whether the transport handles workspace admission for the route.
            control: Whether the route stops or cancels work, never held behind the capacity.

        Returns:
            A decorator that records the handler without changing it.
        """

        def register(
            handler: Callable[[Mapping[str, list[str]], dict[str, Any]], object],
        ) -> Callable[[Mapping[str, list[str]], dict[str, Any]], object]:
            self.routes[(method, path)] = Route(
                method=method,
                path=path,
                handler=handler,
                mutates=mutates,
                external_client=external_client,
                session=session,
                otlp=otlp,
                traced=traced,
                workspace_admission=workspace_admission,
                control=control,
            )
            return handler

        return register

    def add_asset(
        self, path: str, body: bytes, content_type: str, *, immutable: bool = False
    ) -> None:
        """Register an asset for local serving.

        A content-hashed path may be immutable; a plain path remains no-store
        so an older link reads the current build.

        Args:
            path: The served asset path.
            body: The asset bytes.
            content_type: The response media type.
            immutable: Whether the path binds the asset's content hash.
        """
        self.assets[path] = (body, content_type, IMMUTABLE_CACHE if immutable else None)

    # ------------------------------------------------------------- security

    def _authorised(
        self,
        *,
        method: str,
        headers: Mapping[str, str],
        mutates: bool,
        external_client: bool = False,
        session: bool = False,
        otlp: bool = False,
    ) -> str | None:
        """Return a refusal reason, or `None` when the request may proceed.

        Checked in the order a hostile request fails fastest, and *before* any
        handler runs -- an authorisation check after the application has been
        touched is not an authorisation check.
        """
        host = (headers.get("Host") or "").split(",")[0].strip()
        if host not in self.allowed_hosts:
            return "local_web.host_not_allowed"
        origin = headers.get("Origin")
        if origin is not None:
            allowed = {f"http://{value}" for value in self.allowed_hosts}
            if origin not in allowed:
                return "local_web.origin_not_allowed"
        if external_client:
            if origin is not None:
                return "local_web.external_browser_origin_not_admitted"
            if self.external_workspace_id is None:
                return "local_web.external_client_not_admitted"
            if (
                headers.get(WORKSPACE_HEADER) != self.external_workspace_id
                or headers.get(INSTANCE_HEADER) != self.external_instance
            ):
                return "local_web.external_workspace_or_instance_mismatch"
            token = headers.get(CLIENT_HEADER, "")
            if not token or not secrets.compare_digest(
                token.encode(), self.external_token.encode()
            ):
                return "local_web.external_token_invalid"
            if mutates and headers.get("Content-Type", "").split(";")[0].strip().lower() not in (
                {"application/json", "application/x-protobuf"} if otlp else {"application/json"}
            ):
                return "local_web.content_type_not_json"
            return None
        if not mutates:
            if session:
                # The session read hands its token to the browser the Host opened,
                # which holds the cookie the launch URL set; no one else has it.
                cookie = _cookie(headers.get("Cookie"), self.cookie_name)
                if cookie is None:
                    # Explicit local clients from before port-scoping may still present
                    # the exact session secret. Browser launches never set this shared name.
                    cookie = _cookie(headers.get("Cookie"), SESSION_COOKIE)
                if cookie is None:
                    return "local_web.session_token_absent"
                if not secrets.compare_digest(cookie.encode(), self.session_token.encode()):
                    return "local_web.session_token_invalid"
            return None
        # Everything below is for writes only.
        if origin is None:
            # A same-origin fetch sends `Origin` for POST. Its absence on a
            # mutation is the signature of a form post from somewhere else.
            return "local_web.origin_absent_on_mutation"
        content_type = (headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if content_type != "application/json":
            # Deliberately narrow: the three form encodings are exactly what a
            # cross-site form can send without script.
            return "local_web.content_type_not_json"
        cookie = _cookie(headers.get("Cookie"), self.cookie_name)
        if cookie is None:
            # Keep same-token local clients compatible; never accept a different token.
            cookie = _cookie(headers.get("Cookie"), SESSION_COOKIE)
        supplied = headers.get(SESSION_HEADER)
        if cookie is None or supplied is None:
            return "local_web.session_token_absent"
        if not (
            secrets.compare_digest(cookie, self.session_token)
            and secrets.compare_digest(supplied, self.session_token)
        ):
            return "local_web.session_token_invalid"
        return None

    def _signed_in(self, headers: Mapping[str, str]) -> bool:
        """Whether the request holds the cookie the launch URL set."""
        held = headers.get("Cookie")
        cookie = _cookie(held, self.cookie_name) or _cookie(held, SESSION_COOKIE) or ""
        return secrets.compare_digest(cookie.encode(), self.session_token.encode())

    def knows(self, headers: Mapping[str, str]) -> bool:
        """Whether an answer may speak of the workspace: to its own browser, or its client."""
        token = headers.get(CLIENT_HEADER, "")
        return self._signed_in(headers) or secrets.compare_digest(
            token.encode(), self.external_token.encode()
        )

    # -------------------------------------------------------------- serving

    def preflight(
        self, *, method: str, target: str, headers: Mapping[str, str]
    ) -> AdmittedRequest | LocalWebResponse:
        """Everything decidable before a byte of the body is read.

        Route, `Host`, `Origin`, content type, session, CSRF and the declared
        length are all properties of the request line and its headers. Checking
        them here is what makes the bound real: a refusal costs one response,
        and the announced body is never read, never decoded and never allocated.
        """
        parsed = urlsplit(target)
        path = parsed.path
        if method == "GET" and path == LAUNCH_PATH:
            return self._launch(parsed.query, headers)
        asset = self.assets.get(path) if method == "GET" else None
        liveness = method == "GET" and path == LIVENESS_PATH
        route = self.routes.get((method, path))
        signed_in = self._signed_in(headers)
        if asset is not None and route is not None:
            # The shell: its route says which workspace this is, to the signed-in browser alone.
            asset, route = (None, route) if signed_in else (asset, None)
        if asset is None and not liveness and route is None and self.withheld is None:
            return self._refuse(HTTPStatus.NOT_FOUND, "local_web.route_unknown")
        mutates = bool(route and route.mutates)
        # Anonymous GETs are the static Workbench shell and assets, plus the instance probe.
        # Even the temporary upgrade Host's withheld reply may describe workspace progress.
        read_needs_session = asset is None and not liveness and not mutates
        external = bool(route and route.external_client)
        client_read = (
            read_needs_session and not (route and route.session) and CLIENT_HEADER in headers
        )
        refusal = self._authorised(
            method=method,
            headers=headers,
            mutates=mutates,
            external_client=external or client_read,
            session=read_needs_session,
            otlp=bool(route and route.otlp),
        )
        if refusal is not None:
            self.refusals += 1
            return self._refuse(
                HTTPStatus.FORBIDDEN,
                refusal,
                next_action=REOPEN_FROM_LAUNCH_URL if read_needs_session and not external else None,
            )
        if liveness:
            return LocalWebResponse(
                HTTPStatus.OK,
                json.dumps({"status": "HOST_HERE", "instance": self.external_instance}).encode(),
                "application/json; charset=utf-8",
            )
        if signed_in:
            self.page_seen = time.monotonic()
        if asset is None and route is None and self.withheld is not None:
            withheld = self.withheld()
            refused = self._refuse(HTTPStatus.SERVICE_UNAVAILABLE, str(withheld["failure_code"]))
            body = json.dumps(json.loads(refused.body) | withheld).encode("utf-8")
            return LocalWebResponse(refused.status, body, refused.content_type)
        declared = (headers.get("Content-Length") or "0").strip()
        if not declared.isdigit():
            # `isdigit` rejects the whole malformed family in one test: a sign,
            # a space, a decimal point, a second value from a duplicated header.
            self.refusals += 1
            return self._refuse(HTTPStatus.BAD_REQUEST, "local_web.content_length_invalid")
        content_length = int(declared)
        if content_length > MAXIMUM_REQUEST_BODY_BYTES:
            self.refusals += 1
            return self._refuse(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                f"local_web.body_too_large:{MAXIMUM_REQUEST_BODY_BYTES}",
            )
        try:
            # An external client may name its agent session and a goal (OP13).
            provenance = request_provenance(headers) if external else None
            call = request_call(headers) if external else None
            app = application(headers) if external else None
            fields = (
                tool_fields(headers, self.mcp_tool_fields)
                if app is not None and self.mcp_tool_fields is not None
                else None
            )
            if call is not None and fields is not None:
                call = replace(call, tool_fields=fields)
        except ValueError as error:
            self.refusals += 1
            return self._refuse(HTTPStatus.BAD_REQUEST, str(error))
        language: Literal["en", "zh"] = "zh" if headers.get(LANGUAGE_HEADER) == "zh" else "en"
        return AdmittedRequest(
            route=route,
            asset=asset,
            query=parse_qs(parsed.query),
            content_length=content_length,
            # The session cookie is issued at the launch URL alone (`_launch`).
            issues_session=False,
            provenance=provenance,
            language=language if external else "en",
            browser_language=language if route is not None and not external else None,
            call=call,
            page_says=headers.get(PAGE_HEADER) if signed_in else None,
            app=app,
            mcp_fields=fields,
            trace=tuple(  # header names are case-insensitive; a client may send `Traceparent`
                (name.lower(), value)
                for name, value in headers.items()
                if name.lower() in TRACE_HEADERS
            ),
            otlp_type=headers.get("Content-Type", "").split(";")[0].strip().lower(),
            otlp_encoding=headers.get("Content-Encoding", "identity").strip().lower(),
        )

    def _launch(self, query: str, headers: Mapping[str, str]) -> AdmittedRequest | LocalWebResponse:
        """The launch URL: with the Host's key, the session cookie and the page.

        The key reaches only the browser the Host opened (and the person who reads
        the printed URL); the answer sets the cookie and sends the browser on to
        the Workbench, which reads its token with that cookie. A link the Host offered
        and a browser spent opens again for the browser that holds the session, and
        sets nothing there. Any other key, or none, is refused with the way on.
        """
        refusal = self._authorised(method="GET", headers=headers, mutates=False)
        keys = parse_qs(query).get("key", [])
        key = keys[0] if refusal is None and len(keys) == 1 else None
        opens = key is not None and (
            secrets.compare_digest(key.encode(), self.launch_key.encode()) or self._spent_offer(key)
        )
        if refusal is None and not opens and not (key and self._opens_again(key, headers)):
            refusal = "local_web.launch_key_invalid"
        if refusal is not None:
            self.refusals += 1
            return self._refuse(HTTPStatus.FORBIDDEN, refusal, next_action=REOPEN_FROM_LAUNCH_URL)
        return AdmittedRequest(
            route=None,
            asset=None,
            query={},
            content_length=0,
            issues_session=opens,
            launch=True,
        )

    def page_open(self) -> bool:
        """Whether the Workbench is open in a browser: its page asks at least this often."""
        return time.monotonic() - self.page_seen < PAGE_QUIET_SECONDS

    def workbench_link(self, _query: Mapping[str, list[str]], _payload: dict[str, Any]) -> object:
        """Answer an authenticated local client with one fresh Workbench offer."""
        with self._offers:
            return {"status": "WORKBENCH_LINK", "workbench": self._mint_workbench_offer()}

    def _mint_workbench_offer(self, closing: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Mint the link under the offer lock and bind any sealed Goal's address."""
        host = next(host for host in self.allowed_hosts if host.startswith(LOOPBACK_HOST))
        key = secrets.token_urlsafe(32)
        self.offer_keys.add(key)
        url = f"http://{host}{LAUNCH_PATH}?key={key}"
        offer = {"launch_url": url, "words": OPEN_THE_WORKBENCH}
        if closing is not None:
            offer["launch_url"] += "#" + urlencode({"follow": "goal:" + str(closing["goal_id"])})
            offer["goal_hash"] = closing["goal_hash"]
            if _names_a_dated_report(closing):
                offer["words"] = OPEN_THE_REPORT
        return offer

    def _offer_workbench(
        self, answer: object, provenance: RequestProvenance | None, *, operation: str | None = None
    ) -> object:
        """Offer this Session's first view and its sealed Goal, each with a one-use key.

        A daily Session works on a Host already serving and never sees `serve`'s launch line, so
        the first answer after it opens or takes a Goal carries `workbench`: OPEN_THE_WORKBENCH's
        words and a one-use launch link. The Host's own launch key never leaves its line.

        Completion is identified by operation and status, never a nested report.
        Its new key stays one-use even when the first key was spent.
        The fragment follows that closed Goal. Where it names a day's reviewed positions the page
        opens their report by itself, and the words end the reply there; any other Goal keeps
        the start's words. goal_hash binds its sealed revision.
        Other repeated reads keep the existing no-key behavior.
        """
        if (
            provenance is None
            or not provenance.vendor
            or not provenance.session
            or not isinstance(answer, dict)
            or self.workbench_session is None
        ):
            return answer
        session = (provenance.vendor, provenance.session)
        closing = operation == "GOAL_SUBMIT" and answer.get("status") == "COMPLETE"
        if (session in self.offered and not closing) or not any(
            host.startswith(LOOPBACK_HOST) for host in self.allowed_hosts
        ):
            return answer
        named = answer.get("goal_id") if closing else provenance.goal_id
        if not self.workbench_session(provenance, str(named) if named is not None else None):
            return answer
        with self._offers:
            if session in self.offered and not closing:
                return answer
            self.offered.add(session)
            offer = self._mint_workbench_offer(answer if closing else None)
        return {**answer, "workbench": offer}

    def _with_person_words(
        self, answer: object, who: RequestProvenance | None
    ) -> tuple[object, Callable[[], None] | None]:
        """The answer with what the person said of finished work, where its command shows that to
        its session and no session was told of it yet; and the step that records the telling."""
        if self.person_words is None or who is None or not who.hears_person:
            return answer, None
        if not (who.vendor and who.session) or not isinstance(answer, dict):
            return answer, None
        said = self.person_words(who.vendor, who.session)
        return (answer, None) if said is None else ({**answer, **said[0]}, said[1])

    def _spent_offer(self, key: str) -> bool:
        """Whether a key is an offered launch key, spent as it opens the Workbench once."""
        with self._offers:
            found = next(
                (k for k in self.offer_keys if secrets.compare_digest(k.encode(), key.encode())),
                None,
            )
            if found is not None:
                self.offer_keys.discard(found)
                self.used_keys.add(found)
        return found is not None

    def _opens_again(self, key: str, headers: Mapping[str, str]) -> bool:
        """Whether a spent link is pressed again in the browser that already holds the session."""
        with self._offers:
            spent = [secrets.compare_digest(k.encode(), key.encode()) for k in self.used_keys]
        return any(spent) and (
            self._authorised(method="GET", headers=headers, mutates=False, session=True) is None
        )

    def dispatch(self, admitted: AdmittedRequest, body: bytes) -> LocalWebResponse:
        """Run the route that preflight authorised, over the body it bounded."""
        with nullcontext() if self.native_hosts is None else native_host_scope(self.native_hosts):
            return self._dispatch(admitted, body)

    def _dispatch(self, admitted: AdmittedRequest, body: bytes) -> LocalWebResponse:
        if admitted.launch:
            return LocalWebResponse(
                HTTPStatus.SEE_OTHER,
                b"",
                "text/plain; charset=utf-8",
                location="/workbench.html",
            )
        if admitted.asset is not None:
            self.served += 1
            content, content_type, cache_control = admitted.asset
            return LocalWebResponse(
                HTTPStatus.OK, content, content_type, cache_control=cache_control
            )
        route = admitted.route
        if route is None:  # pragma: no cover - preflight admits one or the other
            return self._refuse(HTTPStatus.NOT_FOUND, "local_web.route_unknown")
        payload: dict[str, Any] = {}
        if route.otlp:
            from alphalattice.foundation.data_layer.telemetry import decode  # lazy: Host ingest

            try:
                profiles = (
                    {}
                    if self.native_hosts is None
                    else {
                        host: sent
                        for host in AGENT_HOSTS
                        if (sent := self.native_hosts(host).telemetry)
                    }
                )
                payload = {
                    "rows": decode(
                        route.otlp[0],
                        body,
                        admitted.otlp_type,
                        workspace_id=route.otlp[1],
                        native_hosts=profiles,
                        encoding=admitted.otlp_encoding,
                        maximum=MAXIMUM_REQUEST_BODY_BYTES,
                    ),
                    "content_type": admitted.otlp_type,
                }
            except ValueError:
                return self._refuse(HTTPStatus.BAD_REQUEST, "agent_telemetry.payload_invalid")
        elif body:
            try:
                decoded = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return self._refuse(HTTPStatus.BAD_REQUEST, "local_web.body_not_json")
            if not isinstance(decoded, dict):
                return self._refuse(HTTPStatus.BAD_REQUEST, "local_web.body_not_an_object")
            payload = decoded
        operation = payload.get("operation")
        # Work past the capacity is refused, never queued, so no handler waits on another and a
        # stop or cancel, which takes no place, is never behind it.
        control = route.control or (
            route.path == OPERATIONS_PATH
            and isinstance(operation, str)
            and operation in CONTROL_OPERATIONS
        )
        held = not control
        if held and not self.ingress.acquire(blocking=False):
            return self._refuse(HTTPStatus.SERVICE_UNAVAILABLE, "local_web.ingress_full")
        try:
            return self._dispatch_route(admitted, route, payload, operation)
        finally:
            if held:
                self.ingress.release()

    @staticmethod
    def _tracked_session(admitted: AdmittedRequest) -> tuple[str, str] | None:
        """The Codex session whose own request this is; its telemetry and call records are not."""
        route, who = admitted.route, admitted.provenance
        if route is None or route.path == CALL_PATH or route.otlp or who is None:
            return None
        if who.vendor and who.session and agent_app(who.vendor).behavior.track_session_requests:
            return who.session, who.vendor
        return None

    def asking(self, admitted: AdmittedRequest) -> AbstractContextManager[None]:
        """The session's request, from its arrival until its answer is sent."""
        session = self._tracked_session(admitted)
        if session is None or self.session_asking is None:
            return nullcontext()
        return self.session_asking(*session)

    def _dispatch_route(
        self, admitted: AdmittedRequest, route: Route, payload: dict[str, Any], operation: Any
    ) -> LocalWebResponse:
        scope = REQUEST_PROVENANCE.set(admitted.provenance)
        language = REQUEST_LANGUAGE.set(admitted.language)
        browser_language = BROWSER_LANGUAGE.set(admitted.browser_language)
        page_says = PAGE_SAYS.set(admitted.page_says)
        called = REQUEST_CALL.set(admitted.call)
        route_commands = RELEASE_ROUTE_COMMANDS.set(
            ResponseCommands(
                agent=admitted.provenance is not None and admitted.provenance.vendor is not None
            )
        )
        notice = BINDING_NOTICE.set(None)
        wake_fields: dict[str, object] = {}
        recorded: Callable[[], None] | None = None
        try:
            who = admitted.provenance
            reflection_read = operation == "REFLECTION_READ"
            if (
                not reflection_read
                and self.wake_delivery is not None
                and who is not None
                and agent_app(who.vendor).behavior.track_session_requests
                and who.session is not None
                and route.path != CALL_PATH
                and not route.otlp
                and (delivery := self.wake_delivery(who.session, who.vendor)) is not None
            ):
                wake_fields["wake_delivery"] = delivery
            action = partial(route.handler, admitted.query, payload)
            writes = route.mutates and not route.admits_read(operation, command_table()["reads"])
            if self.admission is not None and route.workspace_admission:
                action = partial(self.admission, action, writes)
            if (
                not reflection_read
                and admitted.call is not None
                and route.traced
                and not route.otlp
            ):
                record(admitted.call, admitted.provenance)
            traced = (
                not reflection_read
                and route.traced
                and not route.otlp
                and (route.external_client or writes)
            )
            with _step(route, operation, admitted, payload, traced=traced):
                answer = with_binding_notice(action())
                if (
                    not reflection_read
                    and not route.otlp
                    and not payload.get("committee_key")
                    and "committee_key" not in admitted.query
                    and route.path
                    not in {
                        CALL_PATH,
                        WORKBENCH_LINK_PATH,
                        WORKBENCH_OPEN_PATH,
                        WORKBENCH_SHOW_PATH,
                        "/api/client/session/event",
                    }
                ):
                    answer = self._offer_workbench(answer, admitted.provenance, operation=operation)
                    answer, recorded = self._with_person_words(answer, admitted.provenance)
        except LocalWebError as error:
            return self._refuse(
                HTTPStatus.BAD_REQUEST,
                public_failure(error, "local_application.request_refused"),
                next_action=error.next_action,
                fields=wake_fields,
            )
        except Exception as error:
            # Refusal identity belongs to the owner, not to ValueError's inheritance.
            code = owner_failure_code(error)
            if code is not None:
                # An owner that names what it refused for (a resource left open) says so; its
                # prose, which can hold paths, stays in the Host's log.
                named = getattr(error, "resource", None)
                resource = {"resource": named} if isinstance(named, str) else {}
                return self._refuse(
                    HTTPStatus.BAD_REQUEST,
                    code,
                    door=error if isinstance(error, DoorRefusal) else None,
                    fields={**resource, **wake_fields},
                )
            if isinstance(error, (ValueError, KeyError)):
                code = public_failure(error, "local_application.request_refused")
                return self._refuse(
                    HTTPStatus.BAD_REQUEST,
                    code,
                    fields={**bound_failure_details(error, code), **wake_fields},
                )
            # Anything else still has to become a response. An unhandled
            # exception here closes the socket, and a dropped connection tells a
            # local UI nothing at all -- it cannot distinguish a bug from a
            # service that stopped. Its detail stays in the Host's log.
            return self._refuse(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                public_failure(error, "local_web.handler_failed", traceback=True),
                fields=wake_fields,
            )
        finally:
            REQUEST_PROVENANCE.reset(scope)
            REQUEST_LANGUAGE.reset(language)
            BROWSER_LANGUAGE.reset(browser_language)
            PAGE_SAYS.reset(page_says)
            REQUEST_CALL.reset(called)
            RELEASE_ROUTE_COMMANDS.reset(route_commands)
            BINDING_NOTICE.reset(notice)
        self.served += 1
        if isinstance(answer, LocalWebResponse):
            return answer
        if wake_fields and isinstance(answer, dict):
            answer = {**answer, **wake_fields}
        if (
            isinstance(answer, dict)
            and "error_info" not in answer
            and refused(answer)
            and (projection := error_projection(answer))
        ):
            answer = answer | projection
        if isinstance(answer, dict) and isinstance(answer.get("yaml"), str):
            # An exported declaration must read back as it was written. Until W12 moves
            # each exporter onto `dump_declaration`, the answer is rewritten here, once.
            from alphalattice.protocols.research_authoring.selection import (  # lazy: exports
                rewrite_in_declaration_dialect,
            )

            answer = {**answer, "yaml": rewrite_in_declaration_dialect(answer["yaml"])}
        session, settled = self._tracked_session(admitted), None
        if session is not None and self.session_told is not None and isinstance(answer, dict):
            settled = self.session_told(session[0], answer, session[1])
        steps = [step for step in (settled, recorded) if step is not None]
        return LocalWebResponse(
            HTTPStatus.OK,
            answer_bytes(answer),
            "application/json; charset=utf-8",
            told=partial(_each, steps) if steps else None,
        )

    def _refuse(
        self,
        status: HTTPStatus,
        reason: str,
        *,
        next_action: str | None = None,
        door: DoorRefusal | None = None,
        fields: Mapping[str, object] | None = None,
    ) -> LocalWebResponse:
        body = {**refusal_fields(reason), **(fields or {})}
        if door is not None:
            body["operation"] = door.operation
            if door.module is not None:
                body["family_module"] = door.module
        # A raised refusal carries its code's words and way on, as a returned one does (OP4).
        words = refusal_words(reason) or told_by_category(reason, workspace=self.workspace)
        ways = {key: words[key] for key in ("next_requests", "next_commands") if words.get(key)}
        body.update(status="REFUSED", failure_code=reason, detail=words["detail"], **ways)
        body["next_action"] = next_action or words["next_action"]
        if reason == "local_application.dispatcher_closed" and self.workspace is not None:
            try:
                prefix = command_prefix()
            except ValueError:
                pass  # The refusal still applies if this Host cannot offer a verified command.
            else:
                body["terminal_command"] = [
                    *prefix,
                    "--workspace",
                    str(self.workspace),
                    "serve",
                    "--no-browser",
                    "--detach",
                ]
        if "error_info" not in body:
            body.update(error_projection(body))
        return LocalWebResponse(
            status,
            json.dumps(body).encode("utf-8"),
            "application/json; charset=utf-8",
        )


_PROBLEM_JSON: Final = "application/problem+json"
_PROBLEM_STATUS: Final = {
    "INVALID_ARGUMENT": HTTPStatus.BAD_REQUEST,
    "FAILED_PRECONDITION": HTTPStatus.BAD_REQUEST,
    "NOT_FOUND": HTTPStatus.NOT_FOUND,
    "PERMISSION_DENIED": HTTPStatus.FORBIDDEN,
    "ALREADY_EXISTS": HTTPStatus.CONFLICT,
    "ABORTED": HTTPStatus.CONFLICT,
    "CANCELLED": HTTPStatus.CONFLICT,
    "RESOURCE_EXHAUSTED": HTTPStatus.TOO_MANY_REQUESTS,
    "INTERNAL": HTTPStatus.INTERNAL_SERVER_ERROR,
    "UNAVAILABLE": HTTPStatus.SERVICE_UNAVAILABLE,
    "DEADLINE_EXCEEDED": HTTPStatus.GATEWAY_TIMEOUT,
}


def _accept_ranges(header: str) -> Iterator[str]:
    """Split on commas outside quoted parameters, keeping their escape characters."""
    start = 0
    quoted = escaped = False
    for index, character in enumerate(header):
        if escaped:
            escaped = False
        elif quoted and character == "\\":
            escaped = True
        elif character == '"':
            quoted = not quoted
        elif character == "," and not quoted:
            yield header[start:index]
            start = index + 1
    if not quoted:
        yield header[start:]


def _accepts_problem(accept: list[str]) -> bool:
    """Require an explicit match for the parameterless problem media type."""
    candidates = (
        media_range
        for header in accept
        if _PROBLEM_JSON in header.lower()
        for media_range in _accept_ranges(header)
    )
    for media_range in candidates:
        if media_range.partition(";")[0].strip().lower() != _PROBLEM_JSON:
            continue
        header = Message()
        header["Content-Type"] = media_range
        parameters = (header.get_params() or [])[1:]
        if any(name not in ("", "q") for name, _ in parameters):
            continue
        quality = header.get_param("q", "1")
        if (
            isinstance(quality, str)
            and re.fullmatch(r"(?:0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?)", quality)
            and float(quality) > 0
        ):
            return True
    return False


def _each(steps: Sequence[Callable[[], None]]) -> None:
    for step in steps:
        step()


def _problem_response(response: LocalWebResponse) -> LocalWebResponse:
    """Write a negotiated refusal from the same catalog and answer the legacy client sees."""
    if (
        response.content_type.partition(";")[0] != "application/json"
        or HTTPStatus.OK < response.status < HTTPStatus.BAD_REQUEST
    ):
        return response
    try:
        answer = json.loads(response.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return response
    if not isinstance(answer, dict) or not refused(answer):
        return response
    for candidate in (answer, answer.get("data")):
        # A settled Task read may carry its owner's refusal code as a lifecycle fact.
        if isinstance(candidate, dict) and candidate.keys() >= {
            "task_id",
            "task_kind",
            "lifecycle",
            "verified_stage_count",
        }:
            return response
    error = answer.get("error_info") or error_projection(answer).get("error_info")
    if not error or (mapped := _PROBLEM_STATUS.get(error["category"])) is None:
        return response
    status = mapped if response.status == HTTPStatus.OK else response.status
    reason = error["reason"].partition(":")[0]
    detail = str(worded(error["message_id"])).format(reason=reason)
    problem = {
        "type": f"urn:alphalattice:problem:{error['category']}",
        "title": worded("protocol.problem.title"),
        "status": int(status),
        "detail": detail,
        "category": error["category"],
        "reason": reason,
        "field_violations": error["field_violations"],
        **{field: answer[field] for field in ("next_action", "next_requests") if field in answer},
        "legacy_answer": answer,
    }
    return replace(response, status=status, body=answer_bytes(problem), content_type=_PROBLEM_JSON)


def report_policy(page: str, *, framed: bool = False) -> str:
    """The default policy plus the exact inline styles this page contains.

    A sealed report is an artifact: its bytes are the evidence and may not be
    rewritten to carry a nonce. Hashing each `<style>` block gives the browser
    permission for precisely those bytes and nothing else -- narrower than
    `'unsafe-inline'`, which would permit any style anyone later injected.

    Args:
        page: The page, exactly as it is served.
        framed: Whether the Workbench shows it in its own frame: this origin alone may then frame
            it, no script runs in it and it asks for nothing. The full record at its end styles
            its text by attribute, and each such style is named by its hash too.
    """

    def named(styles: Iterable[str]) -> list[str]:
        return [
            "'sha256-"
            + base64.b64encode(integrity_sha256_browser_style(style.encode("utf-8"))).decode()
            + "'"
            for style in styles
        ]

    digests = named(re.findall(r"<style[^>]*>(.*?)</style>", page, flags=re.DOTALL))
    policy = CONTENT_SECURITY_POLICY
    if framed:
        worn = sorted({html.unescape(style) for style in re.findall(r'\sstyle="([^"]*)"', page)})
        digests += ["'unsafe-hashes'", *named(worn)] if worn else []
        for own, narrower in (
            ("script-src 'self'", "script-src 'none'"),
            ("connect-src 'self'", "connect-src 'none'"),
            ("frame-src 'self'", "frame-src 'none'"),
            ("frame-ancestors 'none'", "frame-ancestors 'self'"),
        ):
            policy = policy.replace(own, narrower)
    if not digests:
        return policy
    return policy.replace("style-src 'self'", "style-src 'self' " + " ".join(digests))


def _cookie(header: str | None, name: str) -> str | None:
    if not header:
        return None
    for part in header.split(";"):
        key, _, value = part.strip().partition("=")
        if key == name:
            return value
    return None


PAGE_QUIET_SECONDS: Final = 20.0
"""A page that asked nothing for this long is closed: an open one reads the activity every 3
seconds, and every 15 behind another tab."""
DRAIN_SECONDS = 5.0
"""The longest a refused request's announced body is read and dropped: a client that trickles it
slower holds a request thread no longer than this, where the socket's timeout bounds one chunk."""


class _Handler(BaseHTTPRequestHandler):
    server_version = "AlphalatticeLocal/1.0"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = 10.0
    """An idle keep-alive socket must not pin a thread open forever.

    `HTTP/1.1` means a browser keeps its connection, and a handler waiting on a
    connection that will never speak again is a thread shutdown has to join. With
    a socket timeout that wait is bounded, so stopping the service is bounded
    too, whatever the browser is doing.
    """

    disable_nagle_algorithm = True
    """Headers and body are two writes, and Nagle plus delayed ACK can turn that
    into a stall. Kept because nothing here is bandwidth-bound, so there is
    nothing to coalesce and nothing to lose by sending immediately -- but it was
    *not* the cause of the 296 ms round trip it was first added for. That was
    measured after the fact and refuted: the time was in the application, and
    setting this changed nothing on its own."""

    @property
    def application(self) -> LocalWebApplication:
        application = self.server.application  # type: ignore[attr-defined]
        if not isinstance(application, LocalWebApplication):  # pragma: no cover - wiring
            raise TypeError("local_web.application_absent")
        return application

    def log_message(self, *_args: object) -> None:
        """Keep routine local requests out of the console.

        A browser refresh should not produce request noise; this service has no
        separate request-log sink.
        """

    def _respond(
        self, response: LocalWebResponse, *, set_session: bool, asset: bool = False
    ) -> None:
        self.close_connection |= cast(_Server, self.server).stopping.is_set()
        headers = cast(Mapping[str, str], self.headers)
        if _accepts_problem(self.headers.get_all("Accept", [])):
            response = _problem_response(response)
        # A client killed with its turn never reads the answer its Host worked out meanwhile.
        told = None if response.told is None or self._client_left() else response.told
        try:
            self.send_response(response.status)
            self.send_header("Content-Type", response.content_type)
            self.send_header("Content-Length", str(len(response.body)))
            self.send_header(
                "Content-Security-Policy",
                response.content_security_policy or CONTENT_SECURITY_POLICY,
            )
            self.send_header("X-Content-Type-Options", "nosniff")
            # A cache may keep an asset for the next reader, so it never names the workspace.
            purpose = None if asset else self.application.workspace_purpose
            if purpose is not None and self.application.knows(headers):
                self.send_header(WORKSPACE_PURPOSE_HEADER, purpose)
            self.send_header("X-Frame-Options", "SAMEORIGIN" if response.framed else "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Opener-Policy", "same-origin")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Cache-Control", response.cache_control or "no-store")
            if response.location is not None:
                self.send_header("Location", response.location)
            if self.close_connection:
                # Said out loud so the client stops reusing a socket this service is
                # about to drop, rather than discovering it on the next request.
                self.send_header("Connection", "close")
            if set_session:
                self.send_header(
                    "Set-Cookie",
                    f"{self.application.cookie_name}={self.application.session_token}; Path=/; "
                    "SameSite=Strict; HttpOnly",
                )
            self.end_headers()
            self.wfile.write(response.body)
            if told is not None:
                told()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # Delivery can fail after an operation has committed. Close only the
            # socket; never retry dispatch or pretend the client received its result.
            self.close_connection = True
        # Stop can begin after the headers were sent. Finish this response but
        # never read another request from its keep-alive socket afterwards.
        self.close_connection |= cast(_Server, self.server).stopping.is_set()

    def _client_left(self) -> bool:
        """Whether the client closed its end while its answer was worked out."""
        try:
            readable, _, _ = select([self.connection], [], [], 0)
            return bool(readable) and not cast(BufferedReader, self.rfile).peek(1)
        except (OSError, ValueError):  # a reset, or a socket already closed
            return True

    def _discard_announced_body(self) -> None:
        """Read and drop a refused request's announced body after its answer.

        A socket closed with unread bytes is reset, and a client under load could read the
        reset before the refusal (WinError 10053). The body is drained within the admitted
        bound and `DRAIN_SECONDS` in all, and never kept: each read takes what one receive
        brings, waiting no longer than the time left, so a client trickling bytes cannot hold
        a read open past the deadline. A length the preflight refused as malformed or oversized
        stays unread, as before. A client still sending at the deadline, or silent past it, has
        its connection closed.
        """
        declared = (self.headers.get("Content-Length") or "0").strip()
        if not declared.isdigit() or int(declared) > MAXIMUM_REQUEST_BODY_BYTES:
            return
        remaining = int(declared)
        deadline = time.monotonic() + DRAIN_SECONDS
        before = self.connection.gettimeout()
        try:
            while remaining > 0:
                left = deadline - time.monotonic()
                if left <= 0:
                    self.close_connection = True
                    return
                self.connection.settimeout(left if before is None else min(left, before))
                chunk = self.rfile.read1(min(remaining, 65536))
                if not chunk:
                    return
                remaining -= len(chunk)
        except OSError:  # a read that waited out the time left, or a reset
            self.close_connection = True
        finally:
            with suppress(OSError):
                self.connection.settimeout(before)

    def _serve(self, method: str) -> None:
        if cast(_Server, self.server).stopping.is_set():
            self.close_connection = True
            self._respond(
                self.application._refuse(HTTPStatus.SERVICE_UNAVAILABLE, "local_web.stopping"),
                set_session=False,
            )
            self._discard_announced_body()
            return
        # HTTP field names are case-insensitive; keep HTTPMessage's lookup semantics.
        headers = cast(Mapping[str, str], self.headers)
        outcome = self.application.preflight(method=method, target=self.path, headers=headers)
        if isinstance(outcome, LocalWebResponse):
            # Refused before the body. Nothing announced is read, so an
            # oversized or hostile request costs one response rather than an
            # allocation -- and the connection has to end, because the bytes the
            # client said it would send are still unread and would otherwise be
            # parsed as the next request on this socket.
            self.close_connection = True
            self._respond(outcome, set_session=False)
            self._discard_announced_body()
            return
        application = self.application
        with application.request_scope(), application.asking(outcome):
            body = self.rfile.read(outcome.content_length) if outcome.content_length else b""
            self._respond(
                application.dispatch(outcome, body),
                set_session=outcome.issues_session,
                asset=outcome.asset is not None,
            )

    def do_GET(self) -> None:
        self._serve("GET")

    def do_POST(self) -> None:
        self._serve("POST")


class _Bound(Protocol):
    @property
    def server_address(self) -> Any: ...

    def server_close(self) -> None: ...


def bind_browser_safe[B: _Bound](bind: Callable[[], B], *, assigned: bool) -> B:
    """Bind once; when the OS assigned a port a browser refuses, bind again while holding it.

    Each refused socket stays open until a usable one is bound, so the OS cannot hand the
    same port back, and is closed then. A port the caller asked for is kept as asked.

    Args:
        bind: Binds one server and returns it.
        assigned: True when the port was left to the OS (port 0).

    Returns:
        The bound server; after `BROWSER_SAFE_REBINDS` refused ports, the last one.
    """
    refused: list[B] = []
    try:
        server = bind()
        while (
            assigned
            and int(server.server_address[1]) in BROWSER_REFUSED_PORTS
            and len(refused) < BROWSER_SAFE_REBINDS
        ):
            refused.append(server)
            server = bind()
        return server
    finally:
        for held in refused:
            held.server_close()


class _Server(ThreadingHTTPServer):
    timeout = 0
    """The accept loop calls handle_request after the listener signals readiness."""

    daemon_threads = False
    """A request thread can admit a task, so it is a writer and must be joined.

    Daemon threads are the ones nobody waits for. Here that would mean a request
    still touching the application while the workspace lease is being released,
    which is exactly the second writer the lease exists to prevent.
    """

    allow_reuse_address = os.name != "nt"
    """POSIX rebinds a port its stopped Host's closed connections still hold in TIME_WAIT.

    Without SO_REUSEADDR a same-port restart there fails with EADDRINUSE; it never lets a second
    socket bind over a live listener. Windows binds over TIME_WAIT already, and its SO_REUSEADDR
    would let another socket take a port this Host is listening on, so it stays off there.
    """

    def __init__(self, address: tuple[str, int], application: LocalWebApplication) -> None:
        from socket import SOMAXCONN, socketpair  # lazy: only the listener owns these

        # The listen backlog: the system's bound, not socketserver's 5. A connection past the
        # slots is answered busy at once, so the queue holds a burst only until the accept loop
        # reaches it; at 5, Linux drops a burst's handshakes and its clients retry them seconds
        # later.
        self.request_queue_size = SOMAXCONN
        self.application = application
        self.stopping = threading.Event()
        self._handlers: list[threading.Thread] = []
        self._handler_lock = threading.Lock()
        self._slots = 0  # connections holding a thread, at most CONNECTION_SLOTS
        self._stop_reader, self._stop_writer = socketpair()
        try:
            super().__init__(address, _Handler)
        except BaseException:
            self._stop_reader.close()
            self._stop_writer.close()
            raise

    def serve_until_stopped(self) -> None:
        """Wait on the listener and the stop signal in the same accept thread."""
        accepts = Loop("web-accept", first=0.1, longest=1.0, stopped=self.stopping.is_set)
        while not self.stopping.wait(accepts.left()) and self.socket.fileno() != -1:
            with accepts:
                readable, _, _ = select([self.socket, self._stop_reader], [], [])
                if self.socket in readable and not self.stopping.is_set():
                    self.handle_request()

    def stop_accepting(self) -> None:
        """Wake a blocked accept loop as soon as it has been asked to stop."""
        with self._handler_lock:
            if not self.stopping.is_set():
                self.stopping.set()
                self._stop_writer.sendall(b"\0")

    def server_close(self) -> None:
        try:
            super().server_close()
        finally:
            self._stop_reader.close()
            self._stop_writer.close()

    def process_request(self, request: object, client_address: object) -> None:
        """Own the request thread rather than handing it to the base class.

        The stdlib mixin keeps its own private list and joins it inside
        `server_close`. Tracking them here instead means shutdown can say
        *whether* the threads finished, which is the fact a caller holding a
        workspace lease has to act on.

        A connection takes one of `CONNECTION_SLOTS` before its thread starts and
        gives it back as the thread ends; one past them is answered 503
        `local_web.ingress_full` without waiting on its socket, and closed.
        """
        with self._handler_lock:
            if self.stopping.is_set():
                self.shutdown_request(cast("socket", request))
                return
            held = self._slots < CONNECTION_SLOTS
            if held:
                self._slots += 1
                thread = threading.Thread(
                    target=self._serve_in_slot,
                    args=(request, client_address),
                    name="local-web-request",
                    daemon=False,
                )
                self._handlers = [value for value in self._handlers if value.is_alive()]
                self._handlers.append(thread)
        if not held:
            self._refuse_past_slots(cast("socket", request))
            return
        try:
            thread.start()
        except BaseException:  # no thread will give the slot back: give it back here
            with self._handler_lock:
                self._slots -= 1
                self._handlers.remove(thread)
            raise

    def _serve_in_slot(self, request: Any, client_address: Any) -> None:
        try:
            self.process_request_thread(request, client_address)
        finally:
            with self._handler_lock:
                self._slots -= 1

    def _refuse_past_slots(self, request: socket) -> None:
        """Answer 503 `local_web.ingress_full` as far as the socket takes it now, and close."""
        refused = self.application._refuse(HTTPStatus.SERVICE_UNAVAILABLE, "local_web.ingress_full")
        head = (
            f"HTTP/1.1 {refused.status.value} {refused.status.phrase}\r\n"
            f"Content-Type: {refused.content_type}\r\n"
            f"Content-Length: {len(refused.body)}\r\n"
            "Cache-Control: no-store\r\n"
            "X-Content-Type-Options: nosniff\r\n"
            "Connection: close\r\n\r\n"
        )
        with suppress(OSError):
            request.setblocking(False)
            request.send(head.encode("latin-1") + refused.body)
        self.shutdown_request(request)

    def live_request_threads(self) -> tuple[threading.Thread, ...]:
        with self._handler_lock:
            return tuple(value for value in self._handlers if value.is_alive())

    def join_request_threads(self, timeout: float | None) -> bool:
        """Join every handler. True when none survived."""
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._handler_lock:
            pending = tuple(self._handlers)
        for thread in pending:
            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            thread.join(timeout=remaining)
        return not self.live_request_threads()


@dataclass
class LocalWebService:
    """The socket, the thread and the URL. Started and stopped as a unit."""

    application: LocalWebApplication
    port: int = 0
    _server: _Server | None = field(default=None, init=False, repr=False)
    _thread: threading.Thread | None = field(default=None, init=False, repr=False)

    @property
    def bound_port(self) -> int:
        """Return the port bound by the started loopback service."""
        if self._server is None:
            raise LocalWebError("local_web.service_not_started")
        return int(self._server.server_address[1])

    @property
    def url(self) -> str:
        """Return the started service's loopback URL."""
        return f"http://{LOOPBACK_HOST}:{self.bound_port}/"

    @property
    def launch_url(self) -> str:
        """Return the URL that gives its browser the session, printed and opened once."""
        return f"{self.url.rstrip('/')}{LAUNCH_PATH}?key={self.application.launch_key}"

    def start(self) -> str:
        """Bind loopback, learn the port, and answer on it. Returns the local URL.

        All or nothing. A bind that succeeds and a thread that then fails to
        start would leave a listening socket nobody holds a handle to, so the
        socket is closed on the way out of any failure and the service is left
        exactly as unstarted as it was.
        """
        if self._server is not None:
            return self.url
        server = bind_browser_safe(
            lambda: _Server((LOOPBACK_HOST, self.port), self.application),
            assigned=self.port == 0,
        )
        try:
            self._server = server
            host = f"{LOOPBACK_HOST}:{self.bound_port}"
            # The allow-list is fixed at bind time from the port the OS actually
            # gave us, so `Host` cannot be a wildcard and cannot be widened later.
            self.application.allowed_hosts = frozenset({host, f"localhost:{self.bound_port}"})
            self.application.cookie_name = session_cookie_name(self.bound_port)
            thread = threading.Thread(
                target=server.serve_until_stopped, name="local-web", daemon=False
            )
            self._thread = thread
            thread.start()
        except BaseException:
            self._server, self._thread = None, None
            self.application.allowed_hosts = frozenset()
            server.server_close()
            raise
        return self.url

    def stop(self, *, timeout: float | None = None) -> bool:
        """Stop accepting, then join every request thread. True when all ended.

        The order is the whole point. Accepting stops first, so no new handler
        can start behind the shutdown; the accept loop is joined; the listening
        socket is released; and only then are the handlers still mid-request
        waited on. A caller that holds the workspace lease reads the return
        value, because a surviving handler is a surviving writer.
        """
        server, thread = self._server, self._thread
        if server is None:
            return True
        deadline = None if timeout is None else time.monotonic() + timeout
        server.stop_accepting()
        if thread is not None:
            thread.join(timeout=None if deadline is None else max(0.0, deadline - time.monotonic()))
            if thread.is_alive():
                return False
        server.server_close()
        joined = server.join_request_threads(
            None if deadline is None else max(0.0, deadline - time.monotonic())
        )
        if joined:
            self._server, self._thread = None, None
        return joined

    def live_request_threads(self) -> tuple[threading.Thread, ...]:
        """Handler threads still running. Empty is the only clean shutdown."""
        return () if self._server is None else self._server.live_request_threads()

    def serve(self, application: LocalWebApplication) -> None:
        """Answer on this socket with `application` from the next request on, keeping its session:
        the browser and launch key the first one admitted stay admitted, on the same port."""
        current = self.application
        for name in (
            "session_token",
            "launch_key",
            "allowed_hosts",
            "cookie_name",
            "offer_keys",
            "used_keys",
        ):
            setattr(application, name, getattr(current, name))
        self.application = application
        if self._server is not None:
            self._server.application = application

    def __enter__(self) -> LocalWebService:
        """Start the loopback service for the context scope."""
        self.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        """Stop and join the service when leaving the context scope."""
        self.stop()


__all__ = [
    "CONTENT_SECURITY_POLICY",
    "LOOPBACK_HOST",
    "MAXIMUM_REQUEST_BODY_BYTES",
    "SESSION_COOKIE",
    "SESSION_HEADER",
    "AdmittedRequest",
    "LocalWebApplication",
    "LocalWebError",
    "LocalWebResponse",
    "LocalWebService",
    "Route",
    "report_policy",
    "session_cookie_name",
]
