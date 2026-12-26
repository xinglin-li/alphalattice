"""One campaign's budget across the processes that spend it, offline: the
ledger the official transport reserves against before every request and
settles after it, resumed by a later process with only what remains,
refusing before another admitted request could exceed it, and refusing a
record it cannot trust. Backed by `httpx.MockTransport` -- no network.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from alphalattice.capabilities.domain_contracts.environment import OFFLINE_SWITCH
from alphalattice.control.workspace_runtime.network_access import set_network_access
from alphalattice.evidence.alternative_evidence.sources import campaign
from alphalattice.evidence.alternative_evidence.sources.admission import (
    SEC_USER_AGENT_VARIABLE,
    admit_official_source,
    campaign_ledger_path,
)
from alphalattice.evidence.alternative_evidence.sources.campaign import (
    SecCampaignDeclaration,
    SecCampaignLedger,
)
from alphalattice.evidence.alternative_evidence.sources.sec_edgar import (
    HttpxSecOfficialTransport,
    SecEdgarSource,
)
from alphalattice.kernel.config import Change, override
from tests.alternative_evidence_desk.sec_fixture_transport import fixture_sec_read

USER_AGENT = "AlphaLattice QA qa@example.com"
ARCHIVE = f"https://www.sec.gov/Archives/edgar/data/320193/{'0' * 18}"
INVENTORY = "https://data.sec.gov/submissions/CIK0000320193.json"
DECLARATION = SecCampaignDeclaration(
    campaign_id="qa-campaign",
    maximum_total_attempts=4,
    maximum_total_response_bytes=1_500,
    maximum_body_resources=2,
    maximum_document_bytes=600,
)

MANY_LINES = SecCampaignDeclaration(
    campaign_id="qa-campaign",
    maximum_total_attempts=40,
    maximum_total_response_bytes=40_000,
    maximum_body_resources=20,
    maximum_document_bytes=1_000,
)


class _Chunks(httpx.SyncByteStream):
    """A body the client yields in the chunks given, with no declared length."""

    def __init__(self, chunks: tuple[bytes, ...]) -> None:
        self._chunks = chunks

    def __iter__(self) -> Iterator[bytes]:
        yield from self._chunks


def _serve(served: list[str], *, size: int = 500) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        served.append(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(200, headers={"content-type": "text/html"}, content=b"x" * size)

    return httpx.MockTransport(handler)


@contextmanager
def _transport(ledger: SecCampaignLedger, served: list[str]) -> Iterator[HttpxSecOfficialTransport]:
    """Exercise the campaign through its in-memory HTTP transport."""
    with (
        override(Change("test-sec-mock-transport", {OFFLINE_SWITCH: "0"})),
        HttpxSecOfficialTransport(
            user_agent=USER_AGENT,
            maximum_attempts=1,
            transport=_serve(served),
            monotonic=lambda: 0.0,
            sleeper=lambda _seconds: None,
            ledger=ledger,
        ) as transport,
    ):
        yield transport


def _lines(path: Path) -> list[dict[str, object]]:
    return [json.loads(text) for text in path.read_text(encoding="utf-8").split("\n") if text]


def test_a_resumed_campaign_spends_only_its_remainder_and_refuses_before_exceeding_it(
    tmp_path: Path,
) -> None:
    """A resumed campaign spends only its remainder and refuses before exceeding it."""
    path = tmp_path / "qa-campaign.jsonl"
    served: list[str] = []

    first = SecCampaignLedger.open(path, declaration=DECLARATION)
    assert first.resumed is False and first.summary()["bytes_remaining"] == 1_500
    with _transport(first, served) as transport:
        response = transport.get(f"{ARCHIVE}/a.htm", maximum_bytes=600)
        assert len(response.content) == 500
        assert transport.attempts_remaining == 3 and transport.response_bytes_remaining == 1_000
    lines = _lines(path)
    assert [line["kind"] for line in lines] == ["ADMISSION", "RESERVE", "SETTLE"]
    assert lines[1]["reserved_bytes"] == 600 and lines[1]["resource"] == "body"
    assert lines[2]["actual_bytes"] == 500 and lines[2]["outcome"] == "complete"

    # Another process: the same declaration resumes the campaign with what
    # remains, not a fresh full budget.
    second = SecCampaignLedger.open(path, declaration=DECLARATION)
    assert second.resumed is True
    assert second.attempts_consumed == 1 and second.bytes_consumed == 500
    assert second.remaining_attempts == 3 and second.remaining_bytes == 1_000
    assert second.body_resources == frozenset({f"{ARCHIVE}/a.htm"})
    with _transport(second, served) as transport:
        transport.get(f"{ARCHIVE}/b.htm", maximum_bytes=600)
        assert transport.response_bytes_remaining == 500 and transport.attempts_remaining == 2
        # 500 remain and the next request may read 600: refused before it
        # is made, and never retried.
        with pytest.raises(ValueError, match="sec_campaign_byte_budget_exhausted"):
            transport.get(f"{ARCHIVE}/c.htm", maximum_bytes=600)
        assert transport.budget_refusals == {"attempts": 0, "bytes": 1}
        assert transport.retry_count == 0
        # A request whose cap fits the remainder is still admitted.
        transport.get(INVENTORY, maximum_bytes=500)
        assert transport.response_bytes_remaining == 0
    assert served == ["a.htm", "b.htm", "CIK0000320193.json"], "the refusal never hit the wire"
    third = SecCampaignLedger.open(path, declaration=DECLARATION)
    assert third.summary() == {
        "campaign_id": "qa-campaign",
        "resumed": True,
        "attempts_consumed": 3,
        "attempts_remaining": 1,
        "bytes_consumed": 1_500,
        "bytes_remaining": 0,
        "unsettled_reservations": 0,
        "overrun_bytes": 0,
        "body_resources": 2,
        "body_resources_remaining": 0,
        "lines": 7,
    }
    with (
        _transport(third, served) as transport,
        pytest.raises(ValueError, match="sec_campaign_byte_budget_exhausted"),
    ):
        transport.get(INVENTORY, maximum_bytes=1)
    assert len(served) == 3

    # A later release's document cap is no total: the campaign goes on with what it left.
    wider = replace(DECLARATION, maximum_document_bytes=1_200)
    with SecCampaignLedger.open(path, declaration=wider) as resumed:
        assert resumed.summary()["bytes_remaining"] == 0

    # The same id with other totals is another campaign, not a widening.
    with pytest.raises(ValueError, match="sec_campaign_declaration_mismatch"):
        SecCampaignLedger.open(
            path,
            declaration=SecCampaignDeclaration(
                campaign_id="qa-campaign",
                maximum_total_attempts=4,
                maximum_total_response_bytes=2_000,
                maximum_body_resources=2,
                maximum_document_bytes=600,
            ),
        )


def test_an_unsettled_reservation_counts_at_its_cap_and_a_partial_transfer_at_what_was_read(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unsettled reservation counts at its cap and a partial transfer at what was read."""
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "0")

    path = tmp_path / "qa-campaign.jsonl"
    ledger = SecCampaignLedger.open(path, declaration=DECLARATION)
    sequence = ledger.reserve(url=f"{ARCHIVE}/a.htm", resource="body", maximum_bytes=600)
    assert sequence == 1 and ledger.bytes_consumed == 600 and ledger.unsettled == 1
    ledger.close()  # the process died mid-transfer: its ownership went with it

    resumed = SecCampaignLedger.open(path, declaration=DECLARATION)
    assert resumed.unsettled == 1 and resumed.bytes_consumed == 600
    assert resumed.remaining_bytes == 900 and resumed.remaining_attempts == 3
    assert resumed.body_resources == frozenset({f"{ARCHIVE}/a.htm"})
    with pytest.raises(ValueError, match="sec_campaign_settlement_unknown"):
        resumed.settle(7, actual_bytes=0, outcome="failed")

    # A body served in 250-byte chunks with no declared length under a
    # 600-byte cap: read 250, 500, 750 -- refused at the chunk that crossed
    # the cap, with all 750 bytes counted.
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, headers={"content-type": "text/html"}, stream=_Chunks((b"y" * 250,) * 4)
        )

    transport = HttpxSecOfficialTransport(
        user_agent=USER_AGENT,
        maximum_attempts=1,
        transport=httpx.MockTransport(handler),
        monotonic=lambda: 0.0,
        sleeper=lambda _seconds: None,
        ledger=resumed,
    )
    with transport:
        with pytest.raises(ValueError, match="sec_response_too_large:750"):
            transport.get(f"{ARCHIVE}/b.htm", maximum_bytes=600)
        assert transport.response_bytes == 750
    lines = _lines(path)
    assert lines[-2]["kind"] == "RESERVE" and lines[-2]["reserved_bytes"] == 600
    settlement = lines[-1]
    assert settlement["kind"] == "SETTLE" and settlement["sequence"] == 2
    assert settlement["actual_bytes"] == 750 and settlement["outcome"] == "failed"
    assert resumed.bytes_consumed == 600 + 750 and resumed.remaining_bytes == 150
    assert resumed.summary()["overrun_bytes"] == 0

    # The remainder no longer covers a body's cap: the next body request is
    # refused before it is made, and the counters say what was consumed.
    with (
        _transport(resumed, []) as transport,
        pytest.raises(ValueError, match="sec_campaign_byte_budget_exhausted"),
    ):
        transport.get(f"{ARCHIVE}/c.htm", maximum_bytes=600)
    assert resumed.attempts_consumed == 2 and resumed.unsettled == 1


