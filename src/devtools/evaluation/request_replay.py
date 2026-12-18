"""Inspect a native leg's request capture or kept rollout without exposing its contents.

Run with PYTHONPATH=src python -m devtools.evaluation.request_replay --run LEG --host HOST
--session UUID. Claude Code also takes --step N (one-based successful lead requests).
Only an explicit --send makes a paid Anthropic Messages request using ANTHROPIC_API_KEY.
The byte comparison is against the captured body. Claude Code can redact thinking content
before capture, and its files do not provide the original HTTP headers.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from collections.abc import Iterator
from functools import partial
from http.client import HTTPException, HTTPResponse, HTTPSConnection
from pathlib import Path
from typing import Any, BinaryIO, Literal
from uuid import UUID

RAW_BODIES = "OTEL_LOG_RAW_API_BODIES"
LEAD_SOURCE = "sdk"
type CaptureScenario = tuple[Literal["seeded", "recorded"], Path]
BLOCK = 64 * 1024
STOP_REASONS = {
    "end_turn",
    "tool_use",
    "pause_turn",
    "max_tokens",
    "stop_sequence",
    "refusal",
    "model_context_window_exceeded",
    "compaction",
}
ROLLOUT_RECORDS = {
    "session_meta",
    "event_msg",
    "response_item",
    "world_state",
    "turn_context",
    "token_usage_record",
    "inter_agent_communication_metadata",
    "compacted",
}
WIRE_FIELDS = {"request", "request_body", "raw_request", "body_ref", "http_request"}
RUN_NOT_OWNED = "native_leg.run_not_owned: name an active run from tools/run_dir.py"


class CaptureError(ValueError):
    """A named refusal safe to report without a body, credentials or provider response."""


def workshop_run_root(path: Path) -> Path:
    """Find run-artifacts through the workshop marker above a checkout or source file."""
    for parent in path.resolve().parents:
        if (parent / "tools/container-roots.json").is_file():
            return parent / "run-artifacts"
    raise SystemExit(RUN_NOT_OWNED)


def owned_folder(run: Path, name: str, run_root: Path) -> Path:
    """Return one physical folder of an active managed run."""
    readme, out = run / "README.md", run / name
    if not (
        run.resolve() == run.absolute()
        and run.absolute().is_relative_to(run_root)
        and readme.is_file()
        and "State: active" in readme.read_text("utf-8")
        and (not out.exists() or out.resolve() == out.absolute())
    ):
        raise SystemExit(RUN_NOT_OWNED)
    return out


def _inside(folder: Path, name: str | Path) -> Path:
    path = folder / name
    if path.parent != folder or path.resolve() != path:
        raise CaptureError(f"request_capture.outside_run: {path}")
    return path


def requests_directory(run: Path) -> Path:
    """The one physical capture folder, reached without an alias."""
    return _inside(run.absolute(), "requests")


def admit_paid_replay(run: Path, session: str, *, run_root: Path | None = None) -> None:
    """Bind a paid request to the capture named by a native launch manifest."""
    run = run.absolute()
    try:
        if run_root is None:
            run_root = workshop_run_root(Path(__file__))
        if run == run_root:
            raise ValueError
        owned_folder(run, "requests", run_root)
        leg = json.loads(_inside(run, "leg.json").read_bytes())
        fresh = _inside(run, "fresh")
        lead = json.loads(_inside(fresh, "session.json").read_bytes())
        capture = lead["request_capture"]
        kind = capture["kind"]
        scenario = _inside(run, capture["scenario"])
        if (
            leg.get("real_use")
            or leg.get("follow")
            or leg["host"] != "claude-code"
            or lead["host"] != leg["host"]
            or lead["session"] != session
            or lead["date"] != leg["date"]
            or kind not in ("seeded", "recorded")
            or leg[kind] != str(scenario)
            or not scenario.is_file()
        ):
            raise ValueError
    except (SystemExit, OSError, TypeError, KeyError, ValueError, AttributeError):
        raise CaptureError(
            f"request_capture.paid_run_unproved: {run} has no captured evaluation lead {session}"
        ) from None


def configure_capture(
    env: dict[str, str], run: Path, *, admitted: bool, person: Path | None = None
) -> None:
    """Add file capture only to a launch on admitted evaluation data."""
    inherited = env.pop(RAW_BODIES, None)
    if person is not None:
        if admitted or inherited is not None:
            raise CaptureError(f"request_capture.person_folder: {person}")
        return
    if not admitted:
        if inherited is not None:
            raise CaptureError(f"request_capture.data_unproved: {run}")
        return
    path = requests_directory(run)
    expected = f"file:{path}"
    if inherited is not None and inherited != expected:
        raise CaptureError(f"request_capture.outside_run: use {path} for {run}")
    path.mkdir(exist_ok=True)
    env[RAW_BODIES] = expected


def launch_capture(
    env: dict[str, str], fresh: Path, host: str, capture: CaptureScenario | None
) -> dict[str, dict[str, str]]:
    """Configure capture and return its provenance for the native session manifest."""
    if capture is None or host != "claude-code":
        configure_capture(env, fresh, admitted=False)
        return {}
    kind, scenario = capture
    configure_capture(env, fresh.parent, admitted=True)
    return {"request_capture": {"kind": kind, "scenario": str(scenario.resolve())}}


def _rows(path: Path) -> Iterator[dict[str, Any]]:
    try:
        with path.open(encoding="utf-8") as log:
            for number, line in enumerate(log, start=1):
                try:
                    row = json.loads(line)
                except ValueError:
                    raise CaptureError(f"request_capture.unreadable: {path}:{number}") from None
                if not isinstance(row, dict):
                    raise CaptureError(f"request_capture.unreadable: {path}:{number}")
                yield row
    except FileNotFoundError:
        raise CaptureError(f"request_capture.missing: {path}") from None
    except (OSError, UnicodeError):
        raise CaptureError(f"request_capture.unreadable: {path}") from None


def _recorded_step(run: Path, session: str, step: int) -> tuple[Path, Path]:
    folder = requests_directory(run)
    index = _inside(folder, "index.jsonl")
    for row in _rows(index):
        if row.get("session_id") != session or row.get("query_source") != LEAD_SOURCE:
            continue
        step -= 1
        if step:
            continue
        paths = []
        for field, suffix in (
            ("request_file", ".request.json"),
            ("response_file", ".response.json"),
        ):
            value = row.get(field)
            if not isinstance(value, str) or not value.endswith(suffix):
                raise CaptureError(f"request_capture.step_unproved: {index} lacks {field}")
            path = _inside(folder, value)
            if not path.is_file():
                raise CaptureError(f"request_capture.missing: {path}")
            if path.stat().st_nlink != 1:
                raise CaptureError(f"request_capture.outside_run: linked capture {path}")
            paths.append(path)
        return paths[0], paths[1]
    raise CaptureError(
        f"request_capture.step_unproved: {session} has no such lead request in {index}"
    )


def _blocks(stream: BinaryIO) -> Iterator[bytes]:
    return iter(partial(stream.read, BLOCK), b"")


def first_difference(recorded: BinaryIO, rebuilt: Iterator[bytes]) -> int | None:
    """Return the first unequal byte's zero-based offset, including a length difference."""
    offset = 0
    for block in rebuilt:
        expected = recorded.read(len(block))
        if block != expected:
            return offset + next(
                (
                    i
                    for i, (left, right) in enumerate(zip(expected, block, strict=False))
                    if left != right
                ),
                len(expected),
            )
        offset += len(block)
    return offset if recorded.read(1) else None


