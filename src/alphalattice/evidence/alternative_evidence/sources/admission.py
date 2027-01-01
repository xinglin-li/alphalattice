"""The official SEC source, admitted for live acquisitions only by explicit consent.

Offline is the default: without the operator's consent nothing is composed, and with it the
official client still needs the workspace's network access and the product's SEC contact. A denied
transport keeps a consented but offline process from presenting local holdings as fresh, and a
durable campaign's ledger lives beside the Evidence artifact store.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from importlib import resources
from pathlib import Path
from typing import Any, Literal, TypedDict

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.persistence import replace_with_retry
from alphalattice.control.workspace_runtime.network_access import (
    NetworkAccess,
    network_access,
    set_network_access,
)
from alphalattice.evidence.alternative_evidence.contracts import (
    DEFAULT_SOURCE_DOCUMENT_BYTES,
    AlternativeEvidenceAdmission,
    AlternativeEvidenceRequest,
    AlternativeEvidenceSourcePolicy,
    seal_contract,
)
from alphalattice.evidence.alternative_evidence.sources.campaign import (
    CAMPAIGN_LEDGER_ROOT,
    SecCampaignDeclaration,
    SecCampaignLedger,
    require_campaign_id,
)
from alphalattice.evidence.alternative_evidence.sources.sec_edgar import (
    HttpxSecOfficialTransport,
    SecEdgarSource,
    SecObservationReader,
    SecOfficialResponse,
    SecOfficialTransport,
)
from alphalattice.kernel.config import current as process_config
from alphalattice.kernel.egress import EgressRefusal
from alphalattice.kernel.identity import blake3_hex

SEC_USER_AGENT_VARIABLE = "SEC_USER_AGENT"
SEC_CONTACT = "sec-contact.json"
"""The product's own SEC contact, shipped with it: the organization and the dedicated address it
maintains, and its request rate, well below the SEC's fair-access limit."""


def _sec_contact() -> dict[str, Any]:
    try:
        text = resources.files(__package__).joinpath(SEC_CONTACT).read_text(encoding="utf-8")
    except FileNotFoundError:  # a build without its contact: refused as its configuration
        return {}
    contact = json.loads(text)
    return contact if isinstance(contact, dict) else {}


def sec_user_agent(environment: Mapping[str, str] | None = None) -> str | None:
    """The User-Agent the product names itself by to the SEC, or None when this build has none.

    The product's contact (`SEC_CONTACT`) unless an operator's `SEC_USER_AGENT` names another
    address. A build with neither has a configuration gap for its maintainer; the person is
    never asked for a name or an address.
    """
    override = (
        (process_config().public if environment is None else environment)
        .get(SEC_USER_AGENT_VARIABLE, "")
        .strip()
    )
    if "@" in override:
        return override
    contact = _sec_contact()
    organization = str(contact.get("organization") or "").strip()
    email = str(contact.get("email") or "").strip()
    return f"{organization} {email}" if organization and "@" in email else None


def sec_request_rate() -> float:
    """The product's SEC request rate, requests per second."""
    return float(_sec_contact().get("requests_per_second") or 1.0)


_TRIAL_DOCUMENT_LIMIT: ContextVar[tuple[SecEdgarSource, int] | None] = ContextVar(
    "trial_sec_document_limit", default=None
)


class TrialSecEdgarSource(SecEdgarSource):
    """The admitted source with a further limit held for one trial Task."""

    def documents_per_issuer(self, request: AlternativeEvidenceRequest) -> int:
        """Return the admitted ceiling reduced by this source's held trial limit."""
        admitted = super().documents_per_issuer(request)
        held = _TRIAL_DOCUMENT_LIMIT.get()
        return min(admitted, held[1]) if held is not None and held[0] is self else admitted


@contextmanager
def trial_document_limit(source: SecEdgarSource, limit: object) -> Iterator[None]:
    """Hold a sealed limit through SEC planning and body acquisition."""
    if not isinstance(source, TrialSecEdgarSource) or type(limit) is not int or limit < 1:
        raise ValueError("alternative_evidence.source_material_unbound")
    token = _TRIAL_DOCUMENT_LIMIT.set((source, limit))
    try:
        yield
    finally:
        _TRIAL_DOCUMENT_LIMIT.reset(token)


