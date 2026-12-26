"""A page opens a day from its published files: an altered one refuses, and no stage is proved."""

import json
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from urllib.parse import urlencode
from uuid import UUID

import pytest

from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo
from alphalattice.control.product_host.composition import committee, evidence_review_application
from alphalattice.control.product_host.composition.evidence_review_delivery import (
    EvidenceReviewDelivery,
)
from alphalattice.control.product_host.composition.workbench_review import read_workbench_review
from alphalattice.control.workspace_runtime.verified_readbacks import VerifiedReadbacks
from alphalattice.evidence.alternative_evidence.publication.contracts import (
    AlternativeEvidenceAnalysisPublication,
)
from alphalattice.evidence.alternative_evidence.runtime.coverage import coverage_units
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
    PortfolioResearchRequestDocument,
)
from alphalattice.investment.portfolio_strategy_lab.policies.installed_strategies import (
    REBOUND_RETURN_BOOK_RECIPE,
)
from alphalattice.kernel.identity import blake3_filename
from alphalattice.oversight.chief_risk_officer.decision import book_evidence
from alphalattice.oversight.chief_risk_officer.decision.book_evidence import BookSelector
from tests._support.altered_files import altered
from tests.alternative_evidence_desk.planted_corpus import _NOW, review_store
from tests.integration.portfolio_strategy_lab.test_updated_recommendation_review import (
    numerical_of,
    ready_for_review,
    seed_update,
    update_host,
)

TEST_SOURCE = "src/alphalattice/control/product_host/composition/published_day.py"


@contextmanager
def _one_day(tmp_path_factory):
    """A live Host holding one day: its update, its evidence and its published review."""
    numerical = numerical_of(REBOUND_RETURN_BOOK_RECIPE)
    with (
        review_store(tmp_path_factory.mktemp("review-store")),
        update_host(tmp_path_factory.mktemp("day"), numerical) as c,
    ):
        ready_for_review(c)
        c.service.post("/api/cro-review", c.selector)
        c.service.drain()
        c.review = c.service.get(f"/api/evidence-cro?{urlencode(c.selector)}")[
            "review_publication_hash"
        ]
        c.operations = c.service.session.operations
        c.task, c.name = UUID(c.selector["update_task_id"]), c.value.review_name
        yield c


@pytest.fixture(scope="module")
def day(tmp_path_factory):
    """The day the cases share. None adds to it, so they pass in any order."""
    with _one_day(tmp_path_factory) as c:
        yield c


@pytest.fixture
def own_day(tmp_path_factory):
    """A day of a case's own, which it may add to: a later day, or an open committee."""
    with _one_day(tmp_path_factory) as c:
        yield c


def _unopened(c):
    """The Host's operations as a Host that has opened no day yet holds them."""
    c.operations.todays, c.operations.readbacks = BoundedMemo(), VerifiedReadbacks()
    return c.operations


def _home(c):
    """Home as a person reaches it: the latest day, chosen from what History lists."""
    return _unopened(c).today(None, "en")


def _review_pages(c):
    """The review pages with no review named: the latest day's, chosen in the same way."""
    return read_workbench_review(_unopened(c), {})


@contextmanager
def _reworded(path, words):
    """`path` with one letter of the text it quotes changed, and nothing else."""
    original, said = path.read_bytes(), json.dumps(words)[1:-1].encode()
    assert said in original
    path.write_bytes(original.replace(said, bytes([said[0] ^ 1]) + said[1:]))
    try:
        yield
    finally:
        path.write_bytes(original)


