"""Shared identities for Feature persistence and immutable recovery evidence."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, MutableMapping, Sequence
from datetime import date
from json.encoder import encode_basestring, encode_basestring_ascii
from operator import itemgetter
from typing import TYPE_CHECKING, cast

import numpy as np

from alphalattice.capabilities.domain_contracts.bounded_memo import (
    stage_blake3_digest,
    stage_canonical_digest,
)
from alphalattice.foundation.feature_engine.storage.contracts import FeatureRowIdentity
from alphalattice.kernel.identity import canonical_hash, identity_blake3, tagged_blake3

if TYPE_CHECKING:
    import pandas as pd
    from numpy.typing import NDArray


def align_feature_source_sessions(frame: pd.DataFrame, sessions: Sequence[date]) -> pd.DataFrame:
    """Keep absent sessions in a lookback, never fill their numerical observations."""
    import pandas as pd  # lazy: pandas loads where it is used, not at the Host's start

    expected = tuple(sessions)
    observed = tuple(pd.to_datetime(frame["session_date"]).dt.date)
    if (
        not expected
        or expected != tuple(sorted(set(expected)))
        or observed != tuple(sorted(set(observed)))
        or set(observed) - set(expected)
    ):
        raise ValueError("feature.source_window_calendar_invalid")
    if observed == expected:
        return frame
    return (
        frame.assign(session_date=observed)
        .set_index("session_date")
        .reindex(expected)
        .rename_axis("session_date")
        .reset_index()
    )


def feature_source_values_hash(frame: pd.DataFrame, columns: Sequence[str]) -> str:
    """Hash exact numerical arguments, independently of batch/projection metadata."""
    import pandas as pd  # lazy: pandas loads where it is used, not at the Host's start

    dates = tuple(pd.to_datetime(frame["session_date"]).dt.date)
    if not dates or dates != tuple(sorted(set(dates))):
        raise ValueError("feature.source_window_calendar_invalid")
    numeric = tuple(value for value in columns if value != "session_date")
    values = np.ascontiguousarray(frame.loc[:, list(numeric)].to_numpy(dtype="<f8"))
    missing = np.isnan(values)
    return stage_canonical_digest(
        {
            "columns": numeric,
            "sessions": dates,
            "values": stage_blake3_digest(np.where(missing, 0.0, values).tobytes()),
            "missing": stage_blake3_digest(missing.tobytes()),
        },
        ensure_ascii=False,
    )


def feature_materialization_coverage(
    *,
    rows: int,
    factor_count: int,
    rebuilt_factor_count: int,
    ineligible_count: int,
    source_window: Mapping[str, object] | None = None,
) -> dict[str, object]:
    result: dict[str, object] = {
        "rows": rows,
        "factor_count": factor_count,
        "rebuilt_factor_count": rebuilt_factor_count,
        "ineligible_count": ineligible_count,
    }
    if source_window is not None:
        result["source_window"] = dict(source_window)
    return result


def _canonical_hash(value: object) -> str:
    return canonical_hash(value, ensure_ascii=False)


def feature_materialization_receipt_hash(
    *,
    listing_id: str,
    range_start: date,
    range_end: date,
    catalog_hash: str,
    raw_input_hash: str,
    action_set_hash: str,
    market_reference_revision: str,
    idempotency_key: str,
    coverage: Mapping[str, object],
) -> str:
    """Return the receipt identity shared by Store and closure coordinator."""
    return _canonical_hash(
        {
            "listing_id": listing_id,
            "range_start": range_start.isoformat(),
            "range_end": range_end.isoformat(),
            "catalog_hash": catalog_hash,
            "raw_input_hash": raw_input_hash,
            "action_set_hash": action_set_hash,
            "market_reference_revision": market_reference_revision,
            "idempotency_key": idempotency_key,
            "coverage": dict(coverage),
        }
    )


def feature_row_content_hash(
    *,
    listing_id: str,
    session_date: date,
    catalog_hash: str,
    input_cutoffs: Mapping[str, object],
    factor_ids: Sequence[str],
    values: Sequence[object],
) -> str:
    """Hash one complete catalog row using the persisted Feature contract."""
    if len(factor_ids) != len(values):
        raise ValueError("Feature row value axis does not match its factor axis")
    return _canonical_hash(
        {
            "listing_id": listing_id,
            "session_date": session_date.isoformat(),
            "catalog_hash": catalog_hash,
            "input_cutoffs": dict(input_cutoffs),
            "values": dict(zip(factor_ids, values, strict=True)),
        }
    )


_ROW_VALUES_ENCODER = json.JSONEncoder(
    ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
)


def feature_row_content_hash_from_canonical(
    *,
    listing_id: str,
    session_date: date,
    catalog_hash: str,
    canonical_cutoffs: str,
    factor_ids: Sequence[str],
    values: Sequence[object],
) -> str:
    """``feature_row_content_hash`` over a cutoff set already in canonical JSON form.

    Byte-identical to the mapping form: the encoder orders the five keys and
    writes a sorted mapping exactly as the mapping's canonical payload reads,
    so the cutoffs are not encoded a second time. The payload is the ASCII
    spelling ``canonical_cutoff_set`` returns; one that carries an escape
    (a non-ASCII or escaped character) is spelled differently by the row
    encoder and is parsed and hashed as a mapping instead.
    """
    if len(factor_ids) != len(values):
        raise ValueError("Feature row value axis does not match its factor axis")
    if "\\" in canonical_cutoffs or not canonical_cutoffs.isascii():
        return feature_row_content_hash(
            listing_id=listing_id,
            session_date=session_date,
            catalog_hash=catalog_hash,
            input_cutoffs=json.loads(canonical_cutoffs),
            factor_ids=factor_ids,
            values=values,
        )
    payload = (
        "{"
        f'"catalog_hash":{encode_basestring(catalog_hash)},'
        f'"input_cutoffs":{canonical_cutoffs},'
        f'"listing_id":{encode_basestring(listing_id)},'
        f'"session_date":{encode_basestring_ascii(session_date.isoformat())},'
        f'"values":{_ROW_VALUES_ENCODER.encode(dict(zip(factor_ids, values, strict=True)))}'
        "}"
    )
    return tagged_blake3(identity_blake3(payload.encode("utf-8")))


def feature_float_row_hashes(
    *,
    listing_ids: Sequence[str],
    sessions: Sequence[date],
    catalog_hash: str,
    canonical_cutoffs: Sequence[str],
    factor_ids: Sequence[str],
    values: NDArray[np.float64],
) -> list[str]:
    """Hash a listing's binary64 columns with the persisted Feature JSON wire."""
    import pyarrow as pa  # lazy: only a Feature batch using the Arrow path needs it.
    import pyarrow.compute as pc  # lazy: encode Feature batches when they are hashed.

    from alphalattice.capabilities.domain_contracts.arrow_identity import (  # lazy: for batches.
        float64_json_values,
        utf8_value_hashes,
    )

    count = len(sessions)
    ordered = sorted(enumerate(factor_ids), key=itemgetter(1))
    rendered = float64_json_values(pa.array(np.ascontiguousarray(values.T).ravel()))
    value_parts: list[object] = []
    for position, (index, factor_id) in enumerate(ordered):
        key = ("," if position else "") + encode_basestring(factor_id) + ":"
        value_parts.extend((key, rendered.slice(index * count, count)))
    cutoff_wires = {
        cutoff: _ROW_VALUES_ENCODER.encode(json.loads(cutoff))
        if "\\" in cutoff or not cutoff.isascii()
        else cutoff
        for cutoff in dict.fromkeys(canonical_cutoffs)
    }
    listings = {listing: encode_basestring(listing) for listing in dict.fromkeys(listing_ids)}
    payloads = pc.binary_join_element_wise(
        f'{{"catalog_hash":{encode_basestring(catalog_hash)},"input_cutoffs":',
        pa.array([cutoff_wires[cutoff] for cutoff in canonical_cutoffs]),
        ',"listing_id":',
        pa.array([listings[listing] for listing in listing_ids]),
        ',"session_date":"',
        pa.array([session.isoformat() for session in sessions]),
        '","values":{',
        *value_parts,
        "}}",
        "",
    )
    return cast("list[str]", utf8_value_hashes(payloads))


