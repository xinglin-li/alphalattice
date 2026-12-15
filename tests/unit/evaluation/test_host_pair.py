"""Two real uses' kept runs render one blind page and a separate key."""

import json
import re

import pytest

from devtools.evaluation.host_pair import final_report, render

TEST_SOURCE = "src/devtools/evaluation/host_pair.py"
pytestmark = pytest.mark.proves("evaluation.two_real_uses_compare_blind")
DAYS = ("first-day", "next-day")


@pytest.mark.parametrize(
    ("stream", "said"),
    [
        pytest.param(
            [{"type": "result", "result": "Working."}, {"type": "result", "result": "Report."}],
            "Report.",
            id="result",
        ),
        pytest.param([{"type": "system"}], None, id="none"),
    ],
)
def test_a_kept_turns_final_report_is_its_last_result(stream, said):
    """requirement: a report kept before it carried its final message takes it from its report
    turn's stream, the last result the turn gave the person, and none when it gave none."""
    assert final_report(stream) == said


def kept_run(root, host, *, model, final, dollars, floor=False):
    """A native leg's run folder with its first day kept and its next day not: a Codex day's
    final message is in its report, a Claude Code day's complete result in its report turn's
    stream; a cost kept as a floor says so."""
    (root / "leg").mkdir(parents=True)
    (root / "leg" / "leg.json").write_text(
        json.dumps({"host": host, "real_use": {"scenario": "full"}}), encoding="utf-8"
    )
    stage = root / "leg" / "real-use" / "first-day"
    (stage / "report").mkdir(parents=True)
    (stage / "session.json").write_text(json.dumps({"date": "2026-12-10"}), encoding="utf-8")
    usage = {"responses": 3, "input_tokens": 10, "cache_read_tokens": 200}
    usage |= {"cache_write_tokens": 0, "output_tokens": 30, "usd": dollars}
    stages = {"task:workspace_preparation": 7.0, f"agent:tool {host}-tool": 1.0, "cli:2>&1 |": 1.0}
    report = {
        "minutes_to_report": 30.0,
        "alphalattice_minutes": 20.0,
        "agent_only_minutes": 9.0,
        "idle_minutes": {"host": 9.5, "agent": 18.0},
        "model_calls": 3,
        "stage_minutes": stages,
        "cost": {
            "by_role": {"lead": {model: usage}},
            "usd_total": dollars,
            "subagent_transcripts": 0,
            "subagents_spawned": 0,
            "unpriced_models": [],
        }
        | ({"usd_floor": True} if floor else {}),
        "defects": {"refusals": [], "stalls": [], "interventions": []},
    }
    report["final_report"] = final if host == "codex" else final.split(": ")[-1]
    if host != "codex":  # its report holds only the closing block; its stream the whole result
        stream = json.dumps({"type": "result", "result": final})
        (stage / "turn-2-stdout.jsonl").write_text(stream + "\n", encoding="utf-8")
    (stage / "report" / "report.json").write_text(json.dumps(report), encoding="utf-8")
    return root


@pytest.mark.parametrize("draw", [0, 1], ids=["first-is-a", "second-is-a"])
def test_two_runs_render_one_blind_page_and_a_separate_key(tmp_path, draw):
    """requirement: the page shows both runs' readings by role in one table, a floor cost as at
    least that much, and both final reports in full under A and B only, a host's or model's name
    replaced and a day not kept as not kept; which run is A is drawn and kept only in the key."""
    claude = kept_run(
        tmp_path / "one",
        "claude-code",
        model="claude-haiku-5-5",
        final="Claude Code with Haiku: hold the book.",
        dollars=1.5,
    )
    codex = kept_run(
        tmp_path / "two", "codex", model="gpt-6-luna", final="Hold.", dollars=0.25, floor=True
    )
    days = {"days": [{"day": "first-day", "report_turn": 2}, {"day": "next-day", "report_turn": 1}]}
    page = render((claude, codex), tmp_path / "out", draw=lambda _n: draw, named_by=lambda _: days)
    text = page.read_text(encoding="utf-8")
    key = json.loads((page.parent / "comparison-key.json").read_text(encoding="utf-8"))
    first, second = ("A", "B") if draw == 0 else ("B", "A")
    assert page.name == "comparison.md"
    assert key[first]["host"] == "claude-code" and key[second]["host"] == "codex"
    assert key[first]["host_words_replaced"] == 2 and key[second]["host_words_replaced"] == 0
    for hidden in ("claude", "codex", "haiku", "luna", "gpt-6", "-tool"):
        assert hidden not in text.lower()
    replaced = key[first]["host_words_replaced"] + key[second]["host_words_replaced"]
    assert text.count("[agent]") == 1 + replaced  # the page's own note names it once
    table = [re.split(r"(?<!\\)\|", line)[1:-1] for line in text.splitlines() if line[:1] == "|"]
    header = ["Reading", *(f"{label}, {day}" for day in DAYS for label in "AB")]
    assert [cell.strip() for cell in table[0]] == header
    assert {len(row) for row in table} == {5}  # a bar inside a cell is escaped, never a column
    cost = next(line for line in text.splitlines() if line.startswith("| Cost, US dollars |"))
    shown = {first: "1.5", second: "at least 0.25"}
    assert cost.split(" | ")[1:3] == [shown["A"], shown["B"]]
    order = ["| Cost, US dollars |", "| lead: dollars |", "| Stalls |", "| Stage agent:tool,"]
    assert [text.index(row) for row in order] == sorted(text.index(row) for row in order)
    for label in ("A", "B"):
        assert f"## first-day: {label}'s final report to the person\n\n> " in text
        assert f"## next-day: {label}'s final report to the person\n\nnot kept" in text
