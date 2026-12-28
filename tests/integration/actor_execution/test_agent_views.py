"""The Analyst's and CRO's one-file bundles, complete material and bounded reads."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

from alphalattice.evidence.alternative_evidence.analysis import views
from alphalattice.evidence.alternative_evidence.analysis.packet import (
    AlternativeEvidencePacket,
    span_aliases,
)
from alphalattice.evidence.alternative_evidence.analysis.views import (
    MAXIMUM_DIFFERENCE_PLACES,
    excerpt_groups,
    render_analyst_bundle,
)
from alphalattice.evidence.alternative_evidence.contracts import seal_contract
from alphalattice.oversight.chief_risk_officer.decision.views import (
    MAXIMUM_COVERAGE_LINES,
    MAXIMUM_UNREPORTED_NAMES,
    carried_issue_words,
    render_review_bundle,
)
from alphalattice.oversight.chief_risk_officer.portfolio_evidence.contracts import (
    POSITION_EPSILON,
    ExposureBand,
)
from alphalattice.protocols.actor_execution import bundles as bundles_module
from alphalattice.protocols.actor_execution.bundles import (
    ANALYST_PROMPT_LIMIT,
    ANALYST_PROMPT_RESERVE,
    BUNDLE_FILE_BYTES,
    BUNDLE_LINE_CHARACTERS,
    READING_RULE,
    AgentBundle,
    BundleBlock,
    BundleSection,
    analyst_brief_tokens,
    analyst_prompt_estimate,
    answer_read,
    compose_bundle,
    pack_sections,
    split_analyst_bundle,
    wrap_text,
)
from alphalattice.protocols.actor_execution.projections import estimate_cl100k_proxy_tokens
from tests._support.alternative_evidence_desk_fixtures import (
    review_on_the_store as review_on_the_store,
)
from tests._support.identity_fixtures import fixture_digest
from tests.alternative_evidence_desk.document_intelligence_support import (
    _obligation,
    _open_recorded,
)
from tests.alternative_evidence_desk.planted_corpus import _recorded_document
from tests.alternative_evidence_desk.review_dossiers import _NOW, _dossier, _finding, _issuer

pytestmark = pytest.mark.usefixtures("review_on_the_store")  # its review runs on the Host's store

HEX64 = re.compile(r"\b[0-9a-f]{64}\b")
CODEX_TOOL_OUTPUT_BYTES = 40_000
"""What Codex hands the model of one tool call's output: 10,000 tokens at four bytes a token,
the middle of the rest cut (measured 2026-09-27)."""
CODEX_READ_ROOM = 4_000
"""What a read's output holds besides the file: Codex's exec header and the shell's own lines
(a PowerShell profile printed 650 bytes on every read in the 12-14 Luna real use)."""


@pytest.mark.parametrize(
    "kind,bound,location_words",
    [
        (
            "unavailable_reasons",
            MAXIMUM_COVERAGE_LINES,
            "complete list, with each unit's issuers and reason",
        ),
        ("missing_evidence", MAXIMUM_COVERAGE_LINES, "complete gap list"),
        ("unreported", MAXIMUM_UNREPORTED_NAMES, "complete issuer list"),
        ("uncounted", MAXIMUM_UNREPORTED_NAMES, "All are in"),
    ],
    ids=["unavailable", "gaps", "unreported", "uncounted"],
)
@pytest.mark.parametrize("extra", [0, 1, 400], ids=["at-bound", "one-over", "long-list"])
def test_every_cro_coverage_preview_retains_its_complete_list(
    kind: str, bound: int, location_words: str, extra: int
) -> None:
    """Each bounded list retains every entry and its read location."""
    count = bound + extra
    if kind == "unreported":
        values = tuple(f"QAUN{index:04d}" for index in range(count))
        dossier = _dossier(
            issuers=tuple(
                _issuer(value, weight_rank=index + 1) for index, value in enumerate(values)
            ),
            findings=(),
        )
    elif kind == "uncounted":
        issuers = tuple(
            _issuer(f"QAUN{index:04d}", weight_rank=index + 1).model_copy(
                update={"missing_passages": 0, "filings_uncounted": 2}
            )
            for index in range(count)
        )
        dossier = _dossier(issuers=issuers, findings=())
        values = tuple(f"{issuer.entity_id} (2)" for issuer in issuers)
    else:
        values = tuple(
            f"unit {index} (QAUN{index:04d}) is not reviewed: " + "Missing source evidence. " * 5
            for index in range(count)
        )
        dossier = _dossier(**{kind: values})
    bundle = render_review_bundle(dossier, task_procedure="")
    _within_bounds(bundle)
    index = bundle.text("README.md")
    heading = {
        "unavailable_reasons": "Unavailable units and issuers",
        "missing_evidence": "Analysis gaps",
        "unreported": "Issuers with no finding",
        "uncounted": "Filings with no record",
    }[kind]
    _, overflow, entries = index.partition(f"\n## {heading} (")
    if extra:
        assert overflow
        assert location_words in index
        assert f"{extra} more" in index
        assert "the coverage sections below" in index
        complete = " ".join(entries.split())
        assert all(" ".join(value.split()) in complete for value in values)
    else:
        assert not overflow
        if kind == "unreported":
            assert f"- No finding was reported for {count} issuer(s): {', '.join(values)}." in index
        elif kind == "uncounted":
            assert f"from this many of its filings: {', '.join(values)}." in index
        elif kind == "missing_evidence":
            assert (
                f"- The analysis records {count} gap(s) in what could be read, among them:" in index
            )
            assert "\n".join(f"  - {value}" for value in values) in index
        else:
            assert "\n".join(f"- {value}" for value in values) in index
        assert location_words not in index


def test_an_excerpt_cut_inside_a_sentence_is_marked_where_it_is_cut(tmp_path: Path) -> None:
    """An excerpt that starts or stops inside a sentence shows the cut; a whole one does not."""
    packet = _packet(tmp_path)
    base = packet.spans[0]
    texts = ("The term is defined. It holds.", "which the Company calls the Adjusted Net")
    spans = tuple(
        base.model_copy(update={"span_handle": f"SPAN-CUT-{n}", "excerpt": text})
        for n, text in enumerate(texts)
    )
    bundle = render_analyst_bundle(replace(packet, spans=spans), task_procedure="")
    material = " ".join(bundle.text("README.md").split())
    assert "It holds. [" not in material
    assert "[…] which" in material and "Adjusted Net […]" in material


@pytest.mark.parametrize("extra", [0, 1], ids=["at-bound", "one-over"])
def test_an_analyst_preview_names_omitted_differences_and_retains_the_full_excerpt(
    tmp_path: Path, extra: int
) -> None:
    """BEHAVIOUR (TE12): overflowing differences have a full read; filing titles are uncut."""
    packet = _packet(tmp_path)
    count = MAXIMUM_DIFFERENCE_PLACES + extra
    representative = " ".join(
        " ".join(f"clause{index}word{word}" for word in range(40)) + f" OLD{index}"
        for index in range(count)
    )
    member = representative
    for index in range(count):
        member = member.replace(f"OLD{index}", f"NEW{index}")
    base = packet.spans[0]
    spans = (
        base.model_copy(update={"span_handle": "SPAN-DIFF-1", "excerpt": representative}),
        base.model_copy(
            update={
                "span_handle": "SPAN-DIFF-2",
                "excerpt": member,
                "available_at": base.available_at - timedelta(days=1),
            }
        ),
    )
    title = "Recorded source " + "long title " * 23 + "TITLE-END"
    document_set = packet.document_set.model_copy(
        update={
            "documents": tuple(
                document.model_copy(update={"title": title})
                for document in packet.document_set.documents
            )
        }
    )
    packet = replace(packet, spans=spans, document_set=document_set)
    groups = excerpt_groups(spans, packet.request.ordered_entity_ids)
    assert len(groups) == 1 and groups[0].members == (spans[1],)
    bundle = render_analyst_bundle(packet, task_procedure="")
    _within_bounds(bundle)
    material = bundle.text("README.md")
    assert title in " ".join(material.split())
    alias = next(
        alias
        for alias, span in span_aliases(spans, packet.request.ordered_entity_ids).items()
        if span == spans[1]
    )
    if extra:
        assert (
            f"{extra} differing place(s) are not shown above; "
            f"read {alias} in full immediately below." in " ".join(material.split())
        )
        assert f"#### {alias} (full excerpt)" in material
        full = material.partition(f"#### {alias} (full excerpt)")[2]
        assert member in " ".join(full.split())
    else:
        assert "differing place(s) are not shown above" not in material
        assert "(full excerpt)" not in material


def _within_bounds(bundle: AgentBundle) -> list[str]:
    ((name, text),) = bundle.files
    assert name == "README.md" and not HEX64.search(text)
    assert max(map(len, text.splitlines())) <= BUNDLE_LINE_CHARACTERS
    lines = text.splitlines(keepends=True)
    if bundle.read_through is None:
        assert not text.startswith("## Read ranges")
        reads = [text]
    else:
        assert text.startswith("## Read ranges\n")
        table = text.split("\n\n", 3)[2]
        bounds = [(int(a), int(b)) for a, b in re.findall(r"^- Lines (\d+)-(\d+)$", table, re.M)]
        assert len(bounds) > 1
        assert bounds[0] == (1, bundle.read_through) and bounds[-1][1] == len(lines)
        assert all(a <= b for a, b in bounds)
        assert all(left[1] + 1 == right[0] for left, right in pairwise(bounds))
        reads = ["".join(lines[start - 1 : end]) for start, end in bounds]
        assert table in reads[0]
    for read in reads:
        assert len(read.encode("utf-8")) <= CODEX_TOOL_OUTPUT_BYTES - CODEX_READ_ROOM
        assert estimate_cl100k_proxy_tokens(read) <= 10_000
        assert read.count("\n") <= 2_000
    return reads


def test_files_are_packed_by_size_and_a_subject_splits_only_when_it_alone_exceeds() -> None:
    """Subjects fill files within the size cap and split between blocks only when a subject alone
    exceeds that cap."""

    line = "x" * 900
    per_file = BUNDLE_FILE_BYTES // (len(line) + 1)  # the 900-character lines a file holds

    def section(key: str, blocks: int, lines_each: int) -> BundleSection:
        return BundleSection(
            key=key,
            heading=f"## {key}",
            blocks=tuple(
                BundleBlock(tuple(line for _ in range(lines_each)), {"filings": 1})
                for _ in range(blocks)
            ),
        )

    small = [section(f"section_{index}", 1, per_file // 6) for index in range(3)]
    large = section("BIG", 6, per_file // 2 + 1)  # six filings over half a file: one a file
    after = section("AFTER", 1, per_file // 6)
    files = pack_sections([*small, large, after], stem="material")
    bundle = compose_bundle(["# Index"], files)

    assert [value.covers for value in files] == [
        ("section_0", "section_1", "section_2"),
        ("BIG part 1 of 6",),
        ("BIG part 2 of 6",),
        ("BIG part 3 of 6",),
        ("BIG part 4 of 6",),
        ("BIG part 5 of 6",),
        ("BIG part 6 of 6", "AFTER"),
    ]
    assert files[0].counts == {"filings": 3}
    _within_bounds(bundle)
    index = bundle.text("README.md")
    for value in files:
        assert value.text in index
    assert READING_RULE in index
    # A long paragraph wraps at a sentence, never past the line bound.
    wrapped = wrap_text(" ".join(f"Sentence {n} states a fact." for n in range(400)))
    assert max(len(value) for value in wrapped) <= BUNDLE_LINE_CHARACTERS
    assert all(value.endswith(".") for value in wrapped)


def test_an_answer_names_the_files_it_read_as_its_own_word() -> None:
    """requirement (OP11): an external answer names under `read` the files of its
    bundle it read whole; the names, each once in the order given, are kept as provenance and
    never reach the answer's own fields, and no list names none. Nothing is refused by them."""

    files = ("README.md", "material-01.md", "material-02.md")
    findings = {"findings": [], "notes": "Nothing material."}
    own, read = answer_read({**findings, "read": [*files, files[0]]})
    assert own == findings and read == files
    assert answer_read({**findings, "read": ["README.md"]})[1] == ("README.md",)
    assert answer_read(findings) == (findings, ())
    assert answer_read({**findings, "read": "README.md"})[1] == ()


