"""Typed source payloads before canonical document admission."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Any, Final, Literal, NotRequired, Self, TypedDict, cast, get_args

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.runtime_resources import message_entries
from alphalattice.capabilities.domain_contracts.sealing import scoped_payload_digest
from alphalattice.control.workspace_runtime.verified_facts import SOURCE_OBJECT_ZLIB, verified_body
from alphalattice.kernel.identity import BLAKE3_PATTERN, blake3_filename

from ..contracts import (
    MAXIMUM_SOURCE_DOCUMENT_BYTES,
    AlternativeEvidenceClass,
    AlternativeEvidenceContract,
    PublishedPrecision,
    form_family,
    validate_contract_identity,
)

_HASH = BLAKE3_PATTERN


def _validate_temporal_fields(
    *,
    published_at: datetime | None,
    published_precision: str | None,
    report_period_end: date | None,
    retrieved_at: datetime | None,
    code: str,
) -> None:
    if published_precision is not None and published_at is None:
        raise ValueError(f"{code}_precision_without_publication")
    if retrieved_at is not None and (
        retrieved_at.tzinfo is None or retrieved_at.utcoffset() is None
    ):
        raise ValueError(f"{code}_clock_invalid")
    if (
        published_at is not None
        and published_precision == "DATE"
        and (
            published_at.hour
            or published_at.minute
            or published_at.second
            or published_at.microsecond
        )
    ):
        raise ValueError(f"{code}_date_precision_not_midnight")
    del report_period_end


class AcquiredEvidenceDocument(BaseModel):  # type: ignore[misc]
    """Bounded source bytes and provenance; never exposed to the model."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        ser_json_bytes="base64",
        val_json_bytes="base64",
    )

    semantic_handle: str = Field(pattern=r"^DOC-[A-Z0-9-]{1,48}$")
    entity_id: str = Field(min_length=1, max_length=32)
    source_name: Literal["SEC_EDGAR", "ISSUER_RECORDED"]
    source_right: Literal[
        "SEC_PUBLIC_OFFICIAL_ACCESS",
        "USER_PROVIDED_FOR_LOCAL_RESEARCH",
    ]
    evidence_class: AlternativeEvidenceClass
    document_type: str = Field(min_length=1, max_length=40)
    revision: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=300)
    published_at: datetime | None = None
    accepted_at: datetime | None = None
    available_at: datetime
    media_type: Literal["text/html", "text/plain", "text/markdown"]
    content: bytes = Field(min_length=1)
    immutable_source: bool
    limitations: tuple[str, ...] = ()
    source_content_hash: str = Field(pattern=BLAKE3_PATTERN)
    # Time is evidence metadata: each meaning is kept apart and absent from
    # the identity when unknown, so documents acquired before these were
    # recorded keep their references' hashes.
    published_precision: PublishedPrecision | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    report_period_end: date | None = Field(default=None, exclude_if=lambda value: value is None)
    """The period the filing reports on, as the official submissions metadata
    states it (SEC `reportDate`); distinct from the filing date, the acceptance
    instant and any date the text states."""
    retrieved_at: datetime | None = Field(default=None, exclude_if=lambda value: value is None)
    """When this system obtained the bytes -- the response's own clock. Never a
    disclosure time: a later retrieval of an old filing does not change its age."""
    source_cik: str | None = Field(default=None, exclude_if=lambda value: value is None)
    source_document_name: str | None = Field(
        default=None, max_length=300, exclude_if=lambda value: value is None
    )
    """The resource identity the bytes were acquired under -- the issuer's
    CIK and the document name inside the accession -- so a later scope can
    find the retained bytes before asking the source again. Absent on
    documents acquired before it was recorded."""

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_document(self) -> Self:
        """Validate source clocks, SEC acceptance, resource metadata and acquired-content identity.

        Returns:
            This validated contract.

        Raises:
            ValueError: CIK, temporal metadata, required SEC acceptance or source-content commitment
                is invalid.
        """
        if self.source_cik is not None and not re.fullmatch(r"[0-9]{10}", self.source_cik):
            raise ValueError("alternative_evidence.source_cik_invalid")
        for value in (self.published_at, self.accepted_at, self.available_at):
            if value is not None and (value.tzinfo is None or value.utcoffset() is None):
                raise ValueError("alternative_evidence.source_document_clock_invalid")
        if self.source_name == "SEC_EDGAR" and self.accepted_at is None:
            raise ValueError("alternative_evidence.sec_accepted_at_missing")
        _validate_temporal_fields(
            published_at=self.published_at,
            published_precision=self.published_precision,
            report_period_end=self.report_period_end,
            retrieved_at=self.retrieved_at,
            code="alternative_evidence.source_document",
        )
        # Its acquisition sealed this payload in the stage: the seal is answered, not rehashed.
        expected = scoped_payload_digest(
            {
                "source_name": self.source_name,
                "revision": self.revision,
                "media_type": self.media_type,
                "content_hex": self.content.hex(),
            },
            "source_content_hash",
            self.source_content_hash,
            digest=canonical_hash,
        )
        if self.source_content_hash != expected:
            raise ValueError("alternative_evidence.source_document_hash_invalid")
        return self