CONSENT = Path("runtime") / "evidence-source-consent.json"
"""The person's consent to official SEC acquisition in a workspace, and the budget it admits."""


@dataclass(frozen=True, slots=True)
class EvidenceSourceConsent:
    """What official SEC acquisition may take: per issuer, in documents and in bytes overall.

    `actor` is `HUMAN`, the delegation a first use's agent acted under, or `DEFAULT` when no
    consent was recorded (the product's default budget, which a delegation may grant).
    """

    documents_per_issuer: int = 3
    total_documents: int = 600
    total_bytes: int = 3_000_000_000
    actor: str = "DEFAULT"
    granted_at: str | None = None

    def __post_init__(self) -> None:
        """Refuse a budget the source policy or the totals cannot hold."""
        counts = (self.documents_per_issuer, self.total_documents, self.total_bytes)
        if any(type(value) is not int for value in counts) or not isinstance(self.actor, str):
            raise ValueError("evidence_review.consent_budget_invalid")
        AlternativeEvidenceSourcePolicy(maximum_documents_per_issuer=self.documents_per_issuer)
        if self.total_documents < self.documents_per_issuer or self.total_bytes < 1:
            raise ValueError("evidence_review.consent_budget_invalid")

    def within(self, budget: EvidenceSourceConsent) -> bool:
        """Whether this consent asks for no more than `budget`, in every bound."""
        return (
            self.documents_per_issuer <= budget.documents_per_issuer
            and self.total_documents <= budget.total_documents
            and self.total_bytes <= budget.total_bytes
        )

    def matches_person_budget(
        self,
        per_issuer: int | None,
        total_documents: int | None,
        total_bytes: int | None,
    ) -> bool:
        """Whether the person's recorded budget matches every amount the request names."""
        return (
            self.actor == "HUMAN"
            and self.documents_per_issuer == per_issuer
            and total_documents in (None, self.total_documents)
            and total_bytes in (None, self.total_bytes)
        )

    @property
    def campaign_id(self) -> str:
        """The durable campaign this consent's totals are spent from, one per budget.

        A grant repeated at the same budget spends what the last one left.
        """
        digest: str = canonical_hash(
            [self.documents_per_issuer, self.total_documents, self.total_bytes]
        )
        return "consent-" + blake3_hex(digest)[:16]

    def body(self) -> dict[str, object]:
        """The consent as its owner answers it."""
        return {
            "documents_per_issuer": self.documents_per_issuer,
            "total_documents": self.total_documents,
            "total_bytes": self.total_bytes,
            "actor": self.actor,
            "granted_at": self.granted_at,
        }


DEFAULT_SOURCE_CONSENT = EvidenceSourceConsent()
"""The default budget: at most three documents per issuer, within the product's totals."""


def evidence_source_consent(workspace: Path | None) -> EvidenceSourceConsent:
    """The workspace's recorded consent; the default budget when none is recorded.

    A record that does not read as a consent grants nothing and says so (`UNREADABLE`).
    """
    if workspace is None:
        return DEFAULT_SOURCE_CONSENT
    try:
        value = json.loads((workspace / CONSENT).read_text(encoding="utf-8"))
        return EvidenceSourceConsent(**{k: value[k] for k in DEFAULT_SOURCE_CONSENT.body()})
    except FileNotFoundError:
        return DEFAULT_SOURCE_CONSENT
    except (OSError, ValueError, KeyError, TypeError):
        return replace(DEFAULT_SOURCE_CONSENT, actor="UNREADABLE")


def record_evidence_source_consent(
    workspace: Path, consent: EvidenceSourceConsent
) -> EvidenceSourceConsent:
    """Write the workspace's consent atomically and answer it."""
    target = workspace / CONSENT
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_name(f"{target.name}.partial")
    staged.write_text(json.dumps(consent.body(), sort_keys=True), encoding="utf-8")
    replace_with_retry(staged, target)
    return consent