def _packet(tmp_path: Path) -> AlternativeEvidencePacket:
    runtime, request, _registry, snapshot, document_set, generation = _open_recorded(
        tmp_path,
        entities=("AAPL", "MSFT"),
        documents=(_recorded_document("AAPL"), _recorded_document("MSFT")),
    )
    receipt, spans = runtime.select_evidence(
        request=request, document_set=document_set, generation=generation
    )
    runtime.close()
    # Two near-identical passages of AAPL's filing, as templated disclosures
    # repeat: the same sentence with another party, date and case number.
    base = next(value for value in spans if value.entity_id == "AAPL")
    template = (
        "On March {day}, 2025, Plaintiff Number {n} filed a complaint in the District of "
        "Delaware (Case No. 1:25-cv-0000{n}) alleging that the Company's products infringed "
        "the plaintiff's patents. The Company filed an answer denying the allegations, and "
        "discovery has commenced in the ordinary course of the proceeding. The Company "
        "believes it has meritorious defenses and intends to defend the action vigorously; "
        "an estimate of the possible loss or range of loss cannot be made at this time, and "
        "the Company has not recorded an accrual with respect to this matter."
    )
    copies = tuple(
        base.model_copy(
            update={
                "span_handle": f"SPAN-S9{n}-R01",
                "excerpt": template.format(day=n + 1, n=n),
                "available_at": base.available_at - timedelta(days=n),
            }
        )
        for n in (1, 2, 3)
    )
    return AlternativeEvidencePacket(
        request=request,
        obligation=_obligation(request),
        snapshot=snapshot,
        document_set=document_set,
        receipt=receipt,
        spans=(*spans, *copies),
    )


