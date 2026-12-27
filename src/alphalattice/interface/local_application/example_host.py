"""`alphalattice demo`: the example workspace on this machine's loopback, by the server the
Workbench itself stands on, with its files and nothing else behind it."""

from __future__ import annotations

import threading
import webbrowser
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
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

    def dispatch(self, admitted: AdmittedRequest, body: bytes) -> LocalWebResponse:
        answer = super().dispatch(admitted, body)
        policy = self.reports.get(answer.body)
        return (
            answer
            if policy is None
            else replace(answer, content_security_policy=policy, framed=True)
        )


def example_application(pack: ExamplePack, built: Mapping[str, bytes]) -> LocalWebApplication:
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
    """Serve the example until it is stopped or nobody has read it for `idle` seconds.

    Raises:
        ValueError: `example.unreadable`: this build carries no pack that opens.
    """
    pack = read_example(path)
    application = example_application(pack, built_files(ROOT))
    stopped = stopped or threading.Event()
    with LocalWebService(application, port) as service:
        say(
            str(worded("example.open")).format(
                url=service.url, day=pack.days[ANSWER_LANGUAGE.get()]
            )
        )
        say(str(worded("example.ends")).format(minutes=round(idle / 60)))
        if browser:
            webbrowser.open(service.url)
        read = -1
        try:
            while read != application.served and not stopped.is_set():
                read = application.served  # the pages ask for nothing by themselves
                stopped.wait(idle)
        except KeyboardInterrupt:
            pass
    return 0


__all__ = ["IDLE_SECONDS", "example_application", "open_example"]
