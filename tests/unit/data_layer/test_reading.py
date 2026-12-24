"""The reading views' reader: a process that does not answer is ended and refused by name."""

import io
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import reading, sql_read
from alphalattice.foundation.data_layer.market_health import unavailable_market_health

TEST_SOURCE = "src/alphalattice/foundation/data_layer/reading.py"


@pytest.mark.proves("data_layer.daily_market_health_names_unavailable_checks")
def test_daily_health_keeps_each_check_id_when_the_catalog_is_unavailable():
    """An unavailable report keeps its five stable IDs and never reports a zero count."""
    checks = unavailable_market_health()
    assert [check["id"] for check in checks] == [
        "source_freshness",
        "not_null",
        "unique",
        "accepted_values",
        "relationships",
    ]
    assert [(check["status"], check["count"]) for check in checks] == [("UNAVAILABLE", None)] * 5


class _Silent:
    """A reader's process that takes each request and never answers: its output ends only when it
    is killed."""

    def __init__(self) -> None:
        self.stdin, self.stdout = io.BytesIO(), self
        self.code: int | None = None
        self._killed = threading.Event()

    def read(self, _size: int) -> bytes:
        self._killed.wait(10)
        return b""

    def poll(self) -> int | None:
        return self.code

    def kill(self) -> None:
        self.code = -9
        self._killed.set()

    def end(self, *, kill: bool, seconds: float) -> None:  # its owner's end (`PipedService.end`)
        if kill:
            self.kill()


@pytest.mark.proves("data_layer.a_stuck_log_reader_is_ended")
def test_a_reader_that_does_not_answer_is_ended_and_refused_by_name(tmp_path, monkeypatch):
    """A reader's process that never answers is refused past READ_SECONDS, and is ended."""
    monkeypatch.setattr(reading, "READ_SECONDS", 0.2)
    silent = _Silent()
    with ThreadPoolExecutor(max_workers=1) as answers, pytest.raises(DataError) as refused:
        reading._ask(silent, ("experience", {"limit": 1}), answers, tmp_path)
    assert refused.value.failure.code == "data_layer.history_unavailable"
    assert silent.poll() == -9


@pytest.mark.proves("data_layer.a_class_width_is_named")
def test_an_unknown_class_width_is_refused_by_name_before_any_read():
    """A width other than recipe, method_version or method is refused by its code, naming the
    three."""
    with pytest.raises(DataError, match="recipe, method_version, method") as refused:
        reading.experience_class(None, trial="t1", width="family")
    assert refused.value.failure.code == "experience.class_width_unknown"


@pytest.mark.proves("data_layer.a_brief_budget_is_bounded")
@pytest.mark.parametrize("budget", [99, 32_001, 0, -1], ids=["under", "over", "zero", "negative"])
def test_a_brief_budget_out_of_range_is_refused_by_name_before_any_read(budget):
    """A budget outside 100 to 32,000 tokens is refused by its code, naming the range."""
    with pytest.raises(DataError, match="100 to 32000 tokens") as refused:
        reading.brief(None, goal="g1", budget=budget)
    assert refused.value.failure.code == "experience.brief_budget_invalid"


@pytest.mark.proves("data_layer.a_condition_digest_names_its_content")
@pytest.mark.parametrize(
    ("other", "version", "same"),
    [
        pytest.param({"market_vol_63d": 0.2}, 2, True, id="equal-values"),
        pytest.param({"market_vol_63d": 0.3}, 2, False, id="another-value"),
        pytest.param({"market_vol_63d": None}, 2, False, id="undefined"),
        pytest.param({"market_vol_63d": 0.2}, 1, False, id="another-version"),
    ],
)
def test_a_condition_digest_is_its_values_and_their_question(other, version, same):
    """A market condition's content digest binds its values and their metric's version, so equal
    values of one question share it and different ones do not."""
    first, _ = reading.condition_events("s1", "u1", 5, {"market_vol_63d": 0.2}, 1, 2)
    second, _ = reading.condition_events("s2", "u1", 5, other, 1, version)
    assert (first["content_digest"] == second["content_digest"]) is same