def test_the_analyst_bundle_is_clean_packed_and_merges_near_identical_excerpts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """requirement (S2): every excerpt under its alias, near-identical ones
    shown by the words that differ and still citable, the index first with
    the answer's schema and example, no hash anywhere."""

    packet = _packet(tmp_path)
    bundle = render_analyst_bundle(packet, task_procedure="Extract cited facts.")
    assert len(_within_bounds(bundle)) == 1
    index = bundle.text("README.md")
    assert '"cite": [' in index and "a subset is an answer" in index
    assert "## Coverage (written by the program)" in index
    material = index
    aliases = span_aliases(packet.spans, packet.request.ordered_entity_ids)
    for alias in aliases:
        headed = material.count(f"#### {alias}\n")
        listed = len(re.findall(rf"^- {alias} · ", material, flags=re.MULTILINE))
        assert headed + listed == 1, (alias, headed, listed)
    groups = excerpt_groups(packet.spans, packet.request.ordered_entity_ids)
    (templated,) = [group for group in groups if len(group.members) == 2]
    assert templated.representative.excerpt.startswith("On March 2, 2025, Plaintiff Number 1")
    member_lines = [value for value in material.splitlines() if "differs:" in value]
    assert any(
        "Plaintiff Number [2]" in value and "[1:25-cv-00002)]" in value for value in member_lines
    )
    assert "#### " + next(a for a, s in aliases.items() if s == templated.representative) in (
        material
    )
    merged = sum(len(group.members) for group in groups)
    assert f"{merged} near-identical excerpt(s) shown by their differing words" in index

    base = packet.spans[0]
    dense = tuple(
        base.model_copy(
            update={
                "span_handle": f"SPAN-DENSE-{label}",
                "excerpt": f"Excerpt {label}" + symbol * 5_600 + f" ends at {label}.",
                "table_view": None,
            }
        )
        for label, symbol in (("Orchard", " +"), ("River", " /"))
    )
    wide = render_analyst_bundle(
        replace(packet, spans=dense), task_procedure="Extract cited facts."
    )
    reads = _within_bounds(wide)
    assert len(reads) > 1
    for alias, span in span_aliases(dense, packet.request.ordered_entity_ids).items():
        (cited_read,) = [read for read in reads if f"#### {alias}\n" in read]
        assert span.excerpt.split()[-1] in cited_read
    # One multibyte excerpt that a bare 40,000-byte read holds but a read beside its command's
    # own lines does not: it is split across ranges, never left whole to come back cut (the 12-14
    # Luna Analysts reread such ranges in 90-line slices), and the rule names the read's budget.
    near = base.model_copy(
        update={
            "span_handle": "SPAN-NEAR-Lake",
            "excerpt": "Excerpt Lake" + " réservoir" * 3_350 + " ends at Lake.",
            "table_view": None,
        }
    )
    single = render_analyst_bundle(replace(packet, spans=(near,)), task_procedure="Cite.")
    assert 36_000 < len(near.excerpt.encode("utf-8")) < 40_000
    reads = _within_bounds(single)
    assert sum(read.count("réservoir") for read in reads) == 3_350
    assert "ends at Lake." in reads[-1]
    assert "`max_output_tokens` 10000" in single.text("README.md")

    issuers = packet.request.ordered_entity_ids
    parts = split_analyst_bundle(
        issuers,
        lambda scope, _part: render_analyst_bundle(packet, task_procedure="", issuers=scope),
    )
    assert tuple(scope for scope, _part in parts) == ((issuers[0],), (issuers[1],))
    for scope, part in parts:
        assert analyst_prompt_estimate(part) < ANALYST_PROMPT_LIMIT
        material = "\n".join(_within_bounds(part)).partition("\n## Material\n")[2]
        material_aliases = re.findall(r"^(?:#### |- )(S[0-9]+)(?:$| )", material, re.MULTILINE)
        assert sorted(material_aliases) == sorted(
            alias for alias, span in aliases.items() if span.entity_id in scope
        )

    from alphalattice.control.product_host.composition import evidence_tryout

    example = packet.spans[0]
    document = next(
        document
        for document in packet.document_set.documents
        if document.semantic_handle == example.document_handle
    )
    handles = ("DOC-FIRST", "DOC-SECOND", "DOC-THIRD")
    trial = replace(
        packet,
        document_set=packet.document_set.model_copy(
            update={
                "documents": tuple(
                    document.model_copy(update={"semantic_handle": handle}) for handle in handles
                )
            }
        ),
        spans=tuple(
            example.model_copy(
                update={
                    "document_handle": handle,
                    "span_handle": f"SPAN-TRIAL-{index}",
                    "excerpt": f"Filing {index}. " + ("River flows north. " * (index * 13)),
                    "table_view": None,
                }
            )
            for index, handle in enumerate(handles, 1)
        ),
    )
    scope = evidence_tryout.TryoutEvidenceScope(
        UUID(int=1),
        date(2026, 9, 30),
        (document.entity_id,),
        (evidence_tryout.ReviewedHolding("listing", "Held", 0.2),),
        ("Other",),
        unranked=("SPCX",),
    )
    assert "SPCX" in scope.coverage() and "SPCX" not in replace(scope, unranked=()).coverage()
    arguments = {"task_procedure": "Cite each fact.", "instructions": ()}
    _, selected, limit = evidence_tryout.fit_tryout_bundle(trial, scope, **arguments)
    assert selected == frozenset(handles) and limit == 3
    for bound in (2, 1):
        expected = frozenset(handles[:bound])
        sized = render_analyst_bundle(
            trial,
            task_procedure=arguments["task_procedure"],
            instructions=(scope.coverage(bound),),
            document_handles=expected,
        )
        monkeypatch.setattr(
            evidence_tryout,
            "ANALYST_SESSION_BYTES",
            sum(len(body.encode("utf-8")) for _, body in sized.files),
        )
        smaller, selected, limit = evidence_tryout.fit_tryout_bundle(trial, scope, **arguments)
        assert (selected, limit) == (expected, bound)
        assert scope.coverage(bound) in smaller.text("README.md")
        assert f"Filing {bound + 1}." not in "\n".join(body for _, body in smaller.files)
    monkeypatch.setattr(evidence_tryout, "ANALYST_SESSION_BYTES", 1)
    with pytest.raises(ValueError, match=r"tryout\.review_too_large"):
        evidence_tryout.fit_tryout_bundle(trial, scope, **arguments)