class AcquiredEvidenceDocumentSet(AlternativeEvidenceContract):
    """The retained inline form: every request's set carried its documents' bytes.

    Read for the Tasks and analyses sealed under it; no new set is written this
    way. `AcquiredEvidenceSourceReferenceSet` is the active writer.
    """

    kind: Literal["AcquiredEvidenceDocumentSet"] = "AcquiredEvidenceDocumentSet"
    request_hash: str = Field(pattern=BLAKE3_PATTERN)
    source_snapshot_hash: str = Field(pattern=BLAKE3_PATTERN)
    documents: tuple[AcquiredEvidenceDocument, ...]
    acquired_at: datetime
    source_set_hash: str = Field(pattern=BLAKE3_PATTERN)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_set(self) -> Self:
        """Require unique acquired document handles, an aware acquisition clock and set identity.

        Returns:
            This validated contract.

        Raises:
            ValueError: Document handles repeat, the acquisition clock is naive, or source-set
                identity differs.
        """
        handles = tuple(value.semantic_handle for value in self.documents)
        if len(handles) != len(set(handles)):
            raise ValueError("alternative_evidence.source_document_handle_duplicate")
        if self.acquired_at.tzinfo is None or self.acquired_at.utcoffset() is None:
            raise ValueError("alternative_evidence.source_document_set_clock_invalid")
        validate_contract_identity(self, "source_set_hash")
        return self


SOURCE_OBJECT_ROOT = ".system/source-objects"
"""Where the evidence Workspace keeps original source bytes, one object per
distinct content, addressed by the BLAKE3 of the bytes."""


def source_object_relative(content_digest: str) -> str:
    return f"{SOURCE_OBJECT_ROOT}/{blake3_filename(content_digest)}"


def source_object_bytes(stored: bytes, content_digest: str, content_bytes: int) -> bytes:
    """The original bytes a kept source object holds, as kept or expanded from its zlib form.

    Bytes that already have the identity are the original, whatever they begin with; only bytes
    that do not, and start with `SOURCE_OBJECT_ZLIB`, are expanded, never past the identity's
    length. Anything else, or an expansion without the identity, is tampered.
    """
    original = verified_body(stored, content_digest, form="raw", size=content_bytes)  # type: bytes | None
    if original is None and stored.startswith(SOURCE_OBJECT_ZLIB):
        original = verified_body(stored, content_digest, form="zlib", size=content_bytes)
    if original is None:
        raise ValueError("alternative_evidence.source_object_tampered")
    return original


class AcquiredEvidenceDocumentReference(BaseModel):  # type: ignore[misc]
    """One acquired document's provenance, naming its original bytes by address.

    Everything `AcquiredEvidenceDocument` records except the bytes themselves,
    which live once in the evidence Workspace's source-object store; a set
    that references a filing already held adds its provenance only. The
    `source_content_hash` is the one the acquisition computed over the bytes
    and is verified again when the bytes are resolved.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    semantic_handle: str = Field(pattern=r"^DOC-[A-Z0-9-]{1,48}$")
    entity_id: str = Field(min_length=1, max_length=32)
    source_name: Literal["SEC_EDGAR", "ISSUER_RECORDED"]
    source_right: Literal[
        "SEC_PUBLIC_OFFICIAL_ACCESS",
        "USER_PROVIDED_FOR_LOCAL_RESEARCH",
    ]
    evidence_class: AlternativeEvidenceClass
    document_type: str = Field(min_length=1, max_length=40)
    revision: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=300)
    published_at: datetime | None = None
    accepted_at: datetime | None = None
    available_at: datetime
    media_type: Literal["text/html", "text/plain", "text/markdown"]
    content_digest: str = Field(pattern=BLAKE3_PATTERN)
    content_bytes: int = Field(gt=0)
    content_object_path: str = Field(min_length=1)
    immutable_source: bool
    limitations: tuple[str, ...] = ()
    source_content_hash: str = Field(pattern=BLAKE3_PATTERN)
    published_precision: PublishedPrecision | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    report_period_end: date | None = Field(default=None, exclude_if=lambda value: value is None)
    retrieved_at: datetime | None = Field(default=None, exclude_if=lambda value: value is None)
    source_cik: str | None = Field(default=None, exclude_if=lambda value: value is None)
    source_document_name: str | None = Field(
        default=None, max_length=300, exclude_if=lambda value: value is None
    )

    @property
    def resource_key(self) -> tuple[str, str | None, str, str | None]:
        """Return the source resource key retained with the acquired document reference.

        `(source, CIK, accession, document name)`; the CIK and the name are
        None on references sealed before they were recorded.
        """
        return (self.source_name, self.source_cik, self.revision, self.source_document_name)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_reference(self) -> Self:
        if self.source_cik is not None and not re.fullmatch(r"[0-9]{10}", self.source_cik):
            raise ValueError("alternative_evidence.source_cik_invalid")
        for value in (self.published_at, self.accepted_at, self.available_at):
            if value is not None and (value.tzinfo is None or value.utcoffset() is None):
                raise ValueError("alternative_evidence.source_document_clock_invalid")
        if self.source_name == "SEC_EDGAR" and self.accepted_at is None:
            raise ValueError("alternative_evidence.sec_accepted_at_missing")
        _validate_temporal_fields(
            published_at=self.published_at,
            published_precision=self.published_precision,
            report_period_end=self.report_period_end,
            retrieved_at=self.retrieved_at,
            code="alternative_evidence.source_document",
        )
        if self.content_object_path != source_object_relative(self.content_digest):
            raise ValueError("alternative_evidence.source_object_path_not_content_addressed")
        return self

    @classmethod
    def of(cls, document: AcquiredEvidenceDocument, *, content_digest: str) -> Self:
        return cls(
            **document.model_dump(mode="python", exclude={"content"}),
            content_digest=content_digest,
            content_bytes=len(document.content),
            content_object_path=source_object_relative(content_digest),
        )

    def resolve(self, content: bytes) -> AcquiredEvidenceDocument:
        """The document with its bytes; the acquisition's own hash proves them."""
        return AcquiredEvidenceDocument(
            **self.model_dump(
                mode="python",
                exclude={"content_digest", "content_bytes", "content_object_path"},
            ),
            content=content,
        )