class _Answering:
    """A reader's process that answers each request with `answer`, as `serve` sends it."""

    def __init__(self, answer: object) -> None:
        self.stdin, self.stdout = io.BytesIO(), io.BytesIO()
        reading._send(self.stdout, answer)
        self.stdout.seek(0)


@pytest.mark.proves("data_layer.a_reads_answer_and_refusal_cross_the_reader")
@pytest.mark.parametrize(
    ("answer", "code"),
    [
        pytest.param((True, {"members": [], "search": {}}), None, id="an-answer-whole"),
        pytest.param(
            (False, ("experience.trial_unknown", "not held")),
            "experience.trial_unknown",
            id="a-refusal-by-its-code",
        ),
        pytest.param((False, "OSError: gone"), "data_layer.history_unavailable", id="a-fault"),
    ],
)
def test_a_reads_answer_or_refusal_reaches_the_host_as_the_read_gave_it(tmp_path, answer, code):
    """A read's answer reaches the Host as the read returned it, a mapping too; the read's own
    refusal by its code; any other failure as the history being unavailable."""
    with ThreadPoolExecutor(max_workers=1) as answers:
        if code is None:
            assert reading._ask(_Answering(answer), ("q", {}), answers, tmp_path) == answer[1]
            return
        with pytest.raises(DataError) as refused:
            reading._ask(_Answering(answer), ("q", {}), answers, tmp_path)
    assert refused.value.failure.code == code


@pytest.mark.proves("data_layer.an_agent_answer_is_screened_for_this_machines_paths")
@pytest.mark.parametrize(
    ("value", "named"),
    [
        pytest.param("{root}/machine/log.sqlite", True, id="forward-slashes"),
        pytest.param("{windows}\\extensions", True, id="backslashes"),
        pytest.param(["kept", {"cell": "{upper}/data"}], True, id="nested-upper-case"),
        pytest.param({"{root}": 1}, True, id="a-key"),
        pytest.param(["momentum", 1, None, "abc: def"], False, id="no-path"),
    ],
)
def test_an_agent_answer_is_screened_for_this_machines_paths(tmp_path, value, named):
    """requirement: a cell, key or nested value naming the data root in either separator or
    case is caught, and an answer naming no path of this machine is not."""
    forms = {
        "root": tmp_path.as_posix(),
        "windows": tmp_path.as_posix().replace("/", "\\"),
        "upper": tmp_path.as_posix().upper(),
    }

    def filled(item):
        if isinstance(item, str):
            return item.format(**forms)
        if isinstance(item, dict):
            return {filled(key): filled(cell) for key, cell in item.items()}
        return [filled(cell) for cell in item] if isinstance(item, list) else item

    assert sql_read._names_a_path(filled(value), sql_read._needles(tmp_path)) is named


@pytest.mark.proves("data_layer.a_day_is_forward_only_when_known_before_its_outcome")
@pytest.mark.parametrize(
    ("booked", "reviewed", "settled", "status"),
    [
        pytest.param(1, 2, True, {"status": "FORWARD"}, id="forward"),
        pytest.param(1, 2, False, {"status": "OUTCOME_NOT_YET_SETTLED"}, id="unsettled"),
        pytest.param(1, None, True, {"status": "NO_REVIEW"}, id="no-review"),
        pytest.param(
            10,
            11,
            True,
            {"status": "BACKFILLED", "reason": "BOOK_RECORDED_AFTER_ENTRY_OPEN"},
            id="booked-at-the-entry-open",
        ),
        pytest.param(
            None,
            2,
            True,
            {"status": "BACKFILLED", "reason": "BOOK_RECORDED_AFTER_ENTRY_OPEN"},
            id="booked-with-no-knowledge-time",
        ),
        pytest.param(
            1,
            20,
            True,
            {"status": "BACKFILLED", "reason": "REVIEW_RECORDED_AFTER_HOLDING_END_OPEN"},
            id="reviewed-at-the-holding-end",
        ),
    ],
)
def test_a_day_is_forward_only_when_its_book_and_review_came_before_its_outcome(
    booked, reviewed, settled, status
):
    """A day's book known before its entry opens and its review before its holding ends."""
    assert (
        reading.day_status(
            booked_us=booked,
            entry_open_us=10,
            reviewed_us=reviewed,
            holding_end_open_us=20,
            settled=settled,
        )
        == status
    )