CONTROLS = (
    "Disclosure controls and procedures were{} effective as of the end of the period "
    "covered by this report, as management concluded."
)


@pytest.mark.proves("alternative_evidence.routine_excerpts_wait_in_more_md_listed_where_they_stand")
def test_routine_excerpts_wait_in_more_md_listed_where_they_stand(tmp_path, monkeypatch):
    """requirement: README carries each excerpt the review reads, every one inline while the
    brief fits its limit; past it a routine one waits in more.md, listed where it stands by
    alias, why and its lines there, which hold it whole."""
    packet = _packet(tmp_path)
    base = next(span for span in packet.spans if span.entity_id == "AAPL")
    kinds = {  # handle: (excerpt, its matter item or typed reading, whether it waits)
        "SPAN-S81-R01": ("Item 2.02 results: revenue rose 4 per cent in the quarter.", "2.02", 1),
        "SPAN-S82-R01": ("Item 5.02: the chief financial officer resigned on May 2.", "5.02", 0),
        "SPAN-S83-R01": ("Part II Item 2 states no unregistered sales of equity.", "NOT_FOUND", 1),
        # A near-identical pair: routine and adverse readings of one statement stay together.
        "SPAN-S85-R01": (CONTROLS.format(""), "EFFECTIVE", None),
        "SPAN-S84-R01": (CONTROLS.format(" not"), "NOT_EFFECTIVE", None),
        "SPAN-S86-R01": ("[Table of 4 rows not carried into the canonical text.]", None, 1),
        "SPAN-S87-R01": ("Pursuant to the requirements of the Securities Exchange Act.", None, 1),
        "SPAN-S88-R01": ("Item 9.01 Financial Statements and Exhibits", None, 0),  # never alone
        "SPAN-S89-R01": ("A supplier halted shipments of the main component in June.", None, 0),
        "SPAN-S90-R01": ("Item 2.06 Material Impairments. We expect a material charge.", None, 0),
    }
    older = {"SPAN-S84-R01": base.available_at - timedelta(days=30)}  # the adverse one, earlier
    spans = tuple(
        base.model_copy(
            update={
                "span_handle": handle,
                "excerpt": " ".join([text] * 8) if waits else text,  # moving them saves room
                "table_view": None,
                "available_at": older.get(handle, base.available_at),
            }
        )
        for handle, (text, _reading, waits) in kinds.items()
    )
    (pair,) = [group for group in excerpt_groups(spans, ("AAPL",)) if group.members]
    # The routine reading represents the adverse one, which waits only if it would alone.
    assert (pair.representative.span_handle, pair.members[0].span_handle) == (
        "SPAN-S85-R01",
        "SPAN-S84-R01",
    )
    window = SimpleNamespace(part=1, part_count=1)
    matters = {
        handle: (None, SimpleNamespace(family="CORPORATE_EVENT", title=f"Item {item}"), window)
        for handle, (_text, item, _waits) in kinds.items()
        if item in {"2.02", "5.02"}
    }

    def reading(value: str) -> tuple[SimpleNamespace, SimpleNamespace | None]:
        observation = SimpleNamespace(family="DISCLOSURES", state=value, reason="read")
        instance = SimpleNamespace(
            subject="controls", action="CONCLUDED", period_text="", polarity=value
        )
        return observation, None if value == "NOT_FOUND" else instance

    typed = {
        handle: reading(value)
        for handle, (_text, value, _waits) in kinds.items()
        if value in {"NOT_FOUND", "NOT_EFFECTIVE", "EFFECTIVE"}
    }
    monkeypatch.setattr(views, "matter_views", lambda _receipt: matters)
    monkeypatch.setattr(views, "typed_views", lambda _receipt: typed)

    # A brief within its limit carries every excerpt inline: nothing is read on request.
    inline = render_analyst_bundle(replace(packet, spans=spans), task_procedure="")
    assert [name for name, _text in inline.files if name == "more.md"] == []
    assert "waits in more.md" not in inline.text("README.md")
    monkeypatch.setattr(views, "ANALYST_PROMPT_LIMIT", 0)  # past its limit, routine ones wait
    bundle = render_analyst_bundle(replace(packet, spans=spans), task_procedure="")
    # Each brief carries its renderer's measure: sizing and packing it again encode only the
    # on-request file.
    encoded: list[str] = []
    count = bundles_module.estimate_cl100k_proxy_tokens
    monkeypatch.setattr(
        bundles_module,
        "estimate_cl100k_proxy_tokens",
        lambda text: encoded.append(text) or count(text),
    )
    assert analyst_prompt_estimate(inline) + analyst_brief_tokens(inline) > 0 and encoded == []
    assert analyst_brief_tokens(bundle) > analyst_prompt_estimate(bundle) - ANALYST_PROMPT_RESERVE
    assert encoded == [bundle.text("more.md")]
    monkeypatch.setattr(bundles_module, "estimate_cl100k_proxy_tokens", count)

    index, more = bundle.text("README.md"), bundle.text("more.md").splitlines()
    aliases = {span.span_handle: alias for alias, span in span_aliases(spans, ("AAPL",)).items()}
    for handle, (text, _reading, waits) in kinds.items():
        alias = aliases[handle]
        listed = re.search(rf"^- {alias} · waits in more\.md lines (\d+)-(\d+) · ", index, re.M)
        if waits is None:  # the mixed pair stays in README: one whole, one by its difference
            assert listed is None
            assert f"#### {alias}\n" in index or f"\n- {alias} · " in index
            continue
        assert (listed is not None, f"#### {alias}\n" in index) == (bool(waits), not waits)
        if listed:
            held = more[int(listed[1]) - 1 : int(listed[2])]
            assert held[0] == f"#### {alias}" and text in " ".join(held)
    # more.md is read only on request, so it is no part of the brief's required read.
    readme_only = replace(bundle, files=bundle.files[:1])
    assert analyst_prompt_estimate(bundle) == analyst_prompt_estimate(readme_only)
    # A routine excerpt too short for its stub to save room stays whole in README, the brief
    # rendered as before: the required read never grows, so a brief that fit still fits.
    table = next(span for span in spans if span.span_handle == "SPAN-S86-R01")
    short = table.model_copy(update={"excerpt": kinds["SPAN-S86-R01"][0]})
    alone = render_analyst_bundle(replace(packet, spans=(short,)), task_procedure="")
    assert [name for name, _text in alone.files] == ["README.md"]
    (only,) = span_aliases((short,), ("AAPL",))
    assert f"#### {only}" in alone.text("README.md").splitlines()


