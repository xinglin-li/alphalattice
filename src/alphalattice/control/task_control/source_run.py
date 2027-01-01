"""The Host's half of one run of a data source: it asks, and it counts.

The source's function runs in a guarded child with no network (`plugin_child.GuardedPlugin`). Each
`get` it calls is one request to this owner, which alone knows the addresses, the pace, the person's
key and how much of the run is spent. A request is counted before it leaves. The body is written to
a file this owner names in the run's staging folder, the key taken out of it by its value, and the
child reads it there.

An answer that is no answer ends the run by name: a host not declared, a redirect, a rate limit,
another status, another type, more than was declared, a network that closed. The source is never
told of it, so it cannot turn one into an empty table. Nothing is asked again by itself.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Protocol
from urllib.parse import urldefrag, urlencode
from uuid import uuid4

from alphalattice.control.task_control.plugin_staging import StagingRefused
from alphalattice.kernel.egress import (
    EgressEnded,
    EgressRefusal,
    EgressTimeout,
    EgressTransportError,
    HttpEgress,
    HttpSource,
    SentKey,
    require_address,
)
from alphalattice.protocols.plugin_contract.data_source import (
    ASKS_DATABASE,
    ASKS_FILE,
    ASKS_LIBRARY,
    DataSource,
    Limits,
)

CONNECT_SECONDS: Final = 10.0
READ_SECONDS: Final = 30.0
NEXT: Final = {
    "task_control.source_request_invalid": (
        "call get(url, name=value): an address and its plain query values"
    ),
    "task_control.source_host_refused": (
        "ask only the hosts `reach` names, over https; add the host there if the source needs it"
    ),
    "task_control.source_redirected": "ask the address it was sent to; its host goes in `reach`",
    "task_control.source_rate_limited": "lower `pace` and run it again later",
    "task_control.source_status_refused": (
        "correct the request; a status that says a name is not held goes in `absent`"
    ),
    "task_control.source_type_refused": (
        "it may be a login page or an error in words; correct the request, or `answers`"
    ),
    "task_control.source_limit_reached": "ask for less, or raise the limit in `limits`",
    "task_control.source_network_closed": (
        "the person's yes to this workspace's network is needed: `network show` says who decides"
    ),
    "task_control.source_key_absent": (
        "the person sets that variable to their own key for that host where AlphaLattice starts; "
        "no other name is read, a provider's own such as TIINGO_API_KEY included"
    ),
    "task_control.source_unreachable": "run it again; look at the address if it recurs",
    "task_control.source_library_failed": (
        "its library said so itself; correct what is asked or the key, or run it again later"
    ),
    "task_control.source_library_absent": (
        "run `plugin library`: it says what it takes from PyPI, and installs it on the person's yes"
    ),
    "task_control.source_library_replanned": (
        "run `plugin library` again and ask the person about the plan it gives now"
    ),
    "task_control.source_library_unmade": (
        "name packages that uv finds for this Python in library.packages, or run it again"
    ),
    "task_control.source_not_recorded": "run `plugin record` again, then verify",
    "task_control.source_row_not_asked": (
        "return only the names in ask.names, spelled as they are there, from ask.first_day to "
        "ask.last_day"
    ),
    "task_control.source_file_unread": "name in `file` a CSV that stands here, by its whole path",
    "task_control.source_database_file": "name a local SQLite file by its full path",
    "task_control.source_database_format": "give a valid, standalone SQLite database",
    "task_control.source_database_snapshot": (
        "close the writer or use the standalone copy from the export"
    ),
    "task_control.source_database_copy_limit": (
        "export the tables this source asks into a file up to 4 GiB"
    ),
    "task_control.source_database_parameters": "bind only $names, $first_day and $last_day",
    "task_control.source_database_whole": "bind names or days, or declare whole: true",
    "task_control.source_database_statement": "give one SELECT statement in database.select",
    "task_control.source_database_surface": (
        "read tables of the source catalog with ordinary SELECT expressions and conversions"
    ),
    "task_control.source_database_password": "check the database login in the Host key variable",
    "task_control.source_database_tls": (
        "check that the server presents a trusted certificate for this host"
    ),
    "task_control.source_database_table": "check the table and its schema in the declared database",
    "task_control.source_database_column": (
        "check the SELECT's column names and the declared columns map"
    ),
    "task_control.source_database_types": "return dates, numbers and text in the SELECT",
    "task_control.source_database_naive": (
        "return CAST(clock AS DATE) for an existing market day, or assign its actual zone "
        "with clock AT TIME ZONE 'America/New_York' using the clock's zone"
    ),
    "task_control.source_database_day_zone": (
        "declare the series zone or return DATE from the SELECT"
    ),
    "task_control.source_database_secret_result": "omit confidential columns from the SELECT",
    "task_control.source_database_limit": "ask for fewer names or days",
    "task_control.source_database_read": (
        "check the declared database and SELECT, then run it again"
    ),
    "task_control.source_market_unknown": (
        "give `market.calendar` a code the exchange_calendars package has: XNYS, XSHG, 24/7"
    ),
}
"""What to do about each named end of a source's run."""


