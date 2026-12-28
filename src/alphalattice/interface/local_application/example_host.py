"""`alphalattice demo`: the example workspace on this machine's loopback, by the server the
Workbench itself stands on, with its files and nothing else behind it."""

from __future__ import annotations

import threading
import webbrowser
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
from functools import partial
from http import HTTPStatus
from pathlib import Path
from time import monotonic
from typing import Final

from alphalattice.interface.local_application.cli_contract import ANSWER_LANGUAGE, worded
from alphalattice.interface.local_application.example_pack import (
    PACK,
    ExamplePack,
    example_site,
    read_example,
)
from alphalattice.interface.local_application.web import (
    AdmittedRequest,
    LocalWebApplication,
    LocalWebResponse,
    LocalWebService,
    report_policy,
)
from alphalattice.interface.local_application.workbench_assets import ROOT, built_files

IDLE_SECONDS: Final = 30 * 60
"""How long the example stays open with nobody reading it."""


@dataclass
class _Example(LocalWebApplication):
    """The Host's own application over files alone: it holds no workspace, no session a page could
    write with and no route, so whatever is no file of the example is refused."""

    reports: dict[bytes, str] = field(default_factory=dict)
    """The policy of each day's report, which the page shows in a frame as the Host's own does."""
    read_at: float = field(default_factory=lambda: monotonic())
    """When a file was last read, or since when it stands unread."""

    def dispatch(self, admitted: AdmittedRequest, body: bytes) -> LocalWebResponse:
        answer = super().dispatch(admitted, body)
        if answer.status == HTTPStatus.OK:
            self.read_at = monotonic()
        policy = self.reports.get(answer.body)
        return (
            answer
            if policy is None
            else replace(answer, content_security_policy=policy, framed=True)
        )


def example_application(pack: ExamplePack, built: Mapping[str, bytes]) -> _Example:
    """What answers for a pack: the `built` page at `/`, and each file of its site beside it."""
    application = _Example()
    for name, (body, media) in example_site(pack, built).items():
        application.add_asset("/" if name == "index.html" else f"/{name}", body, media)
        if name in pack.files and name.endswith(".html"):
            application.reports[body] = report_policy(body.decode("utf-8"), framed=True)
    return application


_SAY: Final = partial(print, flush=True)
"""Prints a line at once: an agent reads it from a pipe while the example is open."""


def open_example(
    port: int = 0,
    *,
    browser: bool = True,
    idle: float = IDLE_SECONDS,
    path: Path = PACK,
    say: Callable[[str], None] = _SAY,
    stopped: threading.Event | None = None,
) -> int:
    """Serve the example until it is stopped or `idle` seconds after it was last read.

    Raises:
        ValueError: `example.unreadable`: this build carries no pack that opens.
            `example.port_taken`: it cannot stand on the port it was given.
    """
    pack = read_example(path)
    application = example_application(pack, built_files(ROOT))
    stopped = stopped or threading.Event()
    service = LocalWebService(application, port)
    try:
        service.start()
    except (OSError, OverflowError) as error:  # another program's, or no port at all
        raise ValueError("example.port_taken") from error
    with service:
        say(
            str(worded("example.open")).format(
                url=service.url, day=pack.days[ANSWER_LANGUAGE.get()]
            )
        )
        say(str(worded("example.ends", slots={"minutes": round(idle / 60)})))
        if browser:
            webbrowser.open(service.url)
        with suppress(KeyboardInterrupt):  # the pages ask for nothing by themselves
            while (left := application.read_at + idle - monotonic()) > 0:
                if stopped.wait(left):
                    break
    return 0


__all__ = ["IDLE_SECONDS", "example_application", "open_example"]
