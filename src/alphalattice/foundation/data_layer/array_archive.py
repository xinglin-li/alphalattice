"""The array owner's packed archive I/O and NPY view, without the columnar store's imports."""

from __future__ import annotations

from collections.abc import Mapping
from io import BytesIO
from pathlib import Path
from typing import Any, BinaryIO, Final, cast

import numpy as np
import numpy.typing as npt
from numpy.lib.npyio import NpzFile


def open_npz(source: Path | BinaryIO) -> NpzFile:
    """Open a packed archive for selective, writable reads. Its caller owns the handle."""
    return cast(NpzFile, np.load(source, allow_pickle=False))


def write_npz(stream: BinaryIO, arrays: Mapping[str, npt.NDArray[Any]]) -> None:
    """Write the ordered arrays to a stream without buffering the whole archive."""
    np.savez(stream, **arrays)


def immutable_npy_array(payload: bytes) -> npt.NDArray[Any]:
    """View an NPY body's ordinary values directly in immutable bytes."""
    header = BytesIO(payload)
    read_header = _NPY_HEADERS.get(np.lib.format.read_magic(header))
    shape, fortran, dtype = read_header(header) if read_header is not None else ((), False, None)
    if dtype is None or dtype.hasobject:
        header.seek(0)
        decoded = np.lib.format.read_array(header, allow_pickle=False)
        return np.frombuffer(decoded.tobytes(order="C"), dtype=decoded.dtype).reshape(decoded.shape)
    count = int(np.prod(shape, dtype=np.int64))
    array = np.frombuffer(payload, dtype=dtype, count=count, offset=header.tell())
    return array.reshape(shape, order="F" if fortran else "C")


_NPY_HEADERS: Final = {
    (1, 0): np.lib.format.read_array_header_1_0,
    (2, 0): np.lib.format.read_array_header_2_0,
}
"""The ``.npy`` header forms a view reads; numpy decodes any other."""