def refused(code: str, detail: str) -> StagingRefused:
    """A run's named end, with what met it and what to do."""
    return StagingRefused(code, f"{detail}; {NEXT[code]}")


def database_limit_refused(
    bound: str, limit: int, rows: int, *, column: str | None = None
) -> StagingRefused:
    """Name the database limit and the number of result rows received before it ended."""
    label = "row" if bound == "rows" else bound
    exceeded = f"column {column} exceeds its {label} limit" if column else f"its {label} limit is"
    detail = f"{exceeded} {limit}. {rows} rows received"
    return refused("task_control.source_database_limit", detail)


@dataclass(frozen=True, slots=True)
class Answered:
    """One answer as it arrives, its body unread."""

    status: int
    type: str
    link: str | None
    cursor: str | None
    body: Iterable[bytes]
    location: str | None = None
    """Where a redirect points, which is never followed."""


class Answers(Protocol):
    """Where a run's answers come from: the real addresses, or a recording."""

    def ask(self, address: str) -> AbstractContextManager[Answered]:
        """Send one request, whose answer stands while the context does."""
        ...

    def end(self) -> None:
        """End what is out, from any thread."""
        ...

    def close(self) -> None:
        """Release what it holds."""
        ...


def policy(name: str, source: DataSource) -> HttpSource:
    """A declaration as the egress owner holds it. No redirect is followed."""
    return HttpSource(
        f"plugin:{name}",
        frozenset(source.reach),
        CONNECT_SECONDS,
        READ_SECONDS,
        redirects=False,
        per_second=source.pace,
    )


class Live:
    """The real addresses, under the source's policy, with the person's key and for as long as the
    workspace's network is open."""

    def __init__(
        self,
        name: str,
        source: DataSource,
        key: SentKey | None,
        allowed: Callable[[], bool],
        *,
        transport: object | None = None,
        count_retry: Callable[[], None] | None = None,
    ) -> None:
        """Open the one session of a run. `allowed`, whether the network is open now, is asked as
        each request leaves; a transport can be supplied for offline tests."""
        self._cursor = source.pages.cursor_key
        self._client = HttpEgress(
            policy(name, source),
            headers={"User-Agent": "AlphaLattice", "Accept": source.answers},
            transport=transport,
            key=key,
            admitted=allowed,
            count_retry=count_retry,
        )

    @contextmanager
    def ask(self, address: str) -> Iterator[Answered]:
        """Send one request with the key added as it leaves."""
        with self._client.stream(address) as response:
            headers = response.headers
            yield Answered(
                response.status_code,
                headers.get("content-type", ""),
                headers.get("link"),
                headers.get(self._cursor),
                response.iter_bytes(),
                headers.get("location"),
            )

    def end(self) -> None:
        """End the request that is out."""
        self._client.end()

    def close(self) -> None:
        """Release the session."""
        self._client.close()


def _here(path: Path) -> Path | None:
    """The file with each link in its way followed, or None where the way leaves this machine: by
    a share's name, a drive that is one, or a link to either.

    On Windows to open such a file is to ask its server and sign in to it, so the way is read a
    step at a time and nothing past a link is touched. Elsewhere a share is a folder the person
    has already joined to this machine.
    """
    if os.name != "nt":
        return path
    path = Path(os.path.abspath(path))
    for _ in range(_LINKS):
        if not re.fullmatch("[A-Za-z]:", path.drive) or drive_kind(path.drive) == _REMOTE:
            return None
        way = (*reversed(path.parents), path)
        link = next((one for one in way if one.is_symlink() or one.is_junction()), None)
        if link is None:
            return path
        to = re.sub(r"^\\\\\?\\(?=[A-Za-z]:)", "", str(link.readlink()))
        path = Path(os.path.abspath(link.parent / to / path.relative_to(link)))
    return None