class AcquiredEvidenceSourceReferenceSet(AlternativeEvidenceContract):
    """One request's acquired documents, by reference to their retained bytes."""

    kind: Literal["AcquiredEvidenceSourceReferenceSet"] = "AcquiredEvidenceSourceReferenceSet"
    request_hash: str = Field(pattern=BLAKE3_PATTERN)
    source_snapshot_hash: str = Field(pattern=BLAKE3_PATTERN)
    documents: tuple[AcquiredEvidenceDocumentReference, ...]
    acquired_at: datetime
    source_set_hash: str = Field(pattern=BLAKE3_PATTERN)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_set(self) -> Self:
        handles = tuple(value.semantic_handle for value in self.documents)
        if len(handles) != len(set(handles)):
            raise ValueError("alternative_evidence.source_document_handle_duplicate")
        if self.acquired_at.tzinfo is None or self.acquired_at.utcoffset() is None:
            raise ValueError("alternative_evidence.source_document_set_clock_invalid")
        validate_contract_identity(self, "source_set_hash")
        return self


SOURCE_COMMIT_CATEGORY = "source-document-commits"
"""The artifact category one body's commit is sealed under."""

SOURCE_DEFERRAL_CATEGORY = "source-document-deferrals"
"""The artifact category a resource's bounded deferral is sealed under."""


class AcquiredEvidenceSourceDeferral(AlternativeEvidenceContract):
    """Seal a bounded source-resource deferral and its recheck conditions.

    One resource's bounded deferral, sealed on its own: the exact source
    identity (issuer CIK, accession, document name), the inventory metadata
    it was selected under, the reason observed, the cap it was observed
    under, how much of it was read before the transfer was abandoned, and
    when. A later request under a cap no larger than the observed one does
    not transfer the resource again -- a larger cap or an explicit accession
    scope does, once; the resource is reported deferred by this record's
    name. Rebuildable into the lookup
    with the sets and commits; it asserts nothing about the filing's
    content and is never a substitute for it.
    """

    kind: Literal["AcquiredEvidenceSourceDeferral"] = "AcquiredEvidenceSourceDeferral"
    source_name: Literal["SEC_EDGAR"] = "SEC_EDGAR"
    source_cik: str = Field(pattern=r"^[0-9]{10}$")
    accession: str = Field(min_length=18, max_length=24)
    document_name: str = Field(min_length=1, max_length=300)
    form: str = Field(min_length=1, max_length=40)
    accepted_at: datetime
    inventory_size_bytes: int | None = Field(default=None, ge=0)
    reason: Literal["OVERSIZE"] = "OVERSIZE"
    admitted_cap_bytes: int = Field(ge=1_000)
    observed_bytes: int = Field(ge=0)
    """The bytes the source declared or the transfer read before it was
    abandoned at the cap: a lower bound of the body's size, never its size."""
    observed_at: datetime
    recheck_after: datetime | None = Field(default=None, exclude_if=lambda value: value is None)
    """The time-based recheck of records sealed before W6 (2026-09-24), read
    back as sealed: under the 30-day window the filing left it before the
    recheck was due, so no request is admitted by time; absent since."""
    deferral_hash: str = Field(pattern=_HASH)

    @property
    def resource_key(self) -> tuple[str, str, str, str]:
        """Return the exact resource key retained by this deferral.

        Returns:
            Source name, CIK, accession and document name in that order.
        """
        return (self.source_name, self.source_cik, self.accession, self.document_name)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_deferral(self) -> Self:
        """Require aware deferral clocks, a later recheck when present, and canonical identity.

        Returns:
            This validated contract.

        Raises:
            ValueError: A clock is naive, recheck is not later than observation, or deferral
                identity differs.
        """
        for value in (self.accepted_at, self.observed_at, self.recheck_after):
            if value is not None and (value.tzinfo is None or value.utcoffset() is None):
                raise ValueError("alternative_evidence.source_deferral_clock_invalid")
        if self.recheck_after is not None and self.recheck_after <= self.observed_at:
            raise ValueError("alternative_evidence.source_deferral_recheck_invalid")
        validate_contract_identity(self, "deferral_hash")
        return self


class AcquiredEvidenceSourceCommit(AlternativeEvidenceContract):
    """Seal the durable commit of one acquired source body.

    One acquired body's durable commit, sealed on its own before the
    request's set exists: the reference to the retained bytes by content
    address with its provenance and resource identity, so a failure after it
    -- the next file, the next issuer, a cancellation -- discards nothing
    already obtained, and a later scope finds the body without asking the
    source again. Rebuildable into the lookup with the source sets; it
    confers no authority the bytes' own verification does not.
    """

    kind: Literal["AcquiredEvidenceSourceCommit"] = "AcquiredEvidenceSourceCommit"
    reference: AcquiredEvidenceDocumentReference
    committed_at: datetime
    commit_hash: str = Field(pattern=_HASH)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_commit(self) -> Self:
        """Require an aware durable-commit clock and canonical source-commit identity.

        Returns:
            This validated contract.

        Raises:
            ValueError: The commit clock is naive or canonical commit identity differs.
        """
        if self.committed_at.tzinfo is None or self.committed_at.utcoffset() is None:
            raise ValueError("alternative_evidence.source_commit_clock_invalid")
        validate_contract_identity(self, "commit_hash")
        return self


AcquiredEvidenceSourceSet = AcquiredEvidenceDocumentSet | AcquiredEvidenceSourceReferenceSet
"""Either durable form of a request's acquired documents."""