def seal_live_setup_admission(
    request_hash: str, admitted_at: datetime
) -> AlternativeEvidenceAdmission:
    """Seal a setup admission after its explicit network permission checks.

    Args:
        request_hash: The admitted acquisition request.
        admitted_at: The setup's admission clock.

    Returns:
        Live official-source admission without model-review authority.
    """
    return seal_contract(
        AlternativeEvidenceAdmission,
        "admission_hash",
        request_hash=request_hash,
        network_consent=True,
        admit_live_official=True,
        admit_model_review=False,
        admitted_at=admitted_at,
    )


class _Declared(TypedDict, total=False):
    """What the operator declared for an admission, stated on it whatever it admits."""

    maximum_document_bytes: int | None
    maximum_documents_per_issuer: int
    acquisition_window_seconds: int | None
    campaign_budget: Mapping[str, int] | None
    campaign: Mapping[str, object] | None
    campaign_ledger: SecCampaignLedger | None


class DeniedSecOfficialTransport:
    """The official source with the network denied.

    The admission's own transport, not the acquisition owner's: every request is refused by
    name before anything leaves the process, and counted. What the workspace already holds
    reads back under the live policy; a source check fails by this name, so nothing local is
    presented as fresh.
    """

    def __init__(self) -> None:
        """Start with no request refused."""
        self.refused: list[str] = []

    def get(self, url: str, *, maximum_bytes: int) -> SecOfficialResponse:
        """Refuse a request by name, and count it.

        Args:
            url: The official URL asked for.
            maximum_bytes: The cap the request carried.

        Raises:
            ValueError: Always, as `alternative_evidence.network_disabled`.
        """
        self.refused.append(url)
        raise ValueError("alternative_evidence.network_disabled")

    def close(self) -> None:
        """Close nothing: no connection was opened."""
        return None


class HeldOfficialTransport(HttpxSecOfficialTransport):
    """The official client as a running Task holds it, at the product's request rate.

    Each request reads the workspace's network control before it is accounted for and again as it
    leaves, after any wait for its turn or for a retry, so the person's stop reaches the Task
    before its next request, not only the next admission.
    """

    def __init__(self, admitted: Callable[[], bool], **client: Any) -> None:
        """Hold the client, at the product's rate (`sec_request_rate`), and the control's reader."""
        client = {"requests_per_second": sec_request_rate(), "admitted": admitted, **client}
        super().__init__(**client)
        self._admitted = admitted

    def get(self, url: str, *, maximum_bytes: int) -> SecOfficialResponse:
        """Refuse by name once the control is closed (`alternative_evidence.network_disabled`)."""
        if not self._admitted():
            raise ValueError("alternative_evidence.network_disabled")
        try:
            return super().get(url, maximum_bytes=maximum_bytes)
        except EgressRefusal as refused:
            if refused.failure_code != "egress.network_disabled":
                raise
            raise ValueError("alternative_evidence.network_disabled") from refused


