"""Native request replay uses the host's captured bytes and never sends in these tests."""

import json
from io import BytesIO
from uuid import UUID

import pytest

from devtools.evaluation import request_replay as replay

TEST_SOURCE = "src/devtools/evaluation/request_replay.py"
SESSION = str(UUID(int=1, version=4))


@pytest.mark.proves("evaluation.native_request_replay_uses_exact_capture")
def test_native_request_replay_uses_exact_bytes_and_requires_capture(tmp_path, capsys, monkeypatch):
    """A successful lead request replays offline and a missing step names the refusal."""
    capture = tmp_path / "requests"
    capture.mkdir()
    request = capture / "lead.request.json"
    response = capture / "lead.response.json"
    request.write_bytes(b'{\r\n  "messages": [ ], "stream": true\r\n}\n')
    response.write_text('{"stop_reason":"tool_use"}', encoding="utf-8")
    index = {
        "session_id": SESSION,
        "query_source": "sdk",
        "request_file": request.name,
        "response_file": response.name,
    }
    rows = (
        index | {"query_source": "compact", "request_file": "unrelated.request.json"},
        index | {"query_source": "repl_main_thread", "request_file": "unrelated.request.json"},
        index
        | {"session_id": str(UUID(int=2, version=4)), "request_file": "unrelated.request.json"},
        index,
    )
    (capture / "index.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
    )

    def refused(*_):
        pytest.fail("offline replay must never reach the provider")

    monkeypatch.setattr(replay, "HTTPSConnection", refused)
    command = ["--run", str(tmp_path), "--host", "claude-code", "--session", SESSION, "--step"]
    assert replay.main([*command, "1"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["request_equal"] and not result["sent"] and result["prefix"] == "unproved"
    assert result["first_differing_byte"] is None
    assert replay.first_difference(BytesIO(b"abc"), iter([b"a", b"xc"])) == 1
    assert replay.main([*command, "2"]) == 1
    assert json.loads(capsys.readouterr().out)["reason"].startswith("request_capture.step_unproved")

    run_root = tmp_path / "registered-runs"
    date = "2026-01-02"

    def record_leg(run, kind="seeded"):
        fresh = run / "fresh"
        fresh.mkdir(parents=True)
        (run / "README.md").write_text("State: active\n", encoding="utf-8")
        scenario = run / "scenario.json"
        scenario.write_text("{}", encoding="utf-8")
        leg = {"host": "claude-code", kind: str(scenario), "date": date}
        (run / "leg.json").write_text(json.dumps(leg), encoding="utf-8")
        env = {}
        lead = {"host": leg["host"], "session": SESSION, "date": date}
        lead |= replay.launch_capture(env, fresh, leg["host"], (kind, scenario))
        assert env[replay.RAW_BODIES] == f"file:{run / 'requests'}"
        (fresh / "session.json").write_text(json.dumps(lead), encoding="utf-8")
        return leg, lead

    record_leg(tmp_path)
    with pytest.raises(replay.CaptureError, match=r"request_capture\.paid_run_unproved"):
        replay.admit_paid_replay(tmp_path, SESSION, run_root=run_root)
    admitted = run_root / "seeded"
    leg, lead = record_leg(admitted)
    replay.admit_paid_replay(admitted, SESSION, run_root=run_root)
    recording = run_root / "recorded"
    record_leg(recording, kind="recorded")
    replay.admit_paid_replay(recording, SESSION, run_root=run_root)
    with pytest.raises(replay.CaptureError, match=r"request_capture\.paid_run_unproved"):
        replay.admit_paid_replay(admitted, str(UUID(int=2, version=4)), run_root=run_root)
    manifest = admitted / "fresh/session.json"
    launch_without_capture = {key: value for key, value in lead.items() if key != "request_capture"}
    manifest.write_text(json.dumps(launch_without_capture), encoding="utf-8")
    with pytest.raises(replay.CaptureError, match=r"request_capture\.paid_run_unproved"):
        replay.admit_paid_replay(admitted, SESSION, run_root=run_root)
    manifest.write_text(json.dumps(lead), encoding="utf-8")
    (admitted / "leg.json").write_text(
        json.dumps(leg | {"real_use": {"scenario": "person"}}), encoding="utf-8"
    )
    with pytest.raises(replay.CaptureError, match=r"request_capture\.paid_run_unproved"):
        replay.admit_paid_replay(admitted, SESSION, run_root=run_root)


@pytest.mark.proves("evaluation.native_request_replay_uses_exact_capture")
def test_a_kept_codex_rollout_names_the_missing_wire_request(tmp_path):
    """Conversation messages and usage records give no exact outbound request."""
    folder = tmp_path / "rollouts"
    folder.mkdir()
    path = folder / f"rollout-example-{SESSION}-evidence.jsonl"
    rows = (
        {"type": "session_meta", "payload": {"id": SESSION}},
        {"type": "response_item", "payload": {"type": "message"}},
        {"type": "token_usage_record", "payload": {"input_tokens": 7}},
    )
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    result = replay.codex_rollout(tmp_path, SESSION)
    assert result["host"] == "codex" and result["usage_records"] == 1
    assert not result["exact_request"] and result["prefix"] == "unproved"
    assert result["reason"] == "request_capture.rollout_has_no_exact_request"