def drive_kind(drive: str) -> int:
    """What Windows says a drive is."""
    loader: Any = getattr(ctypes, "WinDLL", None)
    return int(loader("kernel32").GetDriveTypeW(f"{drive}\\"))


_REMOTE: Final = 4
_LINKS: Final = 32
"""How many links a file's way may have before it is none."""


class OwnFile:
    """The person's own file, read here: nothing is sent, so no network's yes is asked."""

    def __init__(self, path: str) -> None:
        """Name the one file the source declares."""
        self._path = Path(path)

    @contextmanager
    def ask(self, address: str) -> Iterator[Answered]:
        """The file as it stands now; another address is refused, and so is a file not there."""
        if address != ASKS_FILE:
            raise refused("task_control.source_host_refused", f"{address} is not the source's file")
        path = _here(self._path)
        if path is None:
            why = f"{self._path} stands on another machine, or its way leads to one"
            raise refused("task_control.source_file_unread", why)
        try:
            with path.open("rb") as body:
                chunks = iter(lambda: body.read(1 << 16), b"")
                yield Answered(200, "text/csv", None, None, chunks)
        except OSError as error:
            why = f"{self._path} cannot be read ({type(error).__name__})"
            raise refused("task_control.source_file_unread", why) from error

    def end(self) -> None:
        """Nothing is out."""

    def close(self) -> None:
        """Nothing is held."""


class Recorded:
    """A recording's answers, by the exact address each was asked at and in the order they came."""

    def __init__(self, name: str, source: DataSource, answers: Sequence[Mapping[str, Any]]) -> None:
        """Hold what `plugin record` wrote."""
        self._policy = None if source.database is not None else policy(name, source)
        self._library = source.library is not None
        self._file = source.file is not None
        self._database = source.database is not None
        self._answers: dict[str, deque[Mapping[str, Any]]] = {}
        for one in answers:
            self._answers.setdefault(str(one["address"]), deque()).append(one)

    @contextmanager
    def ask(self, address: str) -> Iterator[Answered]:
        """Answer from the recording; an address outside `reach` is refused as it is live."""
        its_own = address == ASKS_FILE if self._file else address.startswith(f"{ASKS_LIBRARY}?")
        if self._database:
            if address != ASKS_DATABASE:
                raise refused(
                    "task_control.source_request_invalid", "ask only the declared database"
                )
        elif not (its_own and (self._file or self._library)):
            assert self._policy is not None
            require_address(self._policy, address)
        left = self._answers.get(address)
        if not left:
            how = "" if left is None else " is asked once more than it was"
            raise refused("task_control.source_not_recorded", f"{address}{how}")
        one = left.popleft()
        body = str(one["body"]).encode()
        yield Answered(one["status"], one["type"], one.get("link"), one.get("cursor"), (body,))

    def end(self) -> None:
        """Nothing is out."""

    def close(self) -> None:
        """Nothing is held."""


@dataclass(slots=True)
class Spent:
    """What one run has asked and been answered, held to its declaration's limits by whatever
    asks for it."""

    limits: Limits
    requests: int = 0
    received: int = 0

    def ask(self) -> None:
        """Count one request, or one connection of a library's, before it leaves."""
        self.requests += 1
        if self.requests > self.limits.requests:
            raise refused(
                "task_control.source_limit_reached",
                f"it asked more than {self.limits.requests} times",
            )

    def take(self, size: int) -> None:
        """Count what was answered before it is given on."""
        self.received += size
        if self.received > self.limits.bytes:
            raise refused(
                "task_control.source_limit_reached",
                f"it was answered more than {self.limits.bytes} bytes",
            )