def parse_source_set(payload: object) -> AcquiredEvidenceSourceSet:
    """Read a source set in either supported durable form, by its own `kind`."""
    if not isinstance(payload, dict):
        raise ValueError("alternative_evidence.source_set_kind_unknown")
    kind = payload.get("kind")
    if kind == "AcquiredEvidenceSourceReferenceSet":
        return cast(
            AcquiredEvidenceSourceReferenceSet,
            AcquiredEvidenceSourceReferenceSet.model_validate(payload),
        )
    if kind == "AcquiredEvidenceDocumentSet":
        return cast(
            AcquiredEvidenceDocumentSet, AcquiredEvidenceDocumentSet.model_validate(payload)
        )
    raise ValueError("alternative_evidence.source_set_kind_unknown")


_NEGATIVE_EVENT_ITEMS = frozenset({"1.03", "2.04", "2.06", "3.01", "4.01", "4.02"})
"""Current-report items that are major negatives by their number: bankruptcy,
an acceleration trigger, a material impairment, a delisting notice, an
auditor change and non-reliance on issued statements."""


SecMaterialForm = Literal[
    "8-K",
    "8-K/A",
    "8-K12B",
    "8-K12B/A",
    "8-K12G3",
    "8-K12G3/A",
    "10-Q",
    "10-Q/A",
    "10-K",
    "10-K/A",
    "NT 10-K",
    "NT 10-K/A",
    "NT 10-Q",
    "NT 10-Q/A",
]
"""The forms the selection reads: the baselines, the current reports, those of a move to a new
number among them, and the late-filing notices (Form 12b-25), which are events beside them."""

SecUnreadForm = Literal[
    "6-K",
    "6-K/A",
    "20-F",
    "20-F/A",
    "40-F",
    "40-F/A",
    "10-KT",
    "10-KT/A",
    "10-QT",
    "10-QT/A",
]
"""A company's own reports on forms with no reading here: a foreign company's, whose 6-K has no
fixed shape, and those of a changed fiscal year. They are counted and named, never opened."""

MATERIAL_FORMS: Final = tuple(
    form
    for form in (*get_args(SecMaterialForm), *get_args(SecUnreadForm))
    if not form.endswith("/A")
)
"""The forms a filing plan selects from (`SecMaterialForm`) or names as not read here
(`SecUnreadForm`), each with its amendments."""


def current_report_items(form: str, value: object) -> tuple[str, ...]:
    """Read the modern item numbers on an official current report."""
    if form_family(form) != "8-K":
        return ()
    return tuple(
        dict.fromkeys(
            item
            for item in (part.strip() for part in str(value).split(","))
            if re.fullmatch(r"[1-9]\.[0-9]{2}", item) is not None
        )
    )


def signal_rank(form: str, items: tuple[str, ...]) -> int:
    """Rank major negatives, periodic filings, then routine current reports."""
    if form.startswith("NT ") or _NEGATIVE_EVENT_ITEMS.intersection(items):
        return 0
    return 1 if form.removesuffix("/A") in {"10-K", "10-Q"} else 2


_SEC_MATERIAL_FORMS = frozenset(get_args(SecMaterialForm))
_SEC_UNREAD_FORMS = frozenset(get_args(SecUnreadForm))


_FILER: Final = "filerCik"
"""The column a joined list has beside the SEC's own: the number each filing was made under."""


def joined_submissions(lists: Sequence[tuple[str, Mapping[str, object]]]) -> dict[str, JsonValue]:
    """One company's lists of filings as one, each filing with the number it was made under. One
    that stands on several is of the first."""
    columns: dict[str, list[Any]] = {name: [] for name in (*_REQUIRED, *_STATED, _FILER)}
    seen: set[str] = set()
    for cik, submissions in lists:
        filings = submissions.get("filings")
        recent = filings.get("recent") if isinstance(filings, Mapping) else None
        if not isinstance(recent, Mapping) or not isinstance(recent.get(_REQUIRED[0]), list):
            raise ValueError("alternative_evidence.sec_submissions_invalid")
        count = len(recent[_REQUIRED[0]])
        page = {name: recent.get(name) for name in (*_REQUIRED, *_STATED)}
        if page["reportDate"] is None:
            page["reportDate"] = [""] * count
        for name in ("items", "size"):  # one of another length states nothing, as in a single list
            stated = page[name]
            if not isinstance(stated, list) or len(stated) != count:
                page[name] = [None] * count
        page[_FILER] = [cik] * count
        try:
            rows = list(zip(*page.values(), strict=True))
        except (TypeError, ValueError) as error:
            raise ValueError("alternative_evidence.sec_submissions_invalid") from error
        for row in rows:
            if row[0] not in seen:
                for name, value in zip(page, row, strict=True):
                    columns[name].append(value)
        seen.update(row[0] for row in rows)
    return {"filings": {"recent": columns}}


class SecSubmissionFields(TypedDict):
    """Source fields shared by the child selector and the Host proof check."""

    cik: NotRequired[str]
    """The number it was made under, of a joined list."""
    accession: str
    form: SecMaterialForm
    report_date: date | None
    filed_on: date
    accepted_at: datetime
    primary_document: str
    size_bytes: int | None
    amendment_of_accession: str | None
    amendment_relation: Literal["NOT_APPLICABLE", "LINKED", "ORIGINAL_NOT_IN_RECENT_SUBMISSIONS"]
    items: tuple[str, ...]


_REQUIRED: Final = (
    "accessionNumber",
    "filingDate",
    "acceptanceDateTime",
    "form",
    "primaryDocument",
)
_STATED: Final = ("reportDate", "items", "size")
"""What a list may leave out."""


