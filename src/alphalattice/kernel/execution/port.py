"""Task execution, scheduling and cancellation."""

from collections.abc import Callable, Iterable, Iterator, Mapping
from concurrent.futures import Future, ProcessPoolExecutor
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import Any, Literal, Protocol
from uuid import UUID

type ExecutionLane = Literal["interactive", "background"]
type PublicationCheck = Callable[[], AbstractContextManager[bool]]
type LokyCall[T] = tuple[Callable[..., T], tuple[Any, ...], dict[str, Any]]


_SELECTED_TASK: ContextVar[UUID | None] = ContextVar("execution_selected_task", default=None)


def preferred_task() -> UUID | None:
    """Return the interactive Task chosen by the current dispatcher."""
    return _SELECTED_TASK.get()


@contextmanager
def prefer_task(task_id: UUID | None) -> Iterator[None]:
    """Carry the chosen identity without changing durable Task admission."""
    reset = _SELECTED_TASK.set(task_id)
    try:
        yield
    finally:
        _SELECTED_TASK.reset(reset)


@dataclass(frozen=True, slots=True)
class ExecutionHeartbeat:
    """The callback and interval for a running Task's existing heartbeat record."""

    emit: Callable[[int], None]
    interval: float
    name: str
    stop: Event = field(default_factory=Event)


class KeptCalls(Protocol):
    """An ordered set of task calls on kept workers."""

    def make(
        self, arguments: Mapping[str, Any], *, shared: Mapping[str, tuple[str, Any]] | None = None
    ) -> None:
        """Queue one call and share repeated arguments by their content keys."""
        ...

    def answer(self) -> Any:
        """Read the oldest pending answer, or raise its failure."""
        ...


class KeptCallFactory(Protocol):
    """Open calls through the Host's existing Task worker owner."""

    def __call__(
        self,
        target: str,
        *,
        workers: int,
        cancelled: Callable[[], bool] | None = None,
        opens: Iterable[Path] | None = None,
        preload_models: bool = True,
    ) -> AbstractContextManager[KeptCalls]:
        """Open and settle an ordered call set within the admitted worker count."""
        ...


@dataclass(frozen=True, slots=True)
class KeptWorkerAdmission:
    """The admitted worker count and the factory that opens its calls."""

    width: int
    calls: KeptCallFactory


class ExecutionPort(Protocol):
    """Run an admitted callable under the owner's execution budget."""

    def submit[T](
        self, action: Callable[[], T], *, lane: ExecutionLane = "background"
    ) -> Future[T]:
        """Queue work in its lane and return its completion."""
        ...

    def running(
        self,
        execution_id: UUID,
        timeout: float | None,
        heartbeat: ExecutionHeartbeat,
        *,
        publication_check: PublicationCheck | None = None,
    ) -> AbstractContextManager[None]:
        """Own a running execution until its work and heartbeat settle."""
        ...

    def cancel(self, execution_id: UUID | None) -> None:
        """Stop the matching live execution after its authority accepts cancellation."""
        ...

    def register_pool[T](self, pool: T, *, name: str, host_lifetime: bool = False) -> T:
        """Register a pool and declare when its bounded workers live with the Host."""
        ...

    def hand_back_pool(self, pool: Any) -> bool:
        """Release a running Task-owned executor from its Task, so it outlives the Task."""
        ...

    def adopt_pool(self, pool: ProcessPoolExecutor, *, name: str) -> None:
        """Enroll a running executor the Host holds in the current Task."""
        ...

    def loky_stream[T](
        self, calls: Iterable[LokyCall[T]], *, workers: int, name: str
    ) -> AbstractContextManager[Iterator[T]]:
        """Stream a Task's memmapped fold results from its own processes."""
        ...

    def kept_worker_admission(self) -> KeptWorkerAdmission | None:
        """Read this Task's admitted kept workers and their call factory."""
        ...

    def close_idle_loky(self, *, deadline: float | None = None) -> None:
        """Close this Host's one idle fold executor during shutdown."""
        ...