def test_the_review_header_keeps_positions_date_apart_from_evidence_clock(host_local_clock):
    """The dated book and the Evidence cutoff are separate facts in the agent's header."""
    from alphalattice.oversight.chief_risk_officer.portfolio_evidence.contracts import (
        PortfolioUpdateReviewSubject,
    )

    subject = PortfolioUpdateReviewSubject(
        update_task_id="00000000-0000-4000-8000-000000000001",
        update_publication_hash=fixture_digest("update-publication"),
        position_hash=fixture_digest("positions"),
        checkpoint_hash=fixture_digest("checkpoint"),
        position_basis="OBSERVED_RESEARCH_ENTRY",
        strategy_package_id="test",
        observed_through="2026-10-16",
        formation_session="2026-10-15",
        entry_session="2026-10-16",
    )
    dossier = _dossier()
    dossier = seal_contract(
        type(dossier),
        "dossier_hash",
        **{
            **{key: value for key, value in dossier if key != "dossier_hash"},
            **dict.fromkeys(("report_hash", "result_hash", "candidate_hash", "handoff_hash")),
            "book_authority": subject.book_authority,
            "update_subject": subject,
            "evidence_as_of": host_local_clock,
            "evidence_expires_at": host_local_clock + timedelta(days=1),
        },
    )
    before = dossier.model_dump(mode="json")
    head = render_review_bundle(dossier, task_procedure="").text("README.md")
    assert "Positions for 2026-10-16" in head
    assert "2026-10-17 22:44" in head and host_local_clock.isoformat() in head
    assert dossier.model_dump(mode="json") == before