def sec_submission_fields(
    submissions: Mapping[str, object],
    *,
    evidence_as_of: datetime,
    forms: frozenset[str] = _SEC_MATERIAL_FORMS,
) -> tuple[SecSubmissionFields, ...]:
    """Project cutoff-valid SEC rows with their accession and amendment provenance."""
    filings = submissions.get("filings")
    if not isinstance(filings, Mapping):
        raise ValueError("alternative_evidence.sec_submissions_invalid")
    recent = filings.get("recent")
    if not isinstance(recent, Mapping):
        raise ValueError("alternative_evidence.sec_submissions_invalid")
    columns = {name: recent.get(name) for name in _REQUIRED}
    if any(not isinstance(value, list) for value in columns.values()):
        raise ValueError("alternative_evidence.sec_submissions_invalid")
    lengths = {len(value) for value in columns.values() if isinstance(value, list)}
    if len(lengths) != 1:
        raise ValueError("alternative_evidence.sec_submissions_invalid")
    row_count = lengths.pop() if lengths else 0
    report_dates = recent.get("reportDate")
    if report_dates is None:
        report_dates = [""] * row_count
    if not isinstance(report_dates, list) or len(report_dates) != row_count:
        raise ValueError("alternative_evidence.sec_submissions_invalid")
    # A current report's items, as the index states them; an index without the
    # column (or with another length) states none, which is not a refusal.
    item_values = recent.get("items")
    if not isinstance(item_values, list) or len(item_values) != row_count:
        item_values = [""] * row_count
    rows: list[dict[str, object]] = []
    for index in range(row_count):
        row = {name: _submissions_column(columns[name])[index] for name in _REQUIRED}
        row["reportDate"] = report_dates[index]
        accepted = _sec_acceptance_clock(str(row["acceptanceDateTime"]))
        if accepted > evidence_as_of:
            continue
        form = str(row["form"])
        if form in forms:
            row["items"] = item_values[index]
            rows.append(row)
    rows.sort(key=lambda value: _sec_acceptance_clock(str(value["acceptanceDateTime"])))
    sizes = recent.get("size")
    size_of: dict[str, int] = {}
    if isinstance(sizes, list) and len(sizes) == row_count:
        for index in range(row_count):
            value = sizes[index]
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                size_of[str(_submissions_column(columns["accessionNumber"])[index])] = value

    filers = recent.get(_FILER)
    filer_of = (
        dict(zip(_submissions_column(columns["accessionNumber"]), filers, strict=True))
        if isinstance(filers, list)
        else {}
    )
    originals: dict[tuple[str, str], str] = {}
    entries: list[SecSubmissionFields] = []
    for row in rows:
        form = str(row["form"])
        base_form = form.removesuffix("/A")
        report_date = str(row["reportDate"]).strip()
        relation_key = (base_form, report_date)
        amendment_of = originals.get(relation_key) if form.endswith("/A") else None
        accession = str(row["accessionNumber"])
        if not form.endswith("/A"):
            originals[relation_key] = accession
        entries.append(
            SecSubmissionFields(
                accession=accession,
                form=cast(SecMaterialForm, form),
                report_date=(datetime.fromisoformat(report_date).date() if report_date else None),
                filed_on=datetime.fromisoformat(str(row["filingDate"])).date(),
                accepted_at=_sec_acceptance_clock(str(row["acceptanceDateTime"])),
                primary_document=str(row["primaryDocument"]),
                size_bytes=size_of.get(accession),
                amendment_of_accession=amendment_of,
                amendment_relation=(
                    "LINKED"
                    if amendment_of is not None
                    else "ORIGINAL_NOT_IN_RECENT_SUBMISSIONS"
                    if form.endswith("/A")
                    else "NOT_APPLICABLE"
                ),
                items=current_report_items(form, row["items"]),
            )
        )
        if filer_of:
            entries[-1]["cik"] = str(filer_of[accession])
    return tuple(entries)


def _sec_acceptance_clock(value: str) -> datetime:
    normalized = value.rstrip("Z")
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _submissions_column(value: object) -> list[object]:
    """Read a submissions column already admitted as an array."""
    if not isinstance(value, list):
        raise ValueError("alternative_evidence.sec_submissions_invalid")
    return value


class SecCompanyFactFields(TypedDict):
    """The observed fields that a compact Companyfacts result must name."""

    concept: str
    unit: str
    value: float
    period_end: str
    filed_on: str
    form: str
    accession: str


def companyfact_witnesses(payload: Mapping[str, object]) -> tuple[SecCompanyFactFields, ...]:
    """Name the eligible newest row for each supported concept, in contract order."""
    raw_facts = payload.get("facts")
    if not isinstance(raw_facts, Mapping):
        raise ValueError("alternative_evidence.companyfacts_payload_invalid")
    us_gaap = raw_facts.get("us-gaap")
    if not isinstance(us_gaap, Mapping):
        return ()
    allowed = (
        "Assets",
        "Liabilities",
        "Revenues",
        "NetIncomeLoss",
        "CashAndCashEquivalentsAtCarryingValue",
    )
    points: list[SecCompanyFactFields] = []
    for concept in allowed:
        value = us_gaap.get(concept)
        if not isinstance(value, Mapping):
            continue
        units = value.get("units")
        if not isinstance(units, Mapping):
            continue
        newest: SecCompanyFactFields | None = None
        for unit, records in units.items():
            if not isinstance(records, list):
                continue
            for record in records:
                point = _companyfact_fields(concept, unit, record)
                if point is not None and (
                    newest is None
                    or (point["filed_on"], point["period_end"])
                    > (newest["filed_on"], newest["period_end"])
                ):
                    newest = point
        if newest is not None:
            points.append(newest)
    return tuple(points)