START = date(2025, 1, 2)


def _run(sessions, net=0.001, status="FORWARD"):
    """`sessions` consecutive one-session days from START, 252 of them spanning a calendar year."""
    on = [START + timedelta(days=round(i * 365 / 252)) for i in range(sessions + 1)]
    return [
        {
            "status": status,
            "entry_session": on[i].isoformat(),
            "holding_end_session": on[i + 1].isoformat(),
            "net_returns": {"5": net, "10": net - 0.001},
        }
        for i in range(sessions)
    ]


def _at(day, *, status=None, net=None, entry=None):
    """A copy of `day` with another status, net return or entry session."""
    moved = dict(day) | ({"status": status} if status else {})
    if net is not None:
        moved["net_returns"] = {"5": net, "10": net - 0.001}
    return moved | ({"entry_session": entry} if entry else {})


@pytest.mark.proves("data_layer.forward_days_link_only_within_an_unbroken_run")
@pytest.mark.parametrize(
    ("days", "periods"),
    [
        pytest.param(
            [_at(d, net=n) for d, n in zip(_run(2), (0.01, 0.02), strict=True)],
            [(0, 2, 1.01 * 1.02 - 1, False)],
            id="two-consecutive-days-link",
        ),
        pytest.param(
            [_run(3)[0], _at(_run(3)[1], status="NO_REVIEW", net=0.5), _run(3)[2]],
            [(0, 1, 0.001, False), (2, 3, 0.001, False)],
            id="another-day-breaks-the-run",
        ),
        pytest.param(
            [_run(3)[0], _run(3)[2]],
            [(0, 1, 0.001, False), (2, 3, 0.001, False)],
            id="a-session-between-breaks-the-run",
        ),
        pytest.param(
            [_run(1)[0], _at(_run(1)[0], status="CORRECTION", net=0.5)],
            [(0, 1, 0.001, False)],
            id="a-correction-is-passed-over",
        ),
        pytest.param([_at(_run(1)[0], status="BACKFILLED")], [], id="no-forward-day"),
        pytest.param(
            _run(251), [(0, 251, 1.001**251 - 1, False)], id="251-sessions-short-of-a-year"
        ),
        pytest.param(_run(252), [(0, 252, 1.001**252 - 1, True)], id="252-sessions-a-year"),
    ],
)
def test_forward_days_link_only_within_an_unbroken_run_and_annualize_only_a_year(days, periods):
    """Forward days link per lane while each starts where the last ended, annualized from a year."""
    on = [START + timedelta(days=round(i * 365 / 252)) for i in range(253)]
    found = reading.forward_periods(days)
    assert [
        (p["start"], p["end"], p["net_return"]["5"], "annualized_net_return" in p) for p in found
    ] == [
        (on[a].isoformat(), on[b].isoformat(), pytest.approx(r), annualized)
        for a, b, r, annualized in periods
    ]
    if periods and periods[0][3]:
        assert found[0]["annualized_net_return"]["5"] == pytest.approx(1.001**252 - 1)


def _book(publication, session, published_us):
    return {
        "chain": "chain-1",
        "publication": publication,
        "proposal": "proposal-" + publication,
        "formation_session": session,
        "published_us": published_us,
        "entry_open_us": 1,
        "holding_end_open_us": 2,
    }