def test_the_review_bundle_states_the_holdings_once_and_packs_the_findings() -> None:
    """requirement (S2): the dossier's semantics as Markdown -- holdings in
    their own file once, findings under their aliases by issuer, a program
    coverage note -- and no hash; measured on a 490-issuer book."""

    dossier = _dossier()
    bundle = render_review_bundle(dossier, task_procedure="Review.")
    assert len(_within_bounds(bundle)) == 1
    text = bundle.text("README.md")
    assert "your opinion for the book's owner" in " ".join(text.split())
    assert text.count("| AAPL |") == 1
    expected_held = sum(issuer.ending_weight > 0 for issuer in dossier.issuers)
    count = re.search(r"## Holdings \((\d+) held", text)
    assert count and int(count[1]) == expected_held
    exited = _issuer("EXIT").model_copy(
        update={"ending_weight": POSITION_EPSILON / 2, "transition": "EXITED"}
    )
    scoped = render_review_bundle(_dossier(issuers=(*dossier.issuers, exited)), task_procedure="")
    assert re.search(r"## Holdings \((\d+) held", scoped.text("README.md"))[1] == str(expected_held)
    assert f"### F1 · {dossier.findings[0].topic} · {dossier.findings[0].direction}" in text
    assert '"findings": [' in bundle.text("README.md")
    book = str(dossier.book_authority)  # the kind in words, its code beside them to copy
    assert re.search(rf"^Book: [A-Z][a-z][a-z ]+ \(`{book}`\)\.", bundle.text("README.md"), re.M)
    # Written by the program (S6): when each finding's documents were filed,
    # and the issuers in scope no finding names.
    filed = (_NOW - timedelta(days=1)).date().isoformat()
    assert f"Filed: {filed}." in text
    assert "No finding was reported" not in bundle.text("README.md")
    quiet = _dossier(issuers=(_issuer(), _issuer("ZZZ", weight_rank=5)))
    assert "- No finding was reported for 1 issuer(s): ZZZ." in (
        render_review_bundle(quiet, task_procedure="").text("README.md")
    )

    issuers = tuple(
        _issuer(f"Q{index:03d}", band=ExposureBand.LOW, weight_rank=index)
        for index in range(1, 491)
    )
    findings = tuple(
        _finding(handle=f"FIND-Q{index:03d}-1", entity=f"Q{index:03d}") for index in range(1, 491)
    )
    wide = _dossier(issuers=issuers, findings=findings)
    reads = _within_bounds(render_review_bundle(wide, task_procedure=""))
    assert len(reads) > 1
    citations = [
        alias for read in reads for alias in re.findall(r"^### (F\d+) ·", read, flags=re.M)
    ]
    assert citations == [f"F{index}" for index in range(1, 491)]
    assert all(
        read.count(f"Filed: {filed}.") == len(re.findall(r"^### F\d+ ·", read, flags=re.M))
        for read in reads
    )


