"""Timestamp MCP frames in the release boot process."""

import json
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import BinaryIO


class Wire:
    def __init__(self, pipe: BinaryIO, trace: Path) -> None:
        self.pipe, self.trace = pipe, trace

    def record(self, line: bytes) -> None:
        row = json.dumps([time.monotonic_ns(), json.loads(line)])
        with self.trace.open("a", encoding="utf-8") as stream:
            stream.write(row + "\n")

    def __iter__(self) -> Iterator[bytes]:
        for line in self.pipe:
            self.record(line)
            yield line

    def write(self, line: bytes) -> int:
        written = self.pipe.write(line)
        self.pipe.flush()
        self.record(line)
        return written

    def flush(self) -> None:
        self.pipe.flush()


if __name__ == "__main__":
    source = Path(sys.argv[1])
    boot = sys.argv[2]
    sys.argv[1:3] = []
    sys.stdin = SimpleNamespace(buffer=Wire(sys.stdin.buffer, source / "from-app.jsonl"))
    sys.stdout = SimpleNamespace(
        buffer=Wire(sys.stdout.buffer, source / "from-server.jsonl"),
        flush=sys.stdout.flush,
    )
    exec(compile(boot, "<release boot>", "exec"), {"__name__": "__main__"})