def test_a_ledger_that_was_edited_or_cut_short_is_refused_by_name(tmp_path: Path) -> None:
    """A ledger that was edited or cut short is refused by name."""

    path = tmp_path / "qa-campaign.jsonl"
    head = tmp_path / "qa-campaign.jsonl.head"
    served: list[str] = []
    ledger = SecCampaignLedger.open(path, declaration=DECLARATION)
    with _transport(ledger, served) as transport:
        transport.get(f"{ARCHIVE}/a.htm", maximum_bytes=600)
        transport.get(f"{ARCHIVE}/b.htm", maximum_bytes=600)
    original = path.read_bytes()
    lines = original.split(b"\n")
    assert len(lines) == 6 and lines[-1] == b""

    # An edited settlement: the chain no longer holds.
    edited = original.replace(b'"actual_bytes":500', b'"actual_bytes":5', 1)
    assert edited != original
    path.write_bytes(edited)
    with pytest.raises(ValueError, match="sec_campaign_ledger_invalid"):
        SecCampaignLedger.open(path, declaration=DECLARATION)

    # Cut short by a reservation and its settlement: the head says more.
    path.write_bytes(b"\n".join(lines[:3]) + b"\n")
    with pytest.raises(ValueError, match="sec_campaign_ledger_invalid"):
        SecCampaignLedger.open(path, declaration=DECLARATION)

    # One line ahead of its head -- appended, then the process died before
    # the head moved: accepted, and the head repaired.
    path.write_bytes(original)
    head.write_text(json.loads(lines[3])["line_hash"], encoding="utf-8")
    with SecCampaignLedger.open(path, declaration=DECLARATION) as repaired:
        assert repaired.bytes_consumed == 1_000
    assert head.read_text(encoding="utf-8") == json.loads(lines[4])["line_hash"]

    # A head from another record, or none for a ledger past its first line.
    head.write_text("0" * 64, encoding="utf-8")
    with pytest.raises(ValueError, match="sec_campaign_ledger_invalid"):
        SecCampaignLedger.open(path, declaration=DECLARATION)
    head.unlink()
    with pytest.raises(ValueError, match="sec_campaign_ledger_invalid"):
        SecCampaignLedger.open(path, declaration=DECLARATION)