@dataclass(frozen=True, slots=True)
class OfficialSourceAdmission:
    """An official SEC source admitted for this process's live acquisitions.

    `source` is the maintained acquisition owner over the transport this
    admission composed: the official HTTP client only when the operator
    consented and the environment allows the network, or a transport the
    caller injected (recorded or controlled responses, for a rehearsal or a
    test) -- named as such by `transport_origin`. `refusal_code` says why no
    source was admitted; the workspace then stays on its recorded package.
    """

    source: SecEdgarSource | None
    network_consent: bool
    transport_origin: Literal["OFFICIAL_HTTP", "INJECTED", "DENIED", "NONE"]
    refusal_code: str | None = None
    """Why no official client was composed. Set with `transport_origin`
    `DENIED` too: consent was given but the environment keeps the network
    disabled, so the live branch is composed over a transport that refuses
    every request by name -- what the workspace holds reads back, nothing
    outbound happens, and a source check is refused as `network_disabled`
    rather than answered from stale local inventory."""
    network_access: NetworkAccess | None = None
    """The effective permission read when a real source was composed; absent for
    an injected transport. Runtime admission data, never a source binding."""
    maximum_document_bytes: int | None = None
    """The per-document cap the operator declared for this source, when one
    was declared; the recorded policy's cap otherwise. Stated at admission,
    before any request, never raised after a refusal."""
    maximum_documents_per_issuer: int = DEFAULT_SOURCE_CONSENT.documents_per_issuer
    """The documents per issuer the workspace's consent admits (`evidence_source_consent`);
    every request under this source seals it, and the rest of an issuer's filings are deferred
    by name."""
    acquisition_window_seconds: int | None = None
    """The acquisition window the operator declared for this source's
    requests, when one was declared -- the deadline every request under it
    carries from its cutoff; the recorded policy's window otherwise. An
    operational choice of the admission, not a change to the policy's
    default."""
    campaign_budget: Mapping[str, int] | None = None
    """The campaign's hard limits the transport and source enforce before
    each request, as declared: `attempts`, `response_bytes`, `body_resources`."""
    campaign: Mapping[str, object] | None = None
    """The durable campaign this admission spends, when one was named and an
    official client was composed: its id, whether it was resumed, what it
    has consumed and what remains (`SecCampaignLedger.summary`)."""
    campaign_ledger: SecCampaignLedger | None = None
    """The ledger itself, which the transport and the source spend: read
    for the campaign's balance at any later moment, never written here."""

    @property
    def admitted(self) -> bool:
        """Whether a source was composed."""
        return self.source is not None


