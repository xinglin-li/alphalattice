# Feature Input Gateway and Recoverable Research Universe

This runnable case closes the boundary between mutable data/feature
maintenance and Factor Research. It does not alter raw OHLCV, corporate
actions, base features, or sector-neutral math.

## Proven shape

```text
candidate manifest
  -> deterministic evidence
  -> provider/sector macro circuit breaker
  -> one token-scoped Data Engineer case when retry is exhausted
  -> host option validation and deterministic execution
  -> recoverable quarantine / next-manifest revision
  -> immutable panel manifest
  -> bounded PyArrow RecordBatch reader
```

- The clean path invokes no Agent and no HITL.
- Ordinary failures aggregate at `max(10, ceil(active * 10%))`.
- Provider macro failures aggregate at `max(25, ceil(active * 15%))`;
  sector cohorts use `max(5, ceil(sector * 35%))`. They defer before any
  listing quarantine or Agent call.
- A retry-exhausted listing becomes one token-scoped Data Engineer case: the
  complete admitted Markdown case and its finite options. A selection names a
  fresh-token option; the Host validates it against the stored case and
  supplies run, case, and evidence identity when it records the
  `DataRemediationProposal`. A stale token is refused.
- The host owns every executable argument. Quarantine and next-manifest
  exclusion are recoverable; raw data and old manifests remain immutable.
- An unexplained isolated move cannot be retained automatically. Market or
  sector co-movement is diagnostic context, not data truth.
- A unique verified alias is a host-built run-scoped option. Repeated evidence
  churn permits one rediagnosis and then becomes a durable five-minute defer.
- Last-known-good binds its original market as-of session and cannot be
  advertised as a current-data recovery.
- `market_as_of_session` and UTC `knowledge_cutoff_at` enter admission, active
  panel, and snapshot identities. `materialized_at` remains operational audit.
- Factor Research reads only gateway-qualified annual ZSTD Parquet chunks via
  a projected, filtered PyArrow Dataset Scanner. It never reads mutable DuckDB
  or calls `to_table()` on the complete panel.

## Run

```powershell
.venv\Scripts\python.exe -m pytest --no-cov tests/integration/feature_engine/test_feature_input_gateway.py -q
```

The case is deterministic and offline. No model provider or network is used.

## Validation evidence

The holder is `tests/integration/feature_engine/test_feature_input_gateway.py`:
the clean zero-agent path, the aggregation thresholds, the stale-case refusal,
host-bound identity and the immutable panel manifest.