def _companyfact_fields(concept: str, unit: object, record: object) -> SecCompanyFactFields | None:
    """Interpret one eligible periodic fact. A malformed row supplies no observation."""
    if not isinstance(record, Mapping) or record.get("form") not in {"10-K", "10-Q"}:
        return None
    try:
        fields = SecCompanyFactFields(
            concept=concept,
            unit=str(unit),
            value=float(record["val"]),
            period_end=str(record["end"]),
            filed_on=str(record["filed"]),
            form=str(record["form"]),
            accession=str(record["accn"]),
        )
    except (KeyError, TypeError, ValueError):
        return None
    if (
        1 <= len(fields["unit"]) <= 20
        and len(fields["period_end"]) == len(fields["filed_on"]) == 10
        and 18 <= len(fields["accession"]) <= 24
    ):
        return fields
    return None


class SecFilingInventoryEntry(AlternativeEvidenceContract):
    """One cutoff-valid material filing from the official submissions endpoint."""

    entity_id: str = Field(min_length=1, max_length=32)
    cik: str = Field(pattern=r"^[0-9]{10}$")
    accession: str = Field(min_length=18, max_length=24)
    form: SecMaterialForm
    report_date: date | None = None
    filed_on: date
    accepted_at: datetime
    primary_document: str = Field(min_length=1, max_length=300)
    size_bytes: int | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    """The official inventory's stated size of the filing, when it states one:
    a capacity estimate before any body is fetched, never proof of the bytes."""
    amendment_of_accession: str | None = Field(default=None, min_length=18, max_length=24)
    amendment_relation: Literal["NOT_APPLICABLE", "LINKED", "ORIGINAL_NOT_IN_RECENT_SUBMISSIONS"]
    items: tuple[str, ...] = Field(default=(), max_length=16, exclude_if=lambda value: value == ())
    """A current report's item numbers as the official index states them (`2.02`,
    `9.01`); empty for every other form, and kept out of the sealed form when
    empty, so a plan sealed before items were recorded reads back as sealed."""

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_entry(self) -> Self:
        """Validate aware acceptance, 8-K item labels and accession amendment status.

        Returns:
            This validated contract.

        Raises:
            ValueError: The acceptance clock, item labels or amendment/parent status is invalid.
        """
        if self.accepted_at.tzinfo is None or self.accepted_at.utcoffset() is None:
            raise ValueError("alternative_evidence.inventory_clock_invalid")
        if self.items and (
            form_family(self.form) != "8-K"
            or any(re.fullmatch(r"[1-9]\.[0-9]{2}", item) is None for item in self.items)
        ):
            raise ValueError("alternative_evidence.inventory_items_invalid")
        is_amendment = self.form.endswith("/A")
        expected = (
            "LINKED"
            if is_amendment and self.amendment_of_accession is not None
            else "ORIGINAL_NOT_IN_RECENT_SUBMISSIONS"
            if is_amendment
            else "NOT_APPLICABLE"
        )
        if self.amendment_relation != expected:
            raise ValueError("alternative_evidence.inventory_amendment_binding_invalid")
        return self

    @property
    def signal_rank(self) -> int:
        """Rank filing signals for material negative evidence.

        0 for a filing that carries a major negative by its form or its item
        number -- a late-filing notice, a current report with a negative item --
        1 for a periodic report (10-K, 10-Q and their amendments), and 2 for every
        other current report.
        """
        return signal_rank(self.form, self.items)


def archive(cik: str, accession: str, name: str) -> str:
    """A filing's document at the SEC."""
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{name}"


class SecUnreadFiling(AlternativeEvidenceContract):
    """A report the company filed on a form with no reading here, as its index names it."""

    accession: str = Field(min_length=18, max_length=24)
    cik: str = Field(pattern=r"^[0-9]{10}$")
    form: SecUnreadForm
    filed_on: date
    accepted_at: datetime
    primary_document: str = Field(min_length=1, max_length=300)

    @property
    def address(self) -> str:
        """Where the SEC shows it."""
        return archive(self.cik, self.accession, self.primary_document)


class SecUnreadReports(AlternativeEvidenceContract):
    """What a company filed in the window on forms with no reading here: how many reports, and the
    newest of them."""

    entity_id: str = Field(min_length=1, max_length=32)
    window_days: int = Field(ge=1)
    count: int = Field(ge=1)
    newest: SecUnreadFiling

    @property
    def told(self) -> str:
        """The reports in words, the newest with its day and its address."""
        words: str = message_entries()["alternative_evidence.unread_reports"]["words"]["en"]
        return words.format(
            days=self.window_days,
            count=self.count,
            form=self.newest.form,
            day=self.newest.filed_on,
            link=self.newest.address,
        )


def unread_filings(
    submissions: Mapping[str, object], *, cik: str, evidence_as_of: datetime, since: datetime
) -> tuple[SecUnreadFiling, ...]:
    """The company's reports accepted from `since` on forms with no reading here, newest first."""
    rows = sec_submission_fields(
        submissions, evidence_as_of=evidence_as_of, forms=_SEC_UNREAD_FORMS
    )
    return tuple(
        SecUnreadFiling(
            accession=row["accession"],
            cik=row.get("cik", cik),
            form=cast(SecUnreadForm, row["form"]),
            filed_on=row["filed_on"],
            accepted_at=row["accepted_at"],
            primary_document=row["primary_document"],
        )
        for row in reversed(rows)
        if row["accepted_at"] >= since
    )


