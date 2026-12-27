"""The one way out of another program's process: a proxy on this machine that opens named hosts.

A library sends its own requests, so what may leave cannot be read here as a source's `get` is: a
connection is sealed between the library and the host it names. The gate decides which are opened.
It answers `CONNECT` alone, to the declared hosts at port 443, for whoever holds the run's token; it
keeps to each host's pace, tells its owner of every connection and of every byte that comes back,
and ends all of them at once.

A program is sent here by its environment (`Gate.address` in HTTPS_PROXY). What ignores that
setting is not held by it; the process's own guard refuses that of Python code.
"""

from __future__ import annotations

import asyncio
import hmac
import threading
from base64 import b64encode
from collections.abc import Awaitable, Callable
from contextlib import suppress
from contextvars import copy_context
from functools import partial
from secrets import token_urlsafe
from typing import Any, Self

from .http import EgressEnded, EgressRefusal, EgressTransportError, HttpSource, require_network
from .pace import PACE, Pace

_CHUNK = 1 << 16
_HEAD_SECONDS = 10.0
"""The longest wait for a connection's first lines."""
_READY_SECONDS = 10.0
_END = b"\r\n\r\n"

Streams = tuple[asyncio.StreamReader, asyncio.StreamWriter]


async def _reached(host: str) -> Streams:
    """The network's own connection to a host."""
    return await asyncio.open_connection(host, 443)