def _stop_reason(value: object) -> str | None:
    return value if isinstance(value, str) and value in STOP_REASONS else None


def _response_kind(response: HTTPResponse) -> str | None:
    if response.headers.get_content_type() != "text/event-stream":
        return _stop_reason(json.load(response).get("stop_reason"))
    reason = None
    event = b""
    for line in response:
        if line.startswith(b"event:"):
            event = line[6:].strip()
        elif line.startswith(b"data:") and event == b"message_delta":
            reason = _stop_reason(json.loads(line[5:]).get("delta", {}).get("stop_reason"))
        elif line.startswith(b"data:") and event == b"message_stop":
            return reason
        elif event == b"error":
            return None
    return None


def _send(body: BinaryIO) -> str | None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise CaptureError("request_capture.send_credential_missing: set ANTHROPIC_API_KEY")
    if os.environ.get("ALPHALATTICE_NETWORK_DISABLED") == "1":
        raise CaptureError("request_capture.send_refused: network is disabled")
    connection = HTTPSConnection("api.anthropic.com", timeout=120)
    try:
        connection.request(
            "POST",
            "/v1/messages",
            body=_blocks(body),
            headers={
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
                "content-length": str(os.fstat(body.fileno()).st_size),
            },
        )
        with connection.getresponse() as response:
            if not 200 <= response.status < 300:
                raise CaptureError(
                    f"request_capture.send_refused: Anthropic HTTP {response.status}"
                )
            return _response_kind(response)
    except (HTTPException, OSError, TypeError, AttributeError, json.JSONDecodeError):
        raise CaptureError("request_capture.send_unproved: unreadable Anthropic response") from None
    finally:
        connection.close()