def _file(c, kind):
    """One file of the day, by what it is: those it was published as, and one of a stage's."""
    evidence = c.service.review.artifacts
    view = c.service.review.review_publications.read(c.review)
    said, name = view.publication, view.dossier.evidence_publication_hashes[0]
    analysis = evidence.load("analysis-publications", name, AlternativeEvidenceAnalysisPublication)
    updates = c.operations.updates.store.content
    store, category, digest = {
        "update": (updates, "decision-updates", c.value.content_hash),
        "checkpoint": (updates, "decision-checkpoints", c.value.checkpoint_hash),
        "review": (evidence, "cro-review-publications", c.review),
        "dossier": (evidence, "cro-review-dossiers", said.dossier_hash),
        "verdict": (evidence, "cro-review-receipts", said.decision_receipt_hash),
        "recommendation": (evidence, "cro-review-recommendations", said.recommendation_hash),
        "analysis": (evidence, "analysis-publications", name),
        "filings": (evidence, "snapshots", analysis.source_snapshot_hash),
        "documents": (evidence, "document-sets", analysis.document_set_hash),
        "passages": (evidence, "cro-packages", analysis.cro_package_hash),
        "reading": (evidence, "retrieval-access-receipts", analysis.access_receipt_hash),
        "answer": (evidence, "analyst-brief-receipts", analysis.analyst_brief_receipt_hash),
        "issuers": (evidence, "registries", analysis.registry_hash),
    }[kind]
    return store.root / category / f"{blake3_filename(digest)}.json"