class Gate:
    """One run's gate, open while its context is."""

    def __init__(
        self,
        source: HttpSource,
        *,
        opened: Callable[[], object],
        received: Callable[[int], object],
        refused: Callable[[Exception], object],
        admitted: Callable[[], bool],
        reach: Callable[[str], Awaitable[Streams]] = _reached,
        pace: Pace = PACE,
    ) -> None:
        """Name what one run may reach and who counts it.

        Args:
            source: Its policy: the hosts, the pace and how long a connection may take.
            opened: Told of each connection before it is made; it raises where that is one too many.
            received: Told how many bytes came back; it raises where those are too many.
            refused: Told what ended a connection by a rule, from the gate's own thread. The
                program's end is its owner's to make.
            admitted: Whether the network is open, asked as each connection would be made.
            reach: What makes a connection, in place of the network.
            pace: What gives each host's turns.
        """
        self._source, self._opened, self._received = source, opened, received
        self._refused, self._admitted, self._reach, self._pace = refused, admitted, reach, pace
        self._interval = 0.0 if source.per_second is None else 1.0 / source.per_second
        self._token = token_urlsafe(24)
        self._asked: set[asyncio.Task[Any]] = set()
        self._ready = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._over: asyncio.Future[None] | None = None
        self._ended = False
        self.port = 0

    @property
    def address(self) -> str:
        """Where a program is sent, with the token that lets it in."""
        return f"http://run:{self._token}@127.0.0.1:{self.port}"

    def __enter__(self) -> Self:
        """Open it on a port of this machine that nothing else has."""
        # A caller held offline holds its gate so too, whose thread has a context of its own.
        serve = partial(copy_context().run, lambda: asyncio.run(self._serve()))
        self._thread = threading.Thread(target=serve, daemon=True)
        self._thread.start()
        if not self._ready.wait(_READY_SECONDS) or not self.port:
            raise EgressTransportError(f"{self._source.name}: its gate did not open")
        self._pace.join(self._source.hosts, self._interval)
        return self

    def __exit__(self, *_: object) -> None:
        """Close every connection and the gate."""
        self._pace.leave(self._source.hosts, self._interval)
        self.end()
        self._thread.join(_READY_SECONDS)

    def end(self) -> None:
        """End every connection at once, from any thread; none is opened after it."""
        self._ended = True
        if self._loop is not None and self._over is not None:
            with suppress(RuntimeError):  # it has closed already
                self._loop.call_soon_threadsafe(self._over.cancel)

    async def _serve(self) -> None:
        try:
            self._loop = asyncio.get_running_loop()
            self._over = self._loop.create_future()
            server = await asyncio.start_server(self._connection, "127.0.0.1", 0)
            self.port = server.sockets[0].getsockname()[1]
        finally:
            self._ready.set()
        with suppress(asyncio.CancelledError):  # `end` is what cancels it
            await self._over
        server.close()
        for one in self._asked:
            one.cancel()
        await asyncio.gather(*self._asked, return_exceptions=True)

    async def _connection(self, near: asyncio.StreamReader, back: asyncio.StreamWriter) -> None:
        """Answer one connection of the program's, for as long as either side keeps it."""
        this = asyncio.current_task()
        assert this is not None
        self._asked.add(this)
        far: asyncio.StreamWriter | None = None
        try:
            async with asyncio.timeout(_HEAD_SECONDS):
                head = await near.readuntil(_END)
            if not holds_token(head, self._token):
                await _say(back, "407 Proxy Authentication Required")
                return
            host = named_host(head, self._source)
            await self._turn(host)
            async with asyncio.timeout(self._source.connect_seconds):
                answers, far = await self._reach(host)
            await _say(back, "200 Connection established")
            await self._carry(near, back, answers, far)
        except EgressEnded:
            pass
        except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            with suppress(OSError):  # the host was not reached, which the library says its own way
                await _say(back, "502 Bad Gateway")
        except Exception as error:
            self._refused(error)
            with suppress(OSError):
                await _say(back, "403 Forbidden")
        finally:
            for writer in (back, far):
                if writer is not None and self._ended:
                    writer.transport.abort()  # nothing more is sent, whatever was still to be
                elif writer is not None:
                    writer.close()
            self._asked.discard(this)

    async def _turn(self, host: str) -> None:
        """Wait for the host's turn, then count the connection that is about to be made."""
        assert self._over is not None
        for away in self._pace.turns(host, self.permitted, self._source.hosts, self._interval):
            await asyncio.wait([self._over], timeout=away)
        self._opened()

    def permitted(self) -> None:
        """Refuse, by name, what may not go out now: the network is off, or the run is over."""
        if self._ended:
            raise EgressEnded(self._source.name)
        require_network(self._source)
        if not self._admitted():
            raise EgressRefusal("egress.network_disabled", self._source.name)

    async def _carry(
        self,
        near: asyncio.StreamReader,
        back: asyncio.StreamWriter,
        answers: asyncio.StreamReader,
        far: asyncio.StreamWriter,
    ) -> None:
        """Pass what each side sends to the other until one of them ends."""
        sides = [
            asyncio.create_task(_pass(near, far, lambda _: None)),
            asyncio.create_task(_pass(answers, back, self._received)),
        ]
        try:
            done, _ = await asyncio.wait(sides, return_when=asyncio.FIRST_COMPLETED)
            for one in done:
                await one
        finally:
            for one in sides:
                one.cancel()
            await asyncio.gather(*sides, return_exceptions=True)


def holds_token(head: bytes, token: str) -> bool:
    """Whether a connection's first lines carry the run's token."""
    held = b"Basic " + b64encode(f"run:{token}".encode())
    for line in head.split(b"\r\n")[1:]:
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"proxy-authorization":
            return hmac.compare_digest(value.strip(), held)
    return False


def named_host(head: bytes, source: HttpSource) -> str:
    """The host its first line asks for, or the refusal of anything but a sealed connection to one
    the source names."""
    asked = head.split(b"\r\n")[0].decode("latin-1").split(" ")
    host, _, port = (asked[1] if len(asked) == 3 else "").rpartition(":")
    host = host.lower()
    if asked[0] != "CONNECT" or port != "443" or not source.admits(host):
        raise EgressRefusal("egress.host_not_allowed", f"{source.name}: {asked[1:2]}")
    return host


async def _say(back: asyncio.StreamWriter, status: str) -> None:
    back.write(f"HTTP/1.1 {status}".encode() + _END)
    await back.drain()


async def _pass(
    source: asyncio.StreamReader, sink: asyncio.StreamWriter, count: Callable[[int], object]
) -> None:
    """Carry one side's bytes, counted before they are given on."""
    while chunk := await source.read(_CHUNK):
        count(len(chunk))
        sink.write(chunk)
        await sink.drain()
