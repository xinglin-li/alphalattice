"""Process-wide numerical limits and readback of the libraries they hold."""

from __future__ import annotations

import os
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from functools import cache
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from alphalattice.kernel.config import Change, native_override

from .cpu_budget import BLAS_THREAD_CAP, BLAS_THREAD_VARIABLES

SINGLE_THREAD_NUMERICAL_WIDTH = 1
"""The width requested by recipes that seal single-threaded arithmetic."""
_SNAPSHOT_ATTEMPTS = 16
OPENMP_SEARCH = "DYLD_FALLBACK_LIBRARY_PATH"
"""The folders macOS looks in last for a library, read once as a process starts."""
INSTALLED_OPENMP = (
    "/opt/homebrew/opt/libomp/lib/libomp.dylib",
    "/opt/local/lib/libomp/libomp.dylib",
)
"""Where LightGBM's own package looks: Homebrew's runtime and MacPorts'."""
_OPENMP_SEARCH_DEFAULT = os.pathsep.join(("/usr/local/lib", "/usr/lib"))


def bundled_openmp() -> Path | None:
    """The OpenMP runtime scikit-learn's macOS wheel ships; LightGBM's needs one and ships none."""
    if sys.platform != "darwin":
        return None
    package = find_spec("sklearn")
    if package is None or package.origin is None:
        return None
    runtime = Path(package.origin).with_name(".dylibs") / "libomp.dylib"
    return runtime if runtime.is_file() else None


def openmp_search(inherited: str | None) -> str | None:
    """The library folders a process starts with, so LightGBM finds the bundled OpenMP runtime;
    None when nothing changes: where the person installed a runtime, that one loads as before."""
    runtime = bundled_openmp()
    if runtime is None or any(Path(path).is_file() for path in INSTALLED_OPENMP):
        return None
    folder, searched = str(runtime.parent), inherited or _OPENMP_SEARCH_DEFAULT
    return None if folder in searched.split(os.pathsep) else searched + os.pathsep + folder


def numerical_thread_counts() -> tuple[tuple[str, int], ...]:
    """Each loaded numerical library's thread count, by its API (a BLAS, OpenMP), as recorded.

    A BLAS sum split across threads can change a number's last bits. Record the highest
    thread count any library of each API used.

    Returns:
        ``(api, threads)`` pairs, in API order; empty when no such library is loaded.
    """
    found: dict[str, int] = {}
    for library in numerical_thread_pools():
        api, threads = library.get("internal_api"), library.get("num_threads")
        if isinstance(api, str) and type(threads) is int:
            found[api] = max(found.get(api, 0), threads)
    return tuple(sorted(found.items()))


_THREAD_POOLS_LOCK = threading.Lock()
_THREAD_POOLS: tuple[tuple[int, ...], Any] | None = None


@cache
def _module_lister() -> Any:
    """kernel32's module enumeration with its declared signature (pointer-sized handles)."""
    if sys.platform != "win32":
        raise OSError("Windows module enumeration is unavailable")
    import ctypes  # lazy: the Windows module enumeration path alone
    from ctypes import wintypes  # lazy: Windows module enumeration types

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.GetCurrentProcess.argtypes = []
    lister = kernel.K32EnumProcessModulesEx
    lister.restype = wintypes.BOOL
    lister.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.HMODULE),
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.DWORD,
    ]
    return kernel