SEALED_BOOKS = [
    _book("d1", "2026-12-04", 10),
    _book("d2", "2026-12-07", 20),
    _book("d3", "2026-12-08", 30),
]
SEALED_OUTCOMES = {
    "proposal-d1": {
        "settled_us": 30,
        "entry_session": "2026-12-07",
        "holding_end_session": "2026-12-08",
        "gross_return": -0.005,
        "net_returns": {"5": -0.0057, "10": -0.0067},
    }
}
SEALED_REVIEWS = [
    {"publication": "d2", "review": "review-d2", "published_us": 25},
    {"publication": "d3", "review": "review-d3", "published_us": 35},
]
LOGGED_D2 = {
    "workspace": "w1",
    "records": [
        {
            "chain": "chain-1",
            "days": [
                {
                    "formation_session": "2026-12-07",
                    "publication": "d2",
                    "status": "OUTCOME_NOT_YET_SETTLED",
                }
            ],
        }
    ],
}

OTHER_CHAIN = {
    "workspace": "w1",
    "records": [{"chain": "chain-2", "days": [], "forward_periods": ["as the log linked them"]}],
}


@pytest.mark.proves("data_layer.a_day_published_before_the_record_reads_backfilled")
@pytest.mark.parametrize(
    ("logged", "cutoff", "days"),
    [
        pytest.param(
            {"workspace": "w1", "records": []},
            None,
            [
                ("d1", "BACKFILLED", None, ["NO_REVIEW"], -0.0057),
                ("d2", "BACKFILLED", "review-d2", ["OUTCOME_NOT_YET_SETTLED"], None),
                ("d3", "BACKFILLED", "review-d3", ["OUTCOME_NOT_YET_SETTLED"], None),
            ],
            id="three-days-before-the-record",
        ),
        pytest.param(
            LOGGED_D2,
            None,
            [
                ("d1", "BACKFILLED", None, ["NO_REVIEW"], -0.0057),
                ("d2", "OUTCOME_NOT_YET_SETTLED", None, None, None),
                ("d3", "BACKFILLED", "review-d3", ["OUTCOME_NOT_YET_SETTLED"], None),
            ],
            id="a-day-the-log-holds-stays-its-own",
        ),
        pytest.param(
            OTHER_CHAIN,
            None,
            [
                ("d1", "BACKFILLED", None, ["NO_REVIEW"], -0.0057),
                ("d2", "BACKFILLED", "review-d2", ["OUTCOME_NOT_YET_SETTLED"], None),
                ("d3", "BACKFILLED", "review-d3", ["OUTCOME_NOT_YET_SETTLED"], None),
            ],
            id="a-chain-no-sealed-day-joins-keeps-its-periods",
        ),
        pytest.param(
            {"workspace": "w1", "records": []},
            29,
            [
                ("d1", "BACKFILLED", None, ["NO_REVIEW", "OUTCOME_NOT_YET_SETTLED"], None),
                ("d2", "BACKFILLED", "review-d2", ["OUTCOME_NOT_YET_SETTLED"], None),
            ],
            id="as-published-by-the-cut",
        ),
    ],
)
def test_a_day_published_before_the_record_reads_backfilled_with_each_gap_named(
    logged, cutoff, days
):
    """Each sealed day the log lacks reads backfilled, with its review and outcome or its gaps."""
    read = reading.with_sealed_days(
        logged, SEALED_BOOKS, SEALED_OUTCOMES, SEALED_REVIEWS, cutoff_us=cutoff
    )
    (record,) = [r for r in read["records"] if r["chain"] == "chain-1"]
    assert [r for r in read["records"] if r["chain"] != "chain-1"] == [
        r for r in logged["records"] if r["chain"] != "chain-1"
    ]
    assert [
        (
            d["publication"],
            d["status"],
            d.get("review"),
            d.get("gaps"),
            d.get("net_returns", {}).get("5"),
        )
        for d in record["days"]
    ] == days
    assert all(
        d.get("reason") == reading.PUBLISHED_BEFORE_THE_RECORD
        for d in record["days"]
        if d["status"] == "BACKFILLED"
    )
    assert record["forward_periods"] == []