@pytest.mark.proves("chief_risk_officer.carried_issues_name_both_books")
def test_the_cro_bundle_dates_carried_weights_to_the_books_that_hold_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Replay the two books with same-day reviews, carried, exited and partly held issues."""
    from alphalattice.control.product_host.composition.evidence_review_application import (
        EvidenceReviewApplication,
    )
    from alphalattice.control.product_host.composition.evidence_review_bundles import (
        EvidenceReviewBundles,
    )
    from alphalattice.control.product_host.composition.evidence_review_delivery import (
        EvidenceReviewDelivery,
    )
    from alphalattice.evidence.alternative_evidence.analysis import packet as packet_module
    from alphalattice.evidence.alternative_evidence.publication.artifacts import (
        AlternativeEvidenceArtifactStore,
    )
    from alphalattice.oversight.chief_risk_officer.decision.book_evidence import BookSelector
    from alphalattice.oversight.chief_risk_officer.decision.portfolio_review import (
        PortfolioReviewAnswer,
        PortfolioReviewAnswerRisk,
        PortfolioReviewOpenIssue,
        PortfolioReviewPublication,
        open_issue_aliases,
    )
    from alphalattice.oversight.chief_risk_officer.portfolio_evidence.contracts import (
        PortfolioUpdateReviewSubject,
    )
    from alphalattice.oversight.chief_risk_officer.publication.portfolio_review import (
        PortfolioReviewPublicationService,
    )
    from tests.alternative_evidence_desk.review_dossiers import _seal

    class CountingStore(AlternativeEvidenceArtifactStore):
        dossier_reads = 0

        def load(self, category, identity, model):
            self.dossier_reads += category == "cro-review-dossiers"
            return super().load(category, identity, model)

    store = CountingStore(tmp_path / "sealed")
    service = PortfolioReviewPublicationService(store)
    cutoff = _NOW.replace(month=12, day=21)
    prior = (("ACN", 0.0040), ("ADI", 0.0193), ("ORCL", 0.0053))
    current = (("ACN", 0.0092), ("ADI", 0.0144))
    exited = (*current, ("ORCL", 0.0))
    matters = (
        (("ACN",), "ACN at 0.40% can see its margin reduced."),
        (("ADI",), "The supplier constraint reduces shipments."),
        (("ORCL",), "Delayed builds can reduce renewals."),
        (("ADI", "ORCL"), "A shared supplier constrains both holdings."),
    )
    findings = tuple(
        _finding(handle=f"FIND-PLANTED-{index}", entities=entities)
        for index, (entities, _) in enumerate(matters, 1)
    )

    def position(name, weight, rank):
        return _issuer(name, weight_rank=rank).model_copy(
            update={"ending_weight": weight, "transition": "INCREASED" if weight else "EXITED"}
        )

    def book(day, weights, moment, issues=(), *, family="fixture", evidence=findings):
        held = {name for name, _ in weights}
        book_findings = tuple(
            value.model_copy(
                update={"affected_entities": tuple(e for e in value.affected_entities if e in held)}
            )
            for value in evidence
            if held.intersection(value.affected_entities)
        )
        source = _dossier(
            issuers=tuple(
                position(name, weight, rank) for rank, (name, weight) in enumerate(weights, 1)
            ),
            findings=book_findings,
        )
        subject = PortfolioUpdateReviewSubject(
            update_task_id=UUID(int=1),
            update_publication_hash=fixture_digest("update-" + day),
            position_hash=fixture_digest("book-" + day),
            checkpoint_hash=fixture_digest("checkpoint-" + day),
            position_basis="OBSERVED_RESEARCH_ENTRY",
            strategy_package_id=family,
            observed_through=day,
            formation_session=day,
            entry_session=day,
        )
        return seal_contract(
            type(source),
            "dossier_hash",
            **{
                **{key: value for key, value in source if key != "dossier_hash"},
                **dict.fromkeys(("report_hash", "result_hash", "candidate_hash", "handoff_hash")),
                "book_authority": subject.book_authority,
                "update_subject": subject,
                "evidence_as_of": moment,
                "evidence_expires_at": moment + timedelta(days=1),
                "open_issues": issues,
            },
        )

    def publish(dossier, answer, moment):
        receipt, recommendation = _seal(dossier, answer)
        for owner, digest, value in (
            ("cro-review-dossiers", dossier.dossier_hash, dossier),
            ("cro-review-receipts", receipt.receipt_hash, receipt),
            ("cro-review-recommendations", recommendation.recommendation_hash, recommendation),
        ):
            store.publish(owner, digest, value)
        publication = seal_contract(
            PortfolioReviewPublication,
            "publication_hash",
            **{
                name: getattr(dossier, name)
                for name in (
                    "book_authority",
                    "report_hash",
                    "update_subject",
                    "experiment_subject",
                    "result_hash",
                    "issuer_scope_hash",
                    "analysis_publication_hash",
                    "dossier_hash",
                )
            },
            review_key=fixture_digest(moment.isoformat()),
            decision_receipt_hash=receipt.receipt_hash,
            recommendation_hash=recommendation.recommendation_hash,
            decision_policy_hash=receipt.decision_policy_hash,
            published_at=moment,
        )
        return service.publish(publication=publication)

    def opened(moment, held):
        return tuple(
            PortfolioReviewOpenIssue(
                open_issue_handle=state.open_issue_handle,
                affected_entities=tuple(
                    name for name in state.issue.affected_entities if name in held
                ),
                raised_on=state.raised_on,
                assessed_on=state.assessed_on,
                cited_finding_handles=state.issue.cited_finding_handles,
                causal_channel=state.issue.causal_channel,
                severity_if_true=state.issue.severity_if_true,
                evidence_interpretation=state.issue.evidence_interpretation,
                recommendation=state.issue.recommendation,
            )
            for state in service.open_issues(frozenset(held), as_of=moment)
        )

    def application_for(dossier, weights, *, mapping_failures=()):
        subject = dossier.update_subject
        selector = BookSelector(
            update_task_id=subject.update_task_id,
            update_publication_hash=subject.update_publication_hash,
            position_basis=subject.position_basis,
        )
        scope = SimpleNamespace(
            selected_issuers=tuple(
                position(entity, weight, rank) for rank, (entity, weight) in enumerate(weights, 1)
            ),
            mapping_failures=mapping_failures,
        )
        resolved = SimpleNamespace(book=SimpleNamespace(report=None, report_hash=None), scope=scope)
        app = SimpleNamespace(
            _review_selector=lambda value: value,
            clock=lambda: dossier.evidence_as_of,
            playpen_root=Path(__file__).resolve().parents[3],
            workspace=tmp_path,
            artifacts=store,
            review_publications=service,
            resolve_book=lambda chosen: resolved,
            _resolve_review_dossier=lambda chosen, **context: dossier,
            _review_dossier_read=lambda chosen, **context: (dossier, dossier.evidence_as_of, None),
            _selector_for_dossier=EvidenceReviewApplication._selector_for_dossier,
            _decision_policy=lambda: SimpleNamespace(binding_hash=fixture_digest("policy")),
            road_refusal=lambda value: None,
            published_review_for_book=lambda value: None,
            review_offer=lambda chosen, *, book: {},
            _review_submission=lambda value, **context: {
                "operation": "CRO_REVIEW_SUBMIT",
                "dossier_hash": value.dossier_hash,
                "review_read_at": context["read_at"].isoformat(),
            },
        )
        reads = []

        def carried(value, **context):
            reads[:] = EvidenceReviewApplication.carried_issue_reads(app, value, **context)
            return tuple(reads)

        app.carried_issue_reads = carried
        return app, selector, reads

    def read_bundle(dossier, weights, name, *, mapping_failures=()):
        app, selector, reads = application_for(dossier, weights, mapping_failures=mapping_failures)
        answer = EvidenceReviewBundles(app).prepare_agent_bundle(
            role="CRO", selector=selector, directory=str(tmp_path / name)
        )
        assert answer["status"] == "AGENT_BUNDLE_READY"
        bundle = AgentBundle(
            files=tuple((row["name"], row["text"]) for row in answer["files"]),
            read_through=answer.get("read_through"),
        )
        return reads, " ".join(" ".join(_within_bounds(bundle)).split())

    first_positions = (("ACN", 0.0060), *prior[1:])
    first = book("2026-12-17", first_positions, cutoff)
    fresh_reads, fresh_text = read_bundle(first, first_positions, "first")
    assert not fresh_reads and "## No longer held" not in fresh_text
    risks = tuple(
        PortfolioReviewAnswerRisk(
            findings=(f"F{index}",),
            why=words,
            severity="HIGH",
            confidence="SUPPORTED",
            recommendation="Review the affected holding.",
        )
        for index, (_, words) in enumerate(matters, 1)
    )
    publish(first, PortfolioReviewAnswer(risks=risks), cutoff)
    second = cutoff + timedelta(minutes=5)
    reassessed = book("2026-12-18", prior, second, opened(second, dict(prior)))
    acn = next(
        alias
        for alias, handle in open_issue_aliases(reassessed).items()
        if any(
            item.open_issue_handle == handle and item.affected_entities == ("ACN",)
            for item in reassessed.open_issues
        )
    )
    publish(
        reassessed,
        PortfolioReviewAnswer(risks=(risks[0].model_copy(update={"carries": acn}),)),
        second,
    )
    third = second + timedelta(minutes=5)
    today = book("2026-12-21", current, third, opened(third, dict(current)))
    before = today.model_dump(mode="json")
    register = store.root / "cro-review-register"
    files = {path: path.read_bytes() for path in register.rglob("*") if path.is_file()}
    reads, text = read_bundle(today, exited, "same-day")
    table = (
        (("ACN",), ((0.0040, 0.0092),), False),
        (("ADI",), ((0.0193, 0.0144),), False),
        (("ORCL",), ((0.0053, 0.0),), True),
        (("ADI", "ORCL"), ((0.0193, 0.0144), (0.0053, 0.0)), False),
    )
    assert len(reads) == len(table)
    for entities, weights, gone in table:
        issue = next(
            row for row in reads if tuple(item["name"] for item in row["holdings"]) == entities
        )
        assert issue["no_longer_held"] is gone
        assert issue["raised"] == {"book_date": "2026-12-17", "reviewed_on": "2026-12-21"}
        assessed_day = "2026-12-18" if entities == ("ACN",) else "2026-12-17"
        assert issue["assessed"] == {"book_date": assessed_day, "reviewed_on": "2026-12-21"}
        assert issue["current_book_date"] == "2026-12-21"
        assert (
            tuple((item["assessed_weight"], item["current_weight"]) for item in issue["holdings"])
            == weights
        )
        words = carried_issue_words(issue)
        assert words in text
        for entity, (earlier, now) in zip(entities, weights, strict=True):
            assert f"{entity} {earlier:.2%}" in words
            if now:
                assert f"{now:.2%}" in words
    assert "## No longer held" in text
    assert matters[0][1] in text
    # ADI is absent from the dossier because there is no admitted finding.
    # The exact current book still owns ADI, while ORCL has actually left it.
    limited = book("2026-12-21", current[:1], third, opened(third, {"ACN"}))
    partial_reads, partial_text = read_bundle(limited, exited, "partial-evidence")
    assert {row["holdings"][0]["name"] for row in partial_reads if row["no_longer_held"]} == {
        "ORCL"
    }, partial_text
    unread, _ = read_bundle(limited, exited, "mapping-gap", mapping_failures=("unmapped",))
    assert not any(row["no_longer_held"] for row in unread)
    assert today.model_dump(mode="json") == before
    assert {path: path.read_bytes() for path in register.rglob("*") if path.is_file()} == files

    # A later review of another strategy silently carries the earlier register
    # issue. Its next book must keep the exit with its original assessment.
    bridge_cutoff = cutoff + timedelta(days=1)
    bridge = book(
        "2026-12-21", prior, bridge_cutoff, opened(bridge_cutoff, dict(prior)), family="fixture-b"
    )
    publish(bridge, PortfolioReviewAnswer(), bridge_cutoff)
    next_cutoff = bridge_cutoff + timedelta(days=1)
    next_book = book(
        "2026-12-22", current[:1], next_cutoff, opened(next_cutoff, {"ACN"}), family="fixture-b"
    )
    opened_before = store.dossier_reads
    next_reads, next_text = read_bundle(next_book, exited, "carried-exit")
    cohort_reads = store.dossier_reads - opened_before
    assert cohort_reads == 2
    exits = [row for row in next_reads if row["no_longer_held"]]
    assert len(exits) == 1 and exits[0]["holdings"][0]["name"] == "ORCL", next_text
    assert exits[0]["assessed"] == {"book_date": "2026-12-17", "reviewed_on": "2026-12-21"}
    assert "## No longer held" in next_text

    following = next_cutoff + timedelta(days=1)
    following_book = book(
        "2026-12-23", current[:1], following, opened(following, {"ACN"}), family="fixture-b"
    )
    _, following_text = read_bundle(following_book, current, "after-exit")
    assert "## No longer held" not in following_text

    alien = (_finding(handle="FIND-PLANTED-OTHER", entities=("IBM",)),)
    other_risk = risks[0].model_copy(update={"why": "Disruption affects the other strategy."})
    for index in range(100):
        moment = third + timedelta(seconds=index + 1)
        unrelated = book(
            "2026-12-20", (("IBM", 0.02),), moment, family="fixture-other", evidence=alien
        )
        answer = PortfolioReviewAnswer(risks=(other_risk,) if index == 0 else ())
        publish(unrelated, answer, moment)
    opened_before = store.dossier_reads
    crowded_reads, crowded_text = read_bundle(next_book, exited, "same-exit-with-unrelated-history")
    assert store.dossier_reads - opened_before == cohort_reads
    assert crowded_reads == next_reads
    assert other_risk.why not in crowded_text

    # A sealed dossier can still name an issuer that exited on this book.
    # Every part with that issue's words carries its comparison and no alias offers it.
    with_exit = book("2026-12-21", exited, third, opened(third, dict(exited)))
    app, selector, _ = application_for(with_exit, exited)
    evidence_records = {
        ("analysis-publications", with_exit.analysis_publication_hash): SimpleNamespace(
            analyst_brief_hash=with_exit.analyst_brief_hash,
            access_receipt_hash=fixture_digest("carried issue access receipt"),
        ),
        ("analyst-briefs", with_exit.analyst_brief_hash): SimpleNamespace(completion=None),
    }
    analysis_store = SimpleNamespace(
        load=lambda category, digest, contract: evidence_records[category, digest]
    )
    app._require_evidence_publications = lambda: SimpleNamespace(store=analysis_store)
    app.evidence_task_adapter = None
    delivery = EvidenceReviewDelivery(app)
    monkeypatch.setattr(packet_module, "MINIMUM_DELIVERY_BUDGET_BYTES", 1024)
    whole = delivery.export_dossier(selector)
    assert whole["dossier"] == with_exit.model_dump(mode="json")
    by_handle = {row["open_issue_handle"]: row for row in whole["carried_issues"]}
    departed = {handle for handle, row in by_handle.items() if row["no_longer_held"]}
    assert len(departed) == 1
    assert whole["open_issue_aliases"] == {
        alias: handle
        for alias, handle in open_issue_aliases(with_exit).items()
        if handle not in departed
    }

    budget = (
        whole["delivery"]["response_bytes"] + packet_module.DELIVERY_ENVELOPE_ALLOWANCE_BYTES - 512
    )
    parts = [delivery.export_dossier(selector, delivery_budget_bytes=budget)]
    for index in range(2, parts[0]["delivery"]["part_count"] + 1):
        parts.append(
            delivery.export_dossier(selector, delivery_budget_bytes=budget, delivery_part=index)
        )
    assert len(parts) > 1
    for part in parts:
        context = {row["open_issue_handle"] for row in part.get("carried_issues", ())}
        assert {row["open_issue_handle"] for row in part["dossier"]["open_issues"]} == context
        assert part["open_issue_aliases"] == whole["open_issue_aliases"]
