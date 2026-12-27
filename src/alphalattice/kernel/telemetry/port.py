"""Instrumentation and exporter boundary."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Protocol

_CALL_INPUT_OBSERVER: ContextVar[Callable[[str | None, object, object], None] | None] = ContextVar(
    "alphalattice_call_input_observer", default=None
)


@contextmanager
def observing_call_inputs(
    observer: Callable[[str | None, object, object], None],
) -> Iterator[None]:
    """Observe resolved selectors during one request on this execution context."""
    token = _CALL_INPUT_OBSERVER.set(observer)
    try:
        yield
    finally:
        _CALL_INPUT_OBSERVER.reset(token)


def resolved_input(field: str | None, supplied: object, value: object) -> None:
    """Report a resolved selector; an unnamed field reports a verified product identity."""
    if (observe := _CALL_INPUT_OBSERVER.get()) is not None:
        observe(field, supplied, value)


class TelemetryPort(Protocol):
    """The kernel port for instrumentation and exporter boundary."""