def claude_step(run: Path, session: str, step: int, *, send: bool) -> dict[str, Any]:
    """Rebuild only the selected request, preserving its native file's bytes."""
    if send:
        admit_paid_replay(run, session)
    request, response = _recorded_step(run, session, step)
    with request.open("rb") as recorded, request.open("rb") as rebuilt:
        if os.fstat(recorded.fileno()).st_size == 0:
            raise CaptureError(f"request_capture.step_unproved: empty {request}")
        difference = first_difference(recorded, _blocks(rebuilt))
        result = dict(
            host="claude-code",
            session=session,
            step=step,
            request_equal=difference is None,
            first_differing_byte=difference,
            sent=False,
            prefix="unproved",
        )
        if not send or difference is not None:
            return result
        with response.open("rb") as source:
            recorded_kind = _stop_reason(json.load(source).get("stop_reason"))
        if recorded_kind is None:
            raise CaptureError(
                f"request_capture.action_unproved: {response} has no known stop reason"
            )
        rebuilt.seek(0)
        actual_kind = _send(rebuilt)
    return result | dict(
        sent=True,
        recorded_next_action=recorded_kind,
        replayed_next_action=actual_kind,
        next_action_equal=actual_kind == recorded_kind,
    )


def codex_rollout(run: Path, session: str) -> dict[str, Any]:
    """Read the one kept rollout admitted by session, without inferring a wire request."""
    folder = _inside(run.absolute(), "rollouts")
    suffix = f"-{session}-evidence.jsonl"
    try:
        with os.scandir(folder) as entries:
            names = [
                entry.name
                for entry in entries
                if entry.name.startswith("rollout-") and entry.name.endswith(suffix)
            ]
    except FileNotFoundError:
        names = []
    if len(names) != 1:
        raise CaptureError(
            f"request_capture.rollout_unproved: {session} in {folder}, found {len(names)}"
        )
    path = _inside(folder, names[0])
    counts: Counter[str] = Counter()
    for row in _rows(path):
        kind = row.get("type")
        payload = row.get("payload")
        carries_request = WIRE_FIELDS.intersection(row) or (
            isinstance(payload, dict) and WIRE_FIELDS.intersection(payload)
        )
        if not isinstance(kind, str) or kind not in ROLLOUT_RECORDS or carries_request:
            raise CaptureError(f"request_capture.rollout_format_unproved: {path}")
        if kind == "session_meta" and (
            not isinstance(payload, dict) or payload.get("id") != session
        ):
            raise CaptureError(f"request_capture.rollout_session_mismatch: {path}")
        counts[kind] += 1
    if counts["session_meta"] != 1:
        raise CaptureError(f"request_capture.rollout_session_mismatch: {path}")
    return dict(
        host="codex",
        session=session,
        rollout=path.name,
        records=sum(counts.values()),
        usage_records=counts["token_usage_record"],
        exact_request=False,
        prefix="unproved",
        reason="request_capture.rollout_has_no_exact_request",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--host", choices=("claude-code", "codex"), required=True)
    parser.add_argument("--session", type=UUID, required=True)
    parser.add_argument("--step", type=int)
    parser.add_argument("--send", action="store_true", help="make one paid replay request")
    args = parser.parse_args(argv)
    session = str(args.session)
    try:
        if args.host == "codex":
            result = codex_rollout(args.run, session)
            print(json.dumps(result))
            return int(args.send)
        if not args.step or args.step < 1:
            parser.error("Claude Code requires --step N, where N is positive")
        result = claude_step(args.run, session, args.step, send=args.send)
        print(json.dumps(result))
        return int(
            not result["request_equal"] or (args.send and not result.get("next_action_equal"))
        )
    except CaptureError as error:
        print(
            json.dumps(dict(host=args.host, session=session, prefix="unproved", reason=str(error)))
        )
    except (OSError, ValueError, AttributeError):
        print(
            json.dumps(
                dict(
                    host=args.host,
                    session=session,
                    prefix="unproved",
                    reason=f"request_capture.unreadable: {args.run}",
                )
            )
        )
    return 1


if __name__ == "__main__":
    sys.exit(main())