def admit_official_source(
    *,
    network_consent: bool,
    environment: Mapping[str, str] | None = None,
    transport: SecOfficialTransport | None = None,
    maximum_document_bytes: int | None = None,
    acquisition_window_seconds: int | None = None,
    maximum_total_attempts: int | None = None,
    maximum_total_response_bytes: int | None = None,
    maximum_body_resources: int | None = None,
    campaign_id: str | None = None,
    workspace_root: Path | None = None,
    now: datetime | None = None,
    clock: Callable[[], datetime] | None = None,
    read_observations: SecObservationReader | None = None,
    tryout: bool = False,
) -> OfficialSourceAdmission:
    """Compose the official source, or say by name why not.

    Offline is the default: without the operator's explicit consent nothing is composed; with it,
    the official client needs network access (the workspace's network control, `network_access`: the
    operator's `ALPHALATTICE_NETWORK_DISABLED=1` keeps the process offline whatever the workspace
    says) and the product's SEC contact (`sec_user_agent`). With consent and the network still
    disabled the live branch is composed over a denied transport (`DENIED`): the workspace's live
    preparations read back, no request leaves the process, and a source check is refused by name. An
    injected transport is admitted under the consent alone -- it is the caller's controlled
    responses, not the network -- and is recorded as injected. A declared per-document cap is
    validated by the source policy contract, which admits nothing above its maximum. A declared
    acquisition window and campaign budget (total attempts, total decoded bytes, distinct body
    resources) are the admission's operational choices, enforced by the transport and the source
    before each request. A `campaign_id` names a durable campaign under the workspace
    (`campaign_ledger_path`): the first admission writes its totals -- every budget bound and the
    document cap are then required -- and a later admission with the same id and totals resumes it
    with only what remains; the same id with other totals is refused as another campaign, and a
    campaign needs the official client (an injected transport spends none of it). A workspace's
    network control is read on `clock`, the Host's, at admission and again before every request:
    a delegation's end is the Host's instant, and no request leaves after it. A caller without a
    clock reads it at `now` alone.
    """
    if maximum_document_bytes is not None:
        AlternativeEvidenceSourcePolicy(maximum_document_bytes=maximum_document_bytes)
    if acquisition_window_seconds is not None and acquisition_window_seconds < 1:
        raise ValueError("evidence_review.acquisition_window_invalid")
    budget = {
        key: value
        for key, value in (
            ("attempts", maximum_total_attempts),
            ("response_bytes", maximum_total_response_bytes),
            ("body_resources", maximum_body_resources),
        )
        if value is not None
    }
    if any(value < 1 for value in budget.values()):
        raise ValueError("evidence_review.campaign_budget_invalid")
    # The workspace's consent bounds every declared total, and fills those not declared.
    consent = evidence_source_consent(workspace_root)
    for key, bound in (
        ("body_resources", consent.total_documents),
        ("response_bytes", consent.total_bytes),
    ):
        if budget.get(key, 0) > bound:
            raise ValueError("evidence_review.budget_exceeds_consent")
        budget.setdefault(key, bound)
    maximum_body_resources = budget["body_resources"]
    maximum_total_response_bytes = budget["response_bytes"]
    declared: _Declared = {
        "maximum_document_bytes": maximum_document_bytes,
        "maximum_documents_per_issuer": consent.documents_per_issuer,
        "acquisition_window_seconds": acquisition_window_seconds,
        "campaign_budget": budget or None,
    }
    declaration: SecCampaignDeclaration | None = None
    if campaign_id is not None:
        if workspace_root is None or len(budget) != 3 or maximum_document_bytes is None:
            raise ValueError("evidence_review.campaign_declaration_incomplete")
        if transport is not None:
            raise ValueError("evidence_review.campaign_requires_official_transport")
        declaration = SecCampaignDeclaration(
            campaign_id=campaign_id,
            maximum_total_attempts=budget["attempts"],
            maximum_total_response_bytes=budget["response_bytes"],
            maximum_body_resources=budget["body_resources"],
            maximum_document_bytes=maximum_document_bytes,
        )
    if not network_consent:
        return OfficialSourceAdmission(
            source=None,
            network_consent=False,
            transport_origin="NONE",
            refusal_code="evidence_review.explicit_sec_network_consent_required",
            **declared,
        )
    source_type = TrialSecEdgarSource if tryout else SecEdgarSource
    if transport is not None:
        return OfficialSourceAdmission(
            source=source_type(
                transport,
                maximum_body_resources=maximum_body_resources,
                maximum_documents_per_issuer=consent.documents_per_issuer,
                read_observations=read_observations,
                workspace=str(workspace_root) if workspace_root is not None else "",
            ),
            network_consent=True,
            transport_origin="INJECTED",
            **declared,
        )
    values = dict(process_config().public if environment is None else environment)

    # The workspace's typed network control decides, the operator's offline switch first.
    def control() -> NetworkAccess:
        return network_access(workspace_root, values, now=now if clock is None else clock())

    access = control()
    if not access.allowed:
        return OfficialSourceAdmission(
            source=source_type(
                DeniedSecOfficialTransport(),
                maximum_body_resources=maximum_body_resources,
                maximum_documents_per_issuer=consent.documents_per_issuer,
                read_observations=read_observations,
                workspace=str(workspace_root) if workspace_root is not None else "",
            ),
            network_consent=True,
            transport_origin="DENIED",
            refusal_code="evidence_review.network_disabled",
            network_access=access,
            **declared,
        )
    user_agent = sec_user_agent(values)
    if user_agent is None:
        return OfficialSourceAdmission(
            source=None,
            network_consent=True,
            transport_origin="NONE",
            refusal_code="evidence_review.sec_contact_not_configured",
            **declared,
        )
    ledger: SecCampaignLedger | None = None
    if declaration is not None and workspace_root is not None:
        ledger = SecCampaignLedger.open(
            campaign_ledger_path(workspace_root, declaration.campaign_id),
            declaration=declaration,
        )
        declared["campaign"] = ledger.summary()
        declared["campaign_ledger"] = ledger
    return OfficialSourceAdmission(
        source=source_type(
            HeldOfficialTransport(
                lambda: control().allowed,
                user_agent=user_agent,
                maximum_total_attempts=maximum_total_attempts,
                maximum_total_response_bytes=maximum_total_response_bytes,
                ledger=ledger,
            ),
            maximum_body_resources=maximum_body_resources,
            ledger=ledger,
            maximum_documents_per_issuer=consent.documents_per_issuer,
            read_observations=read_observations,
            workspace=str(workspace_root) if workspace_root is not None else "",
        ),
        network_consent=True,
        transport_origin="OFFICIAL_HTTP",
        network_access=access,
        **declared,
    )


