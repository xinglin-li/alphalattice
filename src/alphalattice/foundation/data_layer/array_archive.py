"""The array owner's packed archive I/O without the columnar store's imports."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, BinaryIO, cast

import numpy as np
import numpy.typing as npt
from numpy.lib.npyio import NpzFile


def open_npz(source: Path | BinaryIO) -> NpzFile:
    """Open a packed archive for selective, writable reads. Its caller owns the handle."""
    return cast(NpzFile, np.load(source, allow_pickle=False))


def write_npz(stream: BinaryIO, arrays: Mapping[str, npt.NDArray[Any]]) -> None:
    """Write the ordered arrays to a stream without buffering the whole archive."""
    np.savez(stream, **arrays)