def test_the_source_and_transport_take_the_campaign_bounds_from_its_ledger(
    tmp_path: Path,
) -> None:
    """requirement (Phase A4): the bodies already attempted and every bound
    are the ledger's; an argument that restates a bound must agree, and a
    metadata request is not a body resource."""

    path = tmp_path / "qa-campaign.jsonl"
    served: list[str] = []
    ledger = SecCampaignLedger.open(path, declaration=DECLARATION)
    with _transport(ledger, served) as transport:
        transport.get(INVENTORY, maximum_bytes=600)
        transport.get(f"{ARCHIVE}/a.htm", maximum_bytes=600)
    assert ledger.body_resources == frozenset({f"{ARCHIVE}/a.htm"})

    resumed = SecCampaignLedger.open(path, declaration=DECLARATION)
    with _transport(resumed, served) as transport:
        source = SecEdgarSource(transport, read_observations=fixture_sec_read, ledger=resumed)
        assert source.body_resources == {f"{ARCHIVE}/a.htm"}
        assert transport.attempts_remaining == 2 and transport.response_bytes_remaining == 500
        with pytest.raises(ValueError, match="sec_campaign_declaration_mismatch"):
            SecEdgarSource(
                transport,
                read_observations=fixture_sec_read,
                maximum_body_resources=3,
                ledger=resumed,
            )
        with pytest.raises(ValueError, match="sec_campaign_declaration_mismatch"):
            HttpxSecOfficialTransport(
                user_agent=USER_AGENT, maximum_total_attempts=9, ledger=resumed
            ).close()