class SecFilingSelectionDeferral(BaseModel):  # type: ignore[misc]
    """One discovered filing this plan did not select, with the reason it names."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    accession: str = Field(min_length=18, max_length=24)
    form: SecMaterialForm
    accepted_at: datetime
    reason: Literal[
        "BEYOND_CAPACITY",
        "BEYOND_UNIT_CAPACITY",
        "OUTSIDE_EVENT_WINDOW",
        "SUPERSEDED_BASELINE",
        "OUTSIDE_ACCESSION_SCOPE",
        "READ_EARLIER",
    ]
    """`BEYOND_CAPACITY`: beyond the issuer's own selection capacity (the
    policy budget); `BEYOND_UNIT_CAPACITY`: selected by the issuer's own
    plan and deferred because the unit's selections together exceed the
    admitted document set -- a packing outcome, named as such (2026-09-22),
    never the issuer's plan silently cut; `READ_EARLIER`: in the window and
    read by an earlier current analysis, whose findings carry."""


class SecFilingSelectionDraft(AlternativeEvidenceContract):
    """What one issuer's cutoff-valid SEC inventory holds and what will be fetched.

    Planned before any filing is acquired: the filings accepted inside the
    window -- major negatives first, then periodic reports, then the other
    current reports, each newest first -- as far as the capacity reaches.
    (Plans sealed under the retired 90-day policy took the latest 10-K and 10-Q
    families first as required baselines, and read as sealed.) The capacity is the smaller of
    the policy's per-issuer budget and the admitted document set's share for
    this request's issuers, so nothing is fetched that canonicalization would
    reject for capacity. Every discovered filing is either selected or listed
    as deferred with its reason; superseded baselines and events outside the
    window are counted. A capacity that cannot hold the required baselines is
    refused by name at planning, never met by dropping a baseline.

    Under an accession scope -- named originals to re-acquire, as for a
    historical repair -- the plan selects exactly the scoped accessions the
    issuer's own official submissions index holds under the cutoff, in their
    accepted order, defers every other discovered filing as outside the
    scope, and names a scoped accession the index does not hold: ownership,
    form and primary document come from the index, never from the accession
    prefix.
    """

    kind: Literal["SecFilingSelectionPlan"] = "SecFilingSelectionPlan"
    entity_id: str = Field(min_length=1, max_length=32)
    cik: str = Field(pattern=r"^[0-9]{10}$")
    former_ciks: tuple[str, ...] = Field(default=(), exclude_if=lambda value: value == ())
    """The earlier SEC numbers whose filings were read with those of `cik`: the issuer moved to a
    new one inside the window. Absent from the identity when it did not."""
    evidence_as_of: datetime
    accession_scope: tuple[str, ...] = Field(
        default=(), max_length=4, exclude_if=lambda value: value == ()
    )
    """Absent from the identity when the plan is the selector's own, so plans
    sealed before scopes existed keep their hashes."""
    event_window_days: int = Field(ge=1)
    policy_budget: int = Field(ge=1)
    """The source policy's `maximum_documents_per_issuer`."""
    unit_capacity: int = Field(ge=1)
    """The admitted document set's capacity this issuer's plan is bounded by.
    Since 2026-09-22 the whole set (`ADMITTED_DOCUMENT_CAPACITY`): an
    issuer's selection is its own, and the unit's issuers share the set by
    their selections, never by division (`apply_unit_capacity`); plans
    sealed before then carry the share `24 // issuers` they were planned
    under and read as sealed."""
    capacity: int = Field(ge=1)
    discovered_count: int = Field(ge=0)
    required: tuple[SecFilingInventoryEntry, ...] = Field(max_length=4)
    events: tuple[SecFilingInventoryEntry, ...]
    deferred: tuple[SecFilingSelectionDeferral, ...]
    superseded_baseline_count: int = Field(ge=0)
    outside_window_event_count: int = Field(ge=0)
    limitations: tuple[str, ...]
    unread: tuple[SecUnreadFiling, ...] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    """The company's reports in the window on forms with no reading here, newest first; none of
    them is in the counts above. None, and absent from the identity, where they were not counted:
    in a plan of named accessions, or one sealed before they were."""

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_plan(self) -> Self:
        """Validate capacity, inventory accounting and accession scope.

        Returns:
            This validated contract.

        Raises:
            ValueError: Clock, capacity, accession/resource scope, discovery accounting disagrees.
        """
        if self.evidence_as_of.tzinfo is None or self.evidence_as_of.utcoffset() is None:
            raise ValueError("alternative_evidence.selection_plan_clock_invalid")
        if self.capacity != min(self.policy_budget, self.unit_capacity):
            raise ValueError("alternative_evidence.selection_plan_capacity_invalid")
        if len(self.required) + len(self.events) > self.capacity:
            raise ValueError("alternative_evidence.selection_plan_over_capacity")
        accessions = [value.accession for value in (*self.required, *self.events)]
        accessions.extend(value.accession for value in self.deferred)
        if len(accessions) != len(set(accessions)):
            raise ValueError("alternative_evidence.selection_plan_accession_duplicate")
        accounted = len(accessions) + self.superseded_baseline_count
        accounted += self.outside_window_event_count
        if accounted != self.discovered_count:
            raise ValueError("alternative_evidence.selection_plan_accounting_invalid")
        if any(
            value.entity_id != self.entity_id or value.cik not in self.ciks
            for value in (*self.required, *self.events)
        ) or any(value.cik not in self.ciks for value in self.unread or ()):
            raise ValueError("alternative_evidence.selection_plan_issuer_invalid")
        if self.accession_scope:
            if len(set(self.accession_scope)) != len(self.accession_scope):
                raise ValueError("alternative_evidence.selection_plan_scope_duplicate")
            if self.events or any(
                value.accession not in self.accession_scope for value in self.required
            ):
                raise ValueError("alternative_evidence.selection_plan_outside_scope")
        return self

    @property
    def ciks(self) -> tuple[str, ...]:
        """The SEC numbers whose lists it was planned from, the issuer's present one first."""
        return (self.cik, *self.former_ciks)

    @property
    def selected(self) -> tuple[SecFilingInventoryEntry, ...]:
        """Return selected filings in their declared acquisition order.

        The accessions to fetch, in acquisition order: baselines oldest first,
        then the events newest first.
        """
        return (*self.required, *self.events)

    @property
    def nothing_to_read(self) -> bool:
        """The issuer's own plan selected and deferred no filing of the window, so there is no
        source to hold and the issuer never counts against a coverage floor. A plan scoped to
        named accessions reads those, not the window, so it never says so.
        """
        return not self.accession_scope and not self.selected and not self.deferred

    @property
    def nothing_filed(self) -> bool:
        """Nothing accepted in the window, on any form of a company's own reports: the quiet
        holding names NOTHING_FILED. A plan that did not count them all never says so."""
        return self.nothing_to_read and self.unread == ()

    @property
    def unread_reports(self) -> SecUnreadReports | None:
        """What the company filed in the window on forms with no reading here; None for none."""
        if not self.unread:
            return None
        return SecUnreadReports(
            entity_id=self.entity_id,
            window_days=self.event_window_days,
            count=len(self.unread),
            newest=self.unread[0],
        )