REVOKED = "REVOKED"
"""The person's stop: it grants nothing, and no first use's delegation grants again over it."""

NOT_GRANTED = frozenset({"DEFAULT", "UNREADABLE", REVOKED})
"""The consent actors that grant no acquisition: none recorded, a record that does not read, or
the person's stop."""


def delegated_consent(
    current: EvidenceSourceConsent, wanted: EvidenceSourceConsent
) -> EvidenceSourceConsent | None:
    """What a first use's delegation records: the default budget, never over the person's own.

    The person's record always wins: one that covers `wanted` answers as it stands, unwritten;
    one it would raise, or their stop, is beyond the delegation (None).
    """
    if current.actor == REVOKED or not wanted.within(DEFAULT_SOURCE_CONSENT):
        return None
    if current.actor in NOT_GRANTED or current.actor == wanted.actor:
        return wanted
    return current if wanted.within(current) else None


def set_workspace_network(
    workspace: Path, *, enabled: bool, now: datetime, **setting: Any
) -> NetworkAccess:
    """Set the workspace's network control (`set_network_access`).

    The person's stop revokes SEC consent with it, so the network's next opening acquires nothing
    until they grant it again.
    """
    # The network closes first: a consent write that fails never leaves it open.
    access = set_network_access(workspace, enabled=enabled, now=now, **setting)
    if not enabled and setting.get("delegation") is None:
        stop = replace(DEFAULT_SOURCE_CONSENT, actor=REVOKED, granted_at=now.isoformat())
        record_evidence_source_consent(workspace, stop)
    return access


def files_permitted(workspace: Path, now: datetime) -> bool:
    """Whether the SEC's files of a company may be read: a recorded yes to filings, not taken back,
    and the workspace's network, both as they stand at `now`."""
    return (
        evidence_source_consent(workspace).actor not in NOT_GRANTED
        and network_access(workspace, now=now).allowed
    )


def files_of_a_question(workspace: Path, access: NetworkAccess) -> bool:
    """Whether the SEC's files of the companies one question names may be read under what that
    question may use of the network: also where filings were never agreed to, but not after the
    person's stop, nor over a consent that does not read. No consent is recorded."""
    actor = evidence_source_consent(workspace).actor
    return access.allowed and (actor == "DEFAULT" or actor not in NOT_GRANTED)


def workspace_files_transport(
    workspace: Path,
    *,
    clock: Callable[[], datetime],
    maximum_requests: int,
    maximum_bytes: int,
    permitted: Callable[[], bool] | None = None,
) -> HeldOfficialTransport:
    """The official client for the SEC's own files of a company, while they may be read
    (`files_permitted`, or `permitted` for one question's companies), which is asked again before
    every request. Its budget is the caller's and
    none of the reviews' campaign. Refused by name where they may not, or where the build has no
    contact to name itself by."""
    if permitted is None:
        permitted = partial(_standing, workspace, clock)
    if not permitted():
        raise ValueError("alternative_evidence.network_disabled")
    if (user_agent := sec_user_agent()) is None:
        raise ValueError("evidence_review.sec_contact_not_configured")
    return HeldOfficialTransport(
        permitted,
        user_agent=user_agent,
        maximum_total_attempts=maximum_requests,
        maximum_total_response_bytes=maximum_bytes,
    )


def _standing(workspace: Path, clock: Callable[[], datetime]) -> bool:
    return files_permitted(workspace, clock())


CONSENT_ATTEMPTS_PER_DOCUMENT = 4
"""Requests a consented document may take: its filing index, its body and their retries."""


def official_source_state(
    workspace: Path, environment: Mapping[str, str] | None = None, *, now: datetime
) -> tuple[object, ...]:
    """What the workspace's admission of the official source depends on, read cheaply.

    Its consent, its network control and the product's contact (`admit_workspace_source`).
    """
    return (
        evidence_source_consent(workspace).body(),
        network_access(workspace, environment, now=now).allowed,
        sec_user_agent(environment),
    )