@pytest.mark.proves("product_host.a_page_opens_a_day_from_its_published_files")
@pytest.mark.parametrize(
    ("kind", "pages"),
    [
        *((kind, (_home, _review_pages)) for kind in ("update", "checkpoint", "review", "dossier")),
        *((kind, (_home, _review_pages)) for kind in ("verdict", "recommendation", "analysis")),
        *((kind, (_home, _review_pages)) for kind in ("filings", "documents", "passages")),
        *((kind, (_home,)) for kind in ("reading", "answer")),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_an_altered_published_file_refuses_on_the_page(day, kind, pages):
    with altered(_file(day, kind)):
        for page in pages:
            with pytest.raises(ValueError, match=r"tampered|identity"):
                page(day)


@pytest.mark.proves("product_host.a_page_opens_a_day_from_its_published_files")
def test_a_stages_altered_file_refuses_where_the_day_is_proved_and_not_on_a_page(day):
    """The page shows the day it was published as; what proves the day next refuses it, so the
    page's opening left no proof behind."""
    shown = _home(day), _review_pages(day)
    export = {**day.selector, "review_publication_hash": day.review}
    with altered(_file(day, "issuers")):
        assert (_home(day), _review_pages(day)) == shown
        status, refused = day.service.request(f"/api/evidence-cro/export?{urlencode(export)}")
        assert status == 400, refused
    observed = day.operations.updates.store.root / "decision-observation-parts"
    with altered(min(observed.glob("*.json"))):
        assert (_home(day), _review_pages(day)) == shown
        with pytest.raises(ValueError, match="tampered"):
            day.operations._read_review_update(day.task, day.name)
        _status, refused = day.service.request(f"/api/portfolio-update?task_id={day.task}")
        assert refused["failure_code"] == "content_store.artifact_tampered", refused


@pytest.mark.proves("product_host.a_page_opens_a_day_from_its_published_files")
def test_a_days_report_proves_its_review_whole(day):
    """A report names no day a page opened: it proves the review's every stage as it is made, so a
    stage's altered file that no page reads refuses it."""
    asked = PortfolioResearchOperationRequest(
        operation="EXPERIMENT_DELIVERY_EXPORT",
        **{**day.selector, "update_task_id": day.task},
        review_publication_hash=day.review,
    )
    with altered(_file(day, "issuers")), pytest.raises(ValueError, match="identity_invalid"):
        _unopened(day)._delivery_export(asked, "HUMAN")
    evidence = _unopened(day)._delivery_export(asked, "HUMAN")["sections"]["evidence_cro"]
    assert evidence["status"] == "PRESENT"
    export = urlencode({**day.selector, "review_publication_hash": day.review})
    proved = day.service.get(f"/api/evidence-cro/export?{export}")
    assert evidence["value"]["review"] == proved["review"]


@pytest.mark.proves("product_host.a_page_opens_a_day_from_its_published_files")
def test_the_next_page_of_an_open_day_checks_its_files_again(day):
    """A file altered after Home opened the day refuses on the review pages: no page answers with
    what another one read. So does a filing's quoted text, changed by one letter."""
    assert _home(day)["selector"]["update_task_id"] == str(day.task)
    with altered(_file(day, "checkpoint")), pytest.raises(ValueError, match="tampered"):
        read_workbench_review(day.operations, {})
    package = _file(day, "passages")
    quoted = json.loads(package.read_bytes())["verified_spans"][0]["excerpt"]
    assert quoted.split("\n")[0] in json.dumps(_review_pages(day), ensure_ascii=False)
    with _reworded(package, quoted):
        for page in (_home, _review_pages):
            with pytest.raises(ValueError, match=r"tampered|identity"):
                page(day)


@pytest.mark.proves("product_host.a_page_opens_a_day_from_its_published_files")
def test_an_update_that_cannot_be_read_says_when_its_task_ended(day):
    """A page places it by that end, never by when the Task was admitted."""
    task = day.operations.workspace_session.task_control_registry.task(day.task)
    with altered(_file(day, "update")):
        listing = day.operations._research_history().listing(limit=None)
    [lost] = [row for row in listing["blocked_entries"] if row["task_id"] == str(day.task)]
    assert task.lifecycle == "SUCCEEDED" and lost["ended_at"] == task.updated_at.isoformat()


@pytest.mark.proves("composition.a_day_is_found_again_by_its_id")
def test_a_day_is_found_again_by_its_id(day):
    """The list names the day, its id opens what the day says first, and its report is the day's
    own, whole."""
    [row] = day.service.get("/api/workbench/record?kind=day")["entries"]
    shown = _home(day)
    asked = {"operation": "RECORD_SHOW", "record_id": row["id"]}
    found = day.service.agent(PortfolioResearchRequestDocument(**asked))

    assert (row["id"], row["conclusion"], found["state"]) == (str(day.task), None, "finished")
    assert (found["conclusion"], found["found"]) == (shown["verdict"]["words"], shown["notices"])
    assert str(shown["counts"]["held"]) in {one["value"] for one in found["rests_on"]}
    quoted = [
        (filing["accession"], filing["filed"])
        for filings in _review_pages(day)["filings"].values()
        for filing in filings
        if filing["passages"]
    ]
    cited = [one for one in found["rests_on"] if one["kind"] == "filing"]
    assert quoted and [(one["accession"], one["filed"]) for one in cited] == quoted
    page = day.service.agent(PortfolioResearchRequestDocument(**asked, record_export=True))["html"]
    assert f"<time>Holding day {shown['date']}</time>" in page


@pytest.mark.proves("product_host.a_page_opens_a_day_from_its_published_files")
def test_a_page_says_of_a_review_what_its_export_says(day):
    book = BookSelector(**{**day.selector, "update_task_id": day.task})
    opened = _unopened(day)._published_day(book)
    shown, _analyses = EvidenceReviewDelivery(day.service.review).published_read_view(
        opened, day.review
    )
    export = urlencode({**day.selector, "review_publication_hash": day.review})
    exported = day.service.get(f"/api/evidence-cro/export?{export}")
    assert shown == {"review": exported["review"], "evidence": exported["evidence"]}


@pytest.mark.proves("product_host.a_page_opens_a_day_from_its_published_files")
def test_a_days_damaged_committee_record_refuses_on_the_page(own_day):
    """The day stands under its committee once one opened on it; a record of it that cannot be read
    refuses, and never leaves the day as one no committee saw."""
    asked = {"title": "Positions", "objective": "Review positions", "kind": "RESEARCH"}
    asked["criteria"] = [{"criterion_id": "positions", "text": "Positions stand."}]
    opened = own_day.service.agent(
        PortfolioResearchRequestDocument(
            operation="GOAL_OPEN", change_reason="Review positions", goal_declaration=asked
        )
    )
    goal, store = UUID(str(opened["goal_id"])), own_day.operations.goals.store
    committee.open_floor(
        store,
        goal,
        own_day.service.get(f"/api/portfolio-update?task_id={own_day.task}"),
        own_day.service.get(f"/api/evidence-cro?{urlencode(own_day.selector)}"),
        session=("claude-code", "committee-reader"),
        now=_NOW,
    )
    assert (
        _home(own_day)["review"] == "COMMITTEE_OPEN" and _review_pages(own_day)["committee"]["open"]
    )
    records = (store.content.root / "attribution" / str(goal)).glob("*.json")
    [record] = [path for path in records if b"committee_open" in path.read_bytes()]
    record.write_bytes(record.read_bytes()[: record.stat().st_size // 2])
    try:
        for page in (_home, _review_pages):
            with pytest.raises(ValueError, match=r"goal\.attribution_invalid"):
                page(own_day)
    finally:
        record.unlink()  # the day the other cases share is again one no committee saw


@pytest.mark.proves("product_host.a_page_opens_a_day_from_its_published_files")
def test_a_page_reads_each_days_update_as_its_proof_reads_it(own_day):
    """A day, the day after with its corrected basis, the first shown from the second's update, and
    the second while the update after it still runs."""
    later, selector = seed_update(own_day.service, own_day.n, previous=own_day.value, observed=True)
    running = seed_update(own_day.service, own_day.n, previous=later, day=1, finished=False)
    corrected = UUID(selector["update_task_id"])
    for task, name in (
        (own_day.task, own_day.name),
        (corrected, later.review_name),
        (corrected, own_day.name),
        (running, later.review_name),
    ):
        read = _unopened(own_day)._read_review_update
        assert read(task, name, proved=False) == read(task, name)


@pytest.mark.proves("product_host.a_days_own_read_keeps_its_review")
def test_a_days_own_read_keeps_its_review_once_its_evidence_has_run_out(
    tmp_path_factory, monkeypatch
):
    """It answers with the same review once one part's Evidence has run out, and once all of it
    has, three days on, until the person asks what was filed since."""
    for owner in (evidence_review_application, book_evidence):  # a day read in parts of one issuer
        monkeypatch.setattr(owner, "coverage_units", _one_issuer_a_part)
    with _one_day(tmp_path_factory) as c:
        _stands_until_asked(c, monkeypatch)


def _one_issuer_a_part(entities, **packing):
    return coverage_units(entities, **{**packing, "unit_limit": 1})


def _stands_until_asked(own_day, monkeypatch):
    service, address = own_day.service, "/api/evidence-cro?" + urlencode(own_day.selector)
    published = service.get(address)
    analyses, packets = service.review.evidence_publications, service.review.evidence_task_adapter
    view = service.review.review_publications.read(own_day.review)
    ran_out, *others = view.dossier.evidence_children
    assert others, "the day is read in parts"
    standing, window = analyses.standing, packets.preparation_window

    def stands(value, *, now):  # a part's analysis and its packet run out at one time
        gone = value.publication_hash == ran_out.analysis_publication_hash
        return "EXPIRED" if gone else standing(value, now=now)

    def until(task, unit_id=None):
        read_at, ends = window(task, unit_id)
        return read_at, _NOW - timedelta(minutes=1) if unit_id == ran_out.unit_id else ends

    with monkeypatch.context() as part:
        part.setattr(analyses, "standing", stands)
        part.setattr(packets, "preparation_window", until)
        partly = service.get(address)
    assert (partly["state"], partly["review_publication_hash"]) == (
        "REVIEW_PUBLISHED",
        own_day.review,
    )
    monkeypatch.setattr(service.review, "clock", lambda: _NOW + timedelta(days=3))
    stood = service.get(address)
    assert (stood["state"], stood["review_publication_hash"]) == (
        "REVIEW_PUBLISHED",
        own_day.review,
    )
    for told in ("required_actions", "issue_cards", "coverage"):
        assert stood[told] == published[told], told
    book = {key: str(value) for key, value in own_day.selector.items()}
    assert stood["next_requests"]["preview"] == {"operation": "EVIDENCE_PREVIEW", **book}
    service.post("/api/evidence-refresh", own_day.selector)
    service.drain()
    newer = service.get(address)
    assert newer["evidence_as_of"] > stood["evidence_as_of"] == published["evidence_as_of"]


@pytest.mark.proves("product_host.a_days_own_read_keeps_its_review")
def test_an_agent_is_told_of_a_review_made_on_evidence_that_had_run_out(day, monkeypatch):
    """The standing of a day's review says that it lapsed only where it had when published."""
    delivery, reviews = EvidenceReviewDelivery(day.service.review), day.service.review
    selector, view = BookSelector(**day.selector), reviews.review_publications.read(day.review)
    assert "lapsed" not in delivery.review_standing(selector)
    late = view.recommendation.evidence_expires_at + timedelta(minutes=1)
    made_late = replace(
        view, publication=view.publication.model_copy(update={"published_at": late})
    )
    monkeypatch.setattr(reviews.review_publications, "read", lambda _name: made_late)
    assert delivery.review_standing(selector)["lapsed"] == "Review expired"