class SecFilingSelectionPlan(SecFilingSelectionDraft):
    """The Host's sealed filing plan, with the existing durable identity."""

    plan_hash: str = Field(pattern=_HASH)

    def validate_plan(self) -> Self:
        """Validate the plan's fields and its durable identity."""
        super().validate_plan()
        validate_contract_identity(self, "plan_hash")
        return self


def inventory_read_key(
    *,
    entity_id: str,
    evidence_as_of: datetime,
    event_window_days: int,
    policy_budget: int,
    unit_capacity: int,
    unread_counted: bool = True,
) -> str:
    """Derive the issuer/cutoff/policy identity answered by an inventory read.

    What an inventory read answers, as its identity: one issuer at one cutoff
    under one window, budget and capacity -- never what the index held. A read that did not count
    the reports on forms with no reading here answers less, so it stands under a key of its own:
    it reads back, and the index is asked again.
    """
    return str(
        canonical_hash(
            {
                **({"unread_counted": True} if unread_counted else {}),
                "kind": "SecFilingInventoryRead",
                "entity_id": entity_id,
                "evidence_as_of": evidence_as_of.isoformat(),
                "event_window_days": event_window_days,
                "policy_budget": policy_budget,
                "unit_capacity": unit_capacity,
            }
        )
    )


class SecFilingInventoryRead(AlternativeEvidenceContract):
    """One issuer's filing index, read at a cutoff before its unit is packed.

    The plan it holds is the issuer's own selection under the window and the
    budget: the packing counts it (an empty plan is an issuer that filed
    nothing in the window), and the unit's acquisition takes it, so the index
    is read once per cutoff and what was packed is what is fetched. Found by
    what it answers (`inventory_read_key`), not by what the index held.
    A plan carried from an earlier cutoff says when the index itself was read.
    """

    kind: Literal["SecFilingInventoryRead"] = "SecFilingInventoryRead"
    plan: SecFilingSelectionPlan
    carried_from: datetime | None = Field(default=None, exclude_if=lambda v: v is None)
    read_hash: str = Field(pattern=_HASH)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_read(self) -> Self:
        """Require a pure inventory read to use its exact issuer/cutoff/policy key as identity.

        A read that names reports with no reading here may stand under the key of one that did
        not count them, where an earlier version kept every read: it reads back, and no reader
        reuses it, since they ask by the key of a read that counted.

        Returns:
            This validated contract.

        Raises:
            ValueError: The read contains accession selections or its inventory key/hash differs.
        """
        plan = self.plan
        expected = {
            inventory_read_key(
                entity_id=plan.entity_id,
                evidence_as_of=plan.evidence_as_of,
                event_window_days=plan.event_window_days,
                policy_budget=plan.policy_budget,
                unit_capacity=plan.unit_capacity,
                unread_counted=counted,
            )
            for counted in {plan.unread is not None, plan.unread == ()}
        }
        if plan.accession_scope or plan.required or self.read_hash not in expected:
            raise ValueError("alternative_evidence.inventory_read_invalid")
        return self

    @property
    def nothing_filed(self) -> bool:
        """Nothing accepted in the window: its plan's own `nothing_filed`."""
        return self.plan.nothing_filed

    @property
    def index_read_at(self) -> datetime:
        """The cutoff the issuer's index itself was last read at, however often its plan was
        carried since."""
        return self.carried_from or self.plan.evidence_as_of

    @property
    def told_before_count(self) -> str:
        """In words, what a read kept before every form was counted says of the reports with no
        reading here: those it names, else that they were not counted, with its day."""
        reports = self.plan.unread_reports
        return index_before_count(self.index_read_at) if reports is None else reports.told


def index_before_count(read_at: datetime) -> str:
    """In words, what an index read before every form was counted leaves unknown, and its day."""
    words: str = message_entries()["alternative_evidence.index_before_count"]["words"]["en"]
    return words.format(day=read_at.date())


__all__ = [
    "MATERIAL_FORMS",
    "MAXIMUM_SOURCE_DOCUMENT_BYTES",
    "SOURCE_COMMIT_CATEGORY",
    "SOURCE_DEFERRAL_CATEGORY",
    "AcquiredEvidenceDocument",
    "AcquiredEvidenceDocumentSet",
    "AcquiredEvidenceSourceCommit",
    "AcquiredEvidenceSourceDeferral",
    "PublishedPrecision",
    "SecFilingInventoryEntry",
    "SecFilingInventoryRead",
    "SecFilingSelectionDeferral",
    "SecFilingSelectionPlan",
    "SecUnreadFiling",
    "SecUnreadForm",
    "SecUnreadReports",
    "archive",
    "index_before_count",
    "inventory_read_key",
    "unread_filings",
]