def _loaded_module_handles() -> tuple[int, ...] | None:
    """Every module the process has loaded, in one Windows call; None where it is not offered."""
    if os.name != "nt":
        return None
    import ctypes  # lazy: read Windows module handles only on Windows
    from ctypes import wintypes  # lazy: Windows module handle types

    kernel = _module_lister()
    process = kernel.GetCurrentProcess()
    width = ctypes.sizeof(wintypes.HMODULE)
    count = 1024
    for _ in range(_SNAPSHOT_ATTEMPTS):
        handles = (wintypes.HMODULE * count)()
        needed = wintypes.DWORD()
        if not kernel.K32EnumProcessModulesEx(
            process, handles, count * width, ctypes.byref(needed), 3
        ):
            return None
        if needed.value <= count * width:
            return tuple(int(handle or 0) for handle in handles[: needed.value // width])
        count = needed.value // width + 64
    return None


def _thread_pool_controller() -> Any:
    """The threadpoolctl view of the loaded numerical libraries, reused while no module loads.

    Building the view asks every loaded module for its path, about 10 ms on Windows, and a
    model scope builds it twice for each fit or prediction. On Windows, reuse requires a
    matching module snapshot; a change during discovery is retried. If snapshots stay
    unstable or unavailable, discovery refuses. Elsewhere the view is built each time.
    """
    global _THREAD_POOLS
    from threadpoolctl import ThreadpoolController  # lazy: numerical scope

    with _THREAD_POOLS_LOCK:
        for attempt in range(_SNAPSHOT_ATTEMPTS):
            loaded = _loaded_module_handles()
            if loaded is None and os.name == "nt":
                _THREAD_POOLS = None
                if attempt == _SNAPSHOT_ATTEMPTS - 1:
                    raise RuntimeError("numerical thread-pool module snapshot unavailable")
                continue
            if loaded is not None and _THREAD_POOLS is not None and _THREAD_POOLS[0] == loaded:
                return _THREAD_POOLS[1]
            try:
                controller = ThreadpoolController()
            except OSError as error:
                # A DLL unloaded between threadpoolctl's module list and its path lookup.
                # Retry the complete discovery, never use a partial controller.
                _THREAD_POOLS = None
                if str(error) != "GetModuleFileNameEx failed" or attempt == _SNAPSHOT_ATTEMPTS - 1:
                    raise
                continue
            after = _loaded_module_handles() if loaded is not None else None
            if loaded is not None and loaded != after:
                _THREAD_POOLS = None
                if attempt == _SNAPSHOT_ATTEMPTS - 1:
                    raise RuntimeError("numerical thread-pool modules changed during discovery")
                continue
            _THREAD_POOLS = (loaded, controller) if loaded is not None else None
            return controller
    raise AssertionError("unreachable thread-pool discovery")


def numerical_thread_pools() -> list[dict[str, Any]]:
    """Each loaded numerical library, its API and live threads, as ``threadpool_info()`` lists."""
    return list(_thread_pool_controller().info())


_LIMITS: list[int] = []
_UNLIMITED: list[tuple[Any, Any]] = []
"""Each setting since the first scope opened: the pool view it went through and threadpoolctl's
limiter of it. The last scope to close undoes them in reverse, so every pool, one a nested
scope's preload loaded included, returns to the count it had before the owner first set it."""
_LIMITS_LOCK = threading.Lock()


def _hold(limits: int, view: Any) -> None:
    """Set the pools in ``view``, kept for the last close to undo: OpenMP to ``limits``, BLAS to
    at most `BLAS_THREAD_CAP`, and SciPy's own BLAS copy to one thread.

    Each OpenBLAS thread commits its own buffer, and SciPy ships a second OpenBLAS beside
    NumPy's, so every copy run wide doubles a memory budget's commit for nothing: SciPy's BLAS
    work here (`eigvalsh` on a covariance, scikit-learn's coordinate descent) is as fast or
    faster on one thread, and NumPy's (a Ridge gram and its eigh) no faster past eight.
    """
    pools = view.info()
    blas = [pool["filepath"] for pool in pools if pool.get("user_api") == "blas"]
    scipy = [path for path in blas if _scipy_blas(path)]
    numpy = [path for path in blas if path not in scipy]
    openmp = [pool["filepath"] for pool in pools if pool.get("user_api") == "openmp"]
    # One limiter for each pool, never one for every BLAS at once: raising SciPy's copy past one
    # thread, even for an instant, commits its buffers for the process's life.
    for paths, width in ((openmp, limits), (numpy, min(limits, BLAS_THREAD_CAP)), (scipy, 1)):
        if paths:
            _UNLIMITED.append((view, view.select(filepath=paths).limit(limits=width)))


def _scipy_library_roots() -> tuple[str, ...]:
    """Where SciPy's own native libraries are installed: its package and its vendored folder."""
    import scipy  # lazy: located only once a scope holds BLAS

    package = os.path.dirname(os.path.abspath(scipy.__file__))
    return tuple(
        os.path.normcase(root) + os.sep
        for root in (package, os.path.join(os.path.dirname(package), "scipy.libs"))
    )


def _scipy_blas(filepath: str | None) -> bool:
    """Whether a BLAS library is SciPy's own copy, not the one NumPy links."""
    return filepath is not None and os.path.normcase(os.path.abspath(filepath)).startswith(
        _scipy_library_roots()
    )


def _blas_pools(view: Any) -> frozenset[str]:
    """The BLAS libraries in a pool view, by file."""
    pools = view.info()
    return frozenset(pool["filepath"] for pool in pools if pool.get("user_api") == "blas")


def _load_limited_libraries(*, preload_models: bool) -> None:
    """Load the numerical libraries a limit holds before it is set: one first loaded inside a
    limited block would start at its own default threads, which the limit never reaches."""
    if "scipy.linalg" not in sys.modules:
        _load_scipy_blas_at_one()

    if not preload_models:
        return
    import sklearn  # noqa: F401  # lazy: the OpenMP runtime scikit-learn's estimators use

    with suppress(ImportError, OSError):  # LightGBM needs its OpenMP runtime to load at all
        import lightgbm  # noqa: F401  # lazy: LightGBM's own OpenMP runtime


def _load_scipy_blas_at_one() -> None:
    """Load SciPy's own OpenBLAS at one thread: the width it loads at commits a buffer per
    thread for the process's life, and a scope holds it at one thread (`_hold`). The BLAS
    variables are the process's native startup values again once it has loaded."""
    with native_override(
        Change("scipy-blas-load", dict.fromkeys(sorted(BLAS_THREAD_VARIABLES), "1"))
    ):
        import scipy.linalg  # noqa: F401  # lazy: SciPy's BLAS


def _take_blas_control() -> None:
    """Let this thread set OpenBLAS's shared pool. threadpoolctl gives that pool to the first
    thread that sets it, for as long as that thread lives, and ignores every other thread's
    setting; a scope here is the process's, set and restored by whichever thread opens or closes
    it, so each setting under `_LIMITS_LOCK` takes the pool first."""
    from threadpoolctl import OpenBLASController  # lazy: quant.

    OpenBLASController.clear_controlling_thread(force=True)


@contextmanager
def limit_numerical_threads(limits: int, *, preload_models: bool) -> Iterator[None]:
    """Limit the numerical libraries' threads in the block, as ``threadpool_limits`` does.

    The libraries it holds are loaded first, so one an adapter imports at its first fit runs
    at the limit too: every BLAS library the product's numerical code uses is in that preload.
    The limit is the process's, so the scopes of Tasks running at once share it: the libraries
    run at the fewest threads any open scope asks for, and only the last scope to close
    restores the counts from before the first, so a scope closing early leaves no other
    unlimited. A nested scope's preload is held at the limit as that scope opens. A BLAS
    library loaded inside a scope bypassed the preload: that scope's close refuses it by name,
    after holding it at the limit of any scope still open.
    """
    with _LIMITS_LOCK:
        # under the scope lock: the process-wide SciPy load override has one owner, and the pool
        # view below is taken only once every preloaded library has finished loading
        _load_limited_libraries(preload_models=preload_models)
        _take_blas_control()
        held, view = min(_LIMITS, default=None), _thread_pool_controller()
        opened = view, _blas_pools(view)  # read before any setting a refusal would leave
        # nothing recorded: no pool was seen (macOS's Accelerate reports none), so hold again
        if held is None or limits < held or not _UNLIMITED or view is not _UNLIMITED[-1][0]:
            _hold(limits if held is None else min(limits, held), view)
        _LIMITS.append(limits)
    try:
        yield
    finally:
        with _LIMITS_LOCK:
            _take_blas_control()
            _LIMITS.remove(limits)
            try:  # a refused discovery still restores: the last close undoes every setting
                view = _thread_pool_controller()  # the same view while no module has loaded
                late = sorted(_blas_pools(view) - opened[1]) if view is not opened[0] else []
                if _LIMITS and (late or limits < min(_LIMITS)):
                    _hold(min(_LIMITS), view)
            finally:
                while not _LIMITS and _UNLIMITED:
                    _UNLIMITED.pop()[1].restore_original_limits()
        if late:
            raise RuntimeError(
                "a BLAS library loaded inside a numerical thread limit, outside its preload: "
                + ", ".join(late)
            )