def test_the_admission_opens_a_named_campaign_once_and_resumes_it_with_its_remainder(
    tmp_path: Path,
) -> None:
    """The admission opens a named campaign once and resumes it with its remainder."""

    workspace = tmp_path / "workspace"
    environment = {SEC_USER_AGENT_VARIABLE: USER_AGENT}
    bounds = {
        "maximum_document_bytes": 6_000,
        "maximum_total_attempts": 4,
        "maximum_total_response_bytes": 15_000,
        "maximum_body_resources": 2,
    }
    with pytest.raises(ValueError, match="campaign_declaration_incomplete"):
        admit_official_source(
            network_consent=True,
            environment=environment,
            campaign_id="qa",
            workspace_root=workspace,
            now=datetime.now(UTC),
        )
    with pytest.raises(ValueError, match="campaign_declaration_incomplete"):
        admit_official_source(
            network_consent=True, environment=environment, campaign_id="qa", **bounds
        )

    # The network is the workspace's, as a person sets it in Settings; an incomplete
    # declaration is refused above before any network is asked for.
    set_network_access(workspace, enabled=True, now=datetime.now(UTC))
    first = admit_official_source(
        network_consent=True,
        environment=environment,
        campaign_id="qa",
        workspace_root=workspace,
        **bounds,
        now=datetime.now(UTC),
    )
    assert first.source is not None
    first.source.close()
    assert first.transport_origin == "OFFICIAL_HTTP" and first.campaign is not None
    assert first.campaign["resumed"] is False and first.campaign["bytes_remaining"] == 15_000
    ledger_path = campaign_ledger_path(workspace, "qa")
    assert ledger_path.is_file()
    assert ledger_path.parent == workspace / "runtime/artifacts/alternative-evidence/sec-campaigns"

    # Spent by one process, resumed by the next with what remains.
    ledger = SecCampaignLedger.open(
        ledger_path,
        declaration=SecCampaignDeclaration(
            campaign_id="qa",
            maximum_total_attempts=4,
            maximum_total_response_bytes=15_000,
            maximum_body_resources=2,
            maximum_document_bytes=6_000,
        ),
    )
    ledger.reserve(url=f"{ARCHIVE}/a.htm", resource="body", maximum_bytes=6_000)
    ledger.close()
    second = admit_official_source(
        network_consent=True,
        environment=environment,
        campaign_id="qa",
        workspace_root=workspace,
        **bounds,
        now=datetime.now(UTC),
    )
    assert second.source is not None
    second.source.close()
    assert second.campaign is not None and second.campaign["resumed"] is True
    assert (
        second.campaign["bytes_remaining"] == 9_000
        and second.campaign["unsettled_reservations"] == 1
    )
    assert second.source.body_resources == {f"{ARCHIVE}/a.htm"}

    with pytest.raises(ValueError, match="sec_campaign_declaration_mismatch"):
        admit_official_source(
            network_consent=True,
            environment=environment,
            campaign_id="qa",
            workspace_root=workspace,
            **{**bounds, "maximum_total_attempts": 5},
            now=datetime.now(UTC),
        )
    injected = HttpxSecOfficialTransport(user_agent=USER_AGENT)
    try:
        with pytest.raises(ValueError, match="campaign_requires_official_transport"):
            admit_official_source(
                network_consent=True,
                transport=injected,
                read_observations=fixture_sec_read,
                campaign_id="qa",
                workspace_root=workspace,
                **bounds,
            )
    finally:
        injected.close()
    denied = admit_official_source(
        network_consent=True,
        environment={OFFLINE_SWITCH: "1"},
        campaign_id="qa-denied",
        workspace_root=workspace,
        **bounds,
        now=datetime.now(UTC),
    )
    assert denied.transport_origin == "DENIED" and denied.campaign is None
    assert not campaign_ledger_path(workspace, "qa-denied").exists()


