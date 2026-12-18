"""Run an Inspect task with its traces, cache and logs inside an owned run."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from inspect_ai import Task
    from inspect_ai.log import EvalLog


def run_inspect_task(task: Task, run: Path, *, log_dir: Path, **options: Any) -> list[EvalLog]:
    """Keep the optional evaluator unloaded until a task actually runs."""
    from inspect_ai import eval as inspect_eval  # lazy: deterministic readers do not run Inspect
    from inspect_ai._util import appdirs  # lazy: only Inspect tasks need these roots

    kept = appdirs.user_data_path, appdirs.user_cache_path
    appdirs.user_data_path = lambda name: run / "inspect-data" / name
    appdirs.user_cache_path = lambda name: run / "inspect-cache" / name
    try:
        return inspect_eval(task, log_dir=str(log_dir), display="none", **options)
    finally:
        appdirs.user_data_path, appdirs.user_cache_path = kept