def admit_workspace_source(
    workspace: Path,
    environment: Mapping[str, str] | None = None,
    *,
    clock: Callable[[], datetime],
    read_observations: SecObservationReader | None = None,
    tryout: bool = False,
) -> OfficialSourceAdmission:
    """The official source as the workspace admits it now, with no Host restart.

    A recorded consent is the consent (`evidence_source_consent`); its totals are spent from one
    durable campaign, so they hold across the Host's restarts. With none recorded, nothing is
    admitted and the Evidence review stays on its recorded package.
    """
    consent = evidence_source_consent(workspace)
    if consent.actor in NOT_GRANTED:
        return admit_official_source(
            network_consent=False, workspace_root=workspace, environment=environment, clock=clock
        )
    return admit_official_source(
        network_consent=True,
        workspace_root=workspace,
        environment=environment,
        maximum_document_bytes=DEFAULT_SOURCE_DOCUMENT_BYTES,
        maximum_total_attempts=CONSENT_ATTEMPTS_PER_DOCUMENT * consent.total_documents,
        maximum_total_response_bytes=consent.total_bytes,
        maximum_body_resources=consent.total_documents,
        campaign_id=consent.campaign_id,
        clock=clock,
        read_observations=read_observations,
        tryout=tryout,
    )


REQUESTS_PER_DOCUMENT = 2
"""A document's filing index and its body, without retries."""


def acquisition_scope(
    issuers: int, consent: EvidenceSourceConsent, *, issuers_per_unit: int
) -> dict[str, object]:
    """What official acquisition of these issuers would take under the consent, before it.

    Documents and bytes are upper bounds: an issuer that filed nothing in the window takes none.
    Requests and seconds are an estimate without retries: each issuer's filing index is one
    request and each document two, at the product's request rate.
    """
    documents = min(issuers * consent.documents_per_issuer, consent.total_documents)
    requests = 1 + issuers + REQUESTS_PER_DOCUMENT * documents
    return {
        "estimate_basis": "COLD_FULL_ACQUISITION_UPPER_BOUND",
        "estimate_detail": (
            "Cold/full source acquisition scope upper bound before reuse. Held sources and "
            "retrieval packs may be reused, reducing new work. Seconds use the configured SEC "
            "request rate, exclude retries and processing, and are not total or remaining "
            "Task time."
        ),
        "issuers": issuers,
        "units": -(-issuers // issuers_per_unit),
        "documents_per_issuer": consent.documents_per_issuer,
        "documents_at_most": documents,
        "bytes_at_most": min(documents * DEFAULT_SOURCE_DOCUMENT_BYTES, consent.total_bytes),
        "requests_estimated": requests,
        "seconds_estimated": round(requests / sec_request_rate()),
        "beyond_one_package": max(issuers - issuers_per_unit, 0),
    }


def campaign_ledger_path(workspace_root: Path, campaign_id: str) -> Path:
    """Return where a workspace keeps one campaign's ledger.

    Beside the evidence artifact store, under the managed storage the inventory counts. The id
    is one safe path component (`require_campaign_id`) and the path is proved to stay inside the
    campaigns directory before anything is created.

    Args:
        workspace_root: The workspace's root.
        campaign_id: The campaign's id.

    Returns:
        The ledger's path.

    Raises:
        ValueError: `evidence_review.campaign_path_invalid` for an id with a separator, a
            drive, a parent reference or an absolute path.
    """
    try:
        require_campaign_id(campaign_id)
    except ValueError as error:
        raise ValueError("evidence_review.campaign_path_invalid") from error
    campaigns = (
        workspace_root.resolve() / "runtime" / "artifacts" / "alternative-evidence"
    ) / CAMPAIGN_LEDGER_ROOT
    path = (campaigns / f"{campaign_id}.jsonl").resolve()
    if path.parent != campaigns or path.name != f"{campaign_id}.jsonl":
        raise ValueError("evidence_review.campaign_path_invalid")
    return path