@pytest.mark.proves("alternative_evidence.a_campaign_ledger_has_one_writer_at_a_time")
def test_one_ledger_has_one_owner_and_a_stale_holder_cannot_append(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One ledger has one owner across processes, threads, teardown and acquisitions."""

    path = tmp_path / "qa-campaign.jsonl"
    served: list[str] = []
    first = SecCampaignLedger.open(path, declaration=DECLARATION)
    try:
        assert first.held
        with pytest.raises(ValueError, match="sec_campaign_ledger_held"):
            SecCampaignLedger.open(path, declaration=DECLARATION)
        with _transport(first, served) as transport:
            transport.get(f"{ARCHIVE}/a.htm", maximum_bytes=600)
            transport.get(f"{ARCHIVE}/b.htm", maximum_bytes=600)
            assert transport.response_bytes_remaining == 500
            # Still one owner while the client that spends it is open.
            with pytest.raises(ValueError, match="sec_campaign_ledger_held"):
                SecCampaignLedger.open(path, declaration=DECLARATION)
    finally:
        first.close()
    assert not first.held
    with pytest.raises(ValueError, match="sec_campaign_ledger_closed"):
        first.reserve(url=f"{ARCHIVE}/c.htm", resource="body", maximum_bytes=600)
    second = SecCampaignLedger.open(path, declaration=DECLARATION)
    try:
        assert second.resumed and second.remaining_bytes == 500 and second.remaining_attempts == 2
        # A writer that got past the lock appended a line: this holder's view
        # is stale, and its next append is refused, not written on top.
        foreign = second._lines[-1]
        with path.open("ab") as handle:
            handle.write(
                (
                    json.dumps(
                        {**foreign, "sequence": 9, "previous": foreign["line_hash"]},
                        sort_keys=True,
                        separators=(",", ":"),
                    )
                    + "\n"
                ).encode("utf-8")
            )
        with pytest.raises(ValueError, match="sec_campaign_ledger_stale"):
            second.reserve(url=f"{ARCHIVE}/c.htm", resource="body", maximum_bytes=100)
        assert second.remaining_bytes == 500, "nothing was reserved on a stale view"
    finally:
        second.close()

    # Two writers in one process: one turn, so the second appends on the first's line.
    path = tmp_path / "writers.jsonl"
    meet = threading.Barrier(2)
    hashed = campaign.sec_campaign_line_hash
    waited: set[str] = set()

    def line_hash(previous: str, content: dict[str, object]) -> str:
        # Each writer's first line waits for the other with its previous in hand: without one
        # turn both then write on the same tail; with it the barrier times out alone.
        name = threading.current_thread().name
        if name.startswith("writer") and name not in waited:
            waited.add(name)
            with contextlib.suppress(threading.BrokenBarrierError):
                meet.wait(timeout=0.3)
        return hashed(previous, content)

    monkeypatch.setattr(campaign, "sec_campaign_line_hash", line_hash)
    ledger = SecCampaignLedger.open(path, declaration=MANY_LINES)
    failures: list[BaseException] = []

    def spend() -> None:
        try:
            for _ in range(3):
                sequence = ledger.reserve(
                    url=f"{ARCHIVE}/a.htm", resource="metadata", maximum_bytes=100
                )
                ledger.settle(sequence, actual_bytes=10, outcome="complete")
        except BaseException as error:  # the test reads it below
            failures.append(error)

    writers = [threading.Thread(target=spend, name=f"writer-{n}") for n in (1, 2)]
    for writer in writers:
        writer.start()
    for writer in writers:
        writer.join()
    ledger.close()
    reopened = SecCampaignLedger.open(path, declaration=MANY_LINES)  # verifies the chain whole
    reopened.close()
    assert failures == []
    reserves = [line["sequence"] for line in _lines(path) if line["kind"] == "RESERVE"]
    assert reserves == list(range(1, 7))
    assert reopened.attempts_consumed == 6 and reopened.unsettled == 0

    # A source torn down while an acquisition spends waits for its turn: the OS lock and the
    # holder's transport stay owned until the turn ends, so no second holder opens mid-append.
    holder = SecCampaignLedger.open(path, declaration=MANY_LINES)
    released = threading.Event()
    teardown = threading.Thread(
        target=lambda: (holder.released_after(lambda: None), released.set())
    )
    with holder.holding():
        sequence = holder.reserve(url=f"{ARCHIVE}/a.htm", resource="metadata", maximum_bytes=100)
        teardown.start()
        assert not released.wait(timeout=0.3)
        with pytest.raises(ValueError, match="sec_campaign_ledger_held"):
            SecCampaignLedger.open(path, declaration=MANY_LINES)
        holder.settle(sequence, actual_bytes=10, outcome="complete")
    teardown.join()
    assert released.is_set() and not holder.held
    SecCampaignLedger.open(path, declaration=MANY_LINES).close()  # the next holder, chain whole

    # Two acquisitions through one admitted source take turns; the waiter reuses the bodies.
    from types import SimpleNamespace

    from alphalattice.evidence.alternative_evidence.runtime.task_adapter import in_campaign_turn
    from tests.alternative_evidence_desk.incremental_acquisition_support import (
        _acquire,
        _request,
    )
    from tests.alternative_evidence_desk.incremental_acquisition_support import (
        _transport as _scenario,
    )
    from tests.alternative_evidence_desk.planted_corpus import _runtime
    from tests.alternative_evidence_desk.sec_scenario_transport import NOW

    scenario = _scenario(msft=True)
    spent = SecCampaignDeclaration(
        campaign_id="qa-campaign",
        maximum_total_attempts=100,
        maximum_total_response_bytes=1_000_000_000,
        maximum_body_resources=50,
        maximum_document_bytes=10_000_000,
    )

    def serve(request: httpx.Request) -> httpx.Response:
        answer = scenario.get(str(request.url), maximum_bytes=spent.maximum_document_bytes)
        headers = {"content-type": answer.content_type}
        return httpx.Response(answer.status_code, headers=headers, content=answer.content)

    path = tmp_path / "acquisitions.jsonl"
    ledger = SecCampaignLedger.open(path, declaration=spent)
    runtime = _runtime(tmp_path / "evidence")
    adapter = SimpleNamespace(resources=SimpleNamespace(campaign=ledger))  # as the Task's
    start, snapshots, failures = threading.Barrier(2), [], []
    try:
        with (
            override(Change("test-sec-mock-transport", {OFFLINE_SWITCH: "0"})),
            HttpxSecOfficialTransport(
                user_agent=USER_AGENT,
                maximum_attempts=1,
                transport=httpx.MockTransport(serve),
                monotonic=lambda: 0.0,
                sleeper=lambda _seconds: None,
                ledger=ledger,
            ) as transport,
        ):

            @in_campaign_turn
            def acquire(_adapter: object, request: object) -> object:
                return _acquire(runtime, transport, request)

            def run(request: object) -> None:
                start.wait(timeout=5)
                try:
                    snapshots.append(acquire(adapter, request)[1])
                except BaseException as error:  # the test reads it below
                    failures.append(error)

            requests = (_request(("AAPL",)), _request(("AAPL", "MSFT"), as_of=NOW))
            threads = [  # each in this context, which holds the offline override
                threading.Thread(target=contextvars.copy_context().run, args=(run, value))
                for value in requests
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
    finally:
        runtime.close()
        ledger.close()
    reopened = SecCampaignLedger.open(path, declaration=spent)  # verifies the chain whole
    reopened.close()
    assert failures == []
    assert [value.status.value for value in snapshots] == ["COMPLETE", "COMPLETE"]
    bodies = [line["url"] for line in _lines(path) if line.get("resource") == "body"]
    assert len(bodies) == len(set(bodies)) == 5  # the waiter read the settled bodies, not again


def test_a_campaign_id_is_one_safe_path_component_or_nothing_is_created(
    tmp_path: Path,
) -> None:
    """A campaign identifier is one safe path component or nothing is created."""

    workspace = tmp_path / "workspace"
    for bad in (
        "..\\evil",
        "C:evil",
        "/tmp/evil",
        "\\\\server\\share",
        "..",
        ".",
        ".hidden",
        "a/b",
        "a b",
        "",
        "x" * 121,
    ):
        with pytest.raises(ValueError, match="sec_campaign_id_invalid"):
            SecCampaignDeclaration(
                campaign_id=bad,
                maximum_total_attempts=4,
                maximum_total_response_bytes=1_500,
                maximum_body_resources=2,
                maximum_document_bytes=600,
            )
        with pytest.raises(ValueError, match="campaign_path_invalid"):
            campaign_ledger_path(workspace, bad)
        with pytest.raises(ValueError, match=r"campaign_path_invalid|sec_campaign_id_invalid"):
            admit_official_source(
                network_consent=True,
                environment={SEC_USER_AGENT_VARIABLE: USER_AGENT},
                campaign_id=bad,
                workspace_root=workspace,
                maximum_document_bytes=6_000,
                maximum_total_attempts=4,
                maximum_total_response_bytes=15_000,
                maximum_body_resources=2,
                now=datetime.now(UTC),
            )
    assert not workspace.exists(), "a refused id created nothing"

    ordinary = "qa-2026.09_19"
    path = campaign_ledger_path(workspace, ordinary)
    campaigns = (
        workspace.resolve() / "runtime" / "artifacts" / "alternative-evidence" / "sec-campaigns"
    )
    assert path == campaigns / f"{ordinary}.jsonl"
    declaration = SecCampaignDeclaration(
        campaign_id=ordinary,
        maximum_total_attempts=4,
        maximum_total_response_bytes=1_500,
        maximum_body_resources=2,
        maximum_document_bytes=600,
    )
    with SecCampaignLedger.open(path, declaration=declaration) as ledger:
        ledger.reserve(url=f"{ARCHIVE}/a.htm", resource="body", maximum_bytes=600)
    with SecCampaignLedger.open(path, declaration=declaration) as reopened:
        assert reopened.resumed and reopened.bytes_consumed == 600