def feature_row_is_numerically_identical(
    *,
    existing_cutoffs: str,
    existing_values: Sequence[object],
    next_cutoffs: Mapping[str, object],
    next_values: Sequence[object],
) -> bool:
    """Ignore representation-scale rolling drift, never an economic delta."""
    try:
        if json.loads(existing_cutoffs) != dict(next_cutoffs):
            return False
    except json.JSONDecodeError:
        return False
    if len(existing_values) != len(next_values):
        return False

    def same_scalar(left: object, right: object) -> bool:
        left_missing = left is None or (isinstance(left, float) and math.isnan(left))
        right_missing = right is None or (isinstance(right, float) and math.isnan(right))
        if left_missing or right_missing:
            return left_missing and right_missing
        try:
            if not isinstance(left, (int, float, str)) or not isinstance(right, (int, float, str)):
                return left == right
            left_number = float(left)
            right_number = float(right)
        except (TypeError, ValueError):
            return left == right
        if left_number == right_number:
            return True
        if not math.isfinite(left_number) or not math.isfinite(right_number):
            return False
        ulp = max(math.ulp(left_number), math.ulp(right_number))
        # The observed bounded/full-prefix drift is at most 32 ULPs.  The
        # doubled guard stays at representation scale and cannot hide an
        # economically meaningful correction.
        return abs(left_number - right_number) <= 64.0 * ulp

    return all(
        same_scalar(left, right) for left, right in zip(existing_values, next_values, strict=True)
    )


_ARROW_IDENTITY_MIN_ROWS = 128
"""Keep the scalar encoder for short writes where Arrow setup costs more than encoding."""