@dataclass(slots=True)
class SourceRun:
    """One run's counter and its answers."""

    source: DataSource
    staging: Path
    answers: Answers
    key: SentKey | None = None
    record: list[dict[str, Any]] | None = None
    """Where each answer is kept for a recording, without the key."""
    spent: Spent | None = None
    """Its counter, its own unless what answers it counts too."""
    refused: Exception | None = None
    """What ended the run, once something has."""
    _files: list[Path] = field(default_factory=list)
    _count: Spent = field(init=False)

    def __post_init__(self) -> None:
        """Count by itself where nobody else counts with it."""
        self._count = self.spent or Spent(self.source.limits)

    @property
    def requests(self) -> int:
        """How many times it asked."""
        return self._count.requests

    @property
    def received(self) -> int:
        """How many bytes it was answered."""
        return self._count.received

    def answer(self, params: Mapping[str, Any]) -> dict[str, Any]:
        """Send one `get` and answer the file its body is in, or raise the run's named end."""
        address = _address(params)
        if self.source.library is None:  # a library's connections and bytes are its gate's to count
            self._count.ask()
        try:
            with self.answers.ask(address) as answered:
                return self._taken(address, answered)
        except EgressRefusal as error:
            code = (
                "task_control.source_host_refused"
                if error.failure_code == "egress.host_not_allowed"
                else "task_control.source_network_closed"
            )
            raise refused(code, f"{self._shown(address)} was not asked") from error
        except EgressTimeout as error:
            raise refused("task_control.source_unreachable", "it did not answer in time") from error
        except EgressEnded:
            raise
        except EgressTransportError as error:
            raise refused("task_control.source_unreachable", str(error)) from error

    def _taken(self, address: str, answered: Answered) -> dict[str, Any]:
        status, shown = answered.status, self._shown(address)
        link, cursor = self._hidden(answered.link), self._hidden(answered.cursor)
        reply = {"file": None, "link": link, "cursor": cursor}
        if 300 <= status < 400:
            to = self._hidden(answered.location) or "nowhere"
            raise refused("task_control.source_redirected", f"{shown} answered {status} to {to}")
        if status == 429:
            raise refused("task_control.source_rate_limited", f"{shown} answered 429")
        if status in self.source.absent:
            self._keep(address, status, "", reply, b"")
            return reply
        if status != 200:
            raise refused("task_control.source_status_refused", f"{shown} answered {status}")
        given = (self._hidden(answered.type) or "").partition(";")[0].strip().lower()
        if given != self.source.answers:
            raise refused(
                "task_control.source_type_refused",
                f"{shown} answered {given or 'no type'}, not {self.source.answers}",
            )
        path = self.staging / f"get-{uuid4().hex}.body"
        with path.open("xb") as sink:  # a name the child could not have put a link at
            self._files.append(path)
            body = answered.body if self.source.library else self._counted(answered.body)
            for chunk in _without(body, self.key):
                sink.write(chunk)
        self._keep(address, status, given, reply, path)
        return reply | {"file": path.name}

    def _counted(self, body: Iterable[bytes]) -> Iterator[bytes]:
        for chunk in body:
            self._count.take(len(chunk))
            yield chunk

    def _keep(
        self, address: str, status: int, given: str, reply: Mapping[str, Any], body: Path | bytes
    ) -> None:
        if self.record is None:
            return
        held = body if isinstance(body, bytes) else body.read_bytes()
        try:
            text = held.decode("utf-8")
        except UnicodeDecodeError as error:
            raise refused("task_control.source_type_refused", "its body is not UTF-8") from error
        self.record.append(
            {
                "address": self._shown(address),
                "status": status,
                "type": given,
                "link": reply["link"],
                "cursor": reply["cursor"],
                "body": text,
            }
        )

    def _shown(self, address: str) -> str:
        return address if self.key is None else self.key.hidden(address)

    def _hidden(self, text: str | None) -> str | None:
        return text if text is None or self.key is None else self.key.hidden(text)

    def end(self) -> None:
        """End the request that is out; the run is over."""
        self.answers.end()

    def clear(self) -> None:
        """Remove the bodies, which only the child read."""
        for path in self._files:
            path.unlink(missing_ok=True)
        self._files.clear()


def _address(params: Mapping[str, Any]) -> str:
    """The one spelling of a `get`'s address, its query in the order it was given."""
    url, query = params.get("url"), params.get("query")
    if not isinstance(url, str) or not isinstance(query, dict):
        raise refused("task_control.source_request_invalid", "get was not given an address")
    plain = urldefrag(url).url
    if not query:
        return plain
    return f"{plain}{'&' if '?' in plain else '?'}{urlencode(query, doseq=True)}"


def _without(body: Iterable[bytes], key: SentKey | None) -> Iterator[bytes]:
    """`body` with the key's value taken out, wherever one chunk ends and the next begins."""
    if key is None:
        yield from body
        return
    longest = max(len(one) for one in key.spelled())
    held = b""
    for chunk in body:
        held = key.hidden_bytes(held + chunk)
        ready = max(0, len(held) - longest + 1)
        yield held[:ready]
        held = held[ready:]
    yield held


def recorded_answers(path: Path) -> list[dict[str, Any]]:
    """The answers a recording holds."""
    kept: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))["answers"]
    return kept