def canonical_cutoff_set(
    value: str | Mapping[str, object], *, factor_ids: Sequence[str]
) -> tuple[str, str]:
    """Return the canonical payload and its content hash for one cutoff set."""
    parsed: object = json.loads(value) if isinstance(value, str) else dict(value)
    if not isinstance(parsed, Mapping):
        raise ValueError("feature input cutoffs must be a mapping")
    normalized = {str(key): parsed[key] for key in sorted(parsed)}
    if tuple(normalized) != tuple(sorted(factor_ids)):
        raise ValueError("feature input-cutoff scope does not match the active catalog")
    payload = json.dumps(normalized, sort_keys=True, separators=(",", ":"))
    return payload, cutoff_set_hash(payload)


def cutoff_set_hash(canonical_payload: str) -> str:
    """Hash one cutoff set from its canonical payload.

    The same bytes ``canonical_hash({"kind": "FeatureInputCutoffSet",
    "cutoffs": normalized})`` encodes -- the canonical encoder sorts the two
    keys and writes the mapping exactly as ``payload`` already spells it --
    without encoding the mapping a second time.
    """
    return tagged_blake3(
        identity_blake3(
            f'{{"cutoffs":{canonical_payload},"kind":"FeatureInputCutoffSet"}}'.encode()
        )
    )


def feature_row_identities(
    rows: pd.DataFrame,
    *,
    catalog_hash: str,
    factor_ids: tuple[str, ...],
    cutoff_sets: MutableMapping[tuple[tuple[str, ...], str], tuple[str, str]],
    input_digests: Sequence[str],
) -> tuple[FeatureRowIdentity, ...]:
    """Each canonical Feature row's identity, in row order.

    What a canonical row is: its cutoff set's canonical payload and hash, its content hash over
    that payload, and the digest of what it was worked out from (`value_digests`), derived by a
    Host worker beside the listing's computation (W10). A cutoff
    set belongs to a session, not to a listing, so every listing of a first build offers the
    same ~2,500 sets: `cutoff_sets` keeps each serialized set's answer, a function of the
    string and factor axis, so a batch -- or a kept worker -- derives each once while held.
    """
    listing_ids = tuple(map(str, rows["listing_id"]))
    sessions = tuple(map(_session, rows["session_date"]))
    cutoffs: list[str] = []
    cutoff_hashes: list[str] = []
    for cutoff_string in map(str, rows["input_cutoffs_json"]):
        key = (factor_ids, cutoff_string)
        derived = cutoff_sets.get(key)
        if derived is None:
            derived = cutoff_sets[key] = _canonical_cutoffs(cutoff_string, factor_ids)
        canonical_cutoffs, cutoff_set = derived
        cutoffs.append(canonical_cutoffs)
        cutoff_hashes.append(cutoff_set)
    if (
        len(rows) >= _ARROW_IDENTITY_MIN_ROWS
        and factor_ids
        and len(factor_ids) == len(set(factor_ids))
        and all(rows[name].dtype == np.dtype("float64") for name in factor_ids)
    ):
        row_hashes = feature_float_row_hashes(
            listing_ids=listing_ids,
            sessions=sessions,
            catalog_hash=catalog_hash,
            canonical_cutoffs=cutoffs,
            factor_ids=factor_ids,
            values=rows.loc[:, list(factor_ids)].to_numpy(copy=False),
        )
    else:
        columns = [rows[factor_id].tolist() for factor_id in factor_ids]
        row_hashes = [
            feature_row_content_hash_from_canonical(
                listing_id=listing_id,
                session_date=session,
                catalog_hash=catalog_hash,
                canonical_cutoffs=cutoff,
                factor_ids=factor_ids,
                values=values,
            )
            for listing_id, session, cutoff, *values in zip(
                listing_ids, sessions, cutoffs, *columns, strict=True
            )
        ]
    return tuple(
        FeatureRowIdentity(
            session_date=session,
            canonical_cutoffs=cutoff,
            cutoff_set_hash=cutoff_hash,
            row_hash=row_hash,
            input_digest=input_digest,
        )
        for session, cutoff, cutoff_hash, row_hash, input_digest in zip(
            sessions,
            cutoffs,
            cutoff_hashes,
            row_hashes,
            input_digests,
            strict=True,
        )
    )


def _canonical_cutoffs(cutoff_string: str, factor_ids: tuple[str, ...]) -> tuple[str, str]:
    """One serialized cutoff set's canonical payload and hash, once its scope is the axis."""
    cutoffs = json.loads(cutoff_string)
    if not isinstance(cutoffs, Mapping) or set(cutoffs) != set(factor_ids):
        raise ValueError("Feature closure row has invalid input-cutoff scope")
    return canonical_cutoff_set(cutoffs, factor_ids=factor_ids)


def _session(value: object) -> date:
    """A row's session as a date, as the frame holds it or from its ISO text."""
    return value if isinstance(value, date) else date.fromisoformat(str(value))


__all__ = [
    "align_feature_source_sessions",
    "canonical_cutoff_set",
    "cutoff_set_hash",
    "feature_materialization_coverage",
    "feature_materialization_receipt_hash",
    "feature_row_content_hash",
    "feature_row_content_hash_from_canonical",
    "feature_row_identities",
    "feature_row_is_numerically_identical",
    "feature_source_values_hash",
]
