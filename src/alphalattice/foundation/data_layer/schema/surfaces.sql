-- The Data Operations surfaces' results tables, which a catalog gains at their first admission
-- (history_surfaces): a catalog made before them, by 0.2.10 or earlier, opens as it is, and its
-- surfaces' chunks are read from the files that release kept until each is admitted. Like
-- catalog.sql's results, each table holds artifact bodies, keyed by the log's artifact_id.

-- key: (artifact_id, formation_session, listing_id). One Risk return: the open-to-open log return from
-- return_start_session to formation_session, with the source rows it read.
CREATE TABLE IF NOT EXISTS lake.results.risk_return (
  artifact_id VARCHAR NOT NULL,
  formation_session DATE NOT NULL,
  return_start_session DATE NOT NULL,
  listing_id VARCHAR NOT NULL,
  symbol VARCHAR NOT NULL,
  open_total_return_log DOUBLE NOT NULL,
  entry_source_row_hash VARCHAR NOT NULL,
  exit_source_row_hash VARCHAR NOT NULL,
  action_set_hash VARCHAR NOT NULL,
  row_hash VARCHAR NOT NULL
);

-- key: (artifact_id, formation_session, listing_id). Whether a planned order is eligible on decision-time
-- evidence, and why.
CREATE TABLE IF NOT EXISTS lake.results.tradability_decision (
  artifact_id VARCHAR NOT NULL,
  formation_session DATE NOT NULL,
  intended_execution_session DATE NOT NULL,
  listing_id VARCHAR NOT NULL,
  decision_status VARCHAR NOT NULL,
  reason_code VARCHAR NOT NULL,
  causal_adv20 DOUBLE,
  observed_through DATE NOT NULL,
  source_row_hash VARCHAR NOT NULL,
  row_hash VARCHAR NOT NULL
);

-- key: (artifact_id, formation_session, listing_id). The execution session's eligibility as observed after it.
CREATE TABLE IF NOT EXISTS lake.results.tradability_execution (
  artifact_id VARCHAR NOT NULL,
  formation_session DATE NOT NULL,
  intended_execution_session DATE NOT NULL,
  listing_id VARCHAR NOT NULL,
  execution_status VARCHAR NOT NULL,
  observation_method VARCHAR NOT NULL,
  observed_through DATE NOT NULL,
  source_row_hash VARCHAR NOT NULL,
  row_hash VARCHAR NOT NULL
);

-- key: (artifact_id, session_date, listing_id). One session's intraday move between its own two published prices.
CREATE TABLE IF NOT EXISTS lake.results.session_mark (
  artifact_id VARCHAR NOT NULL,
  session_date DATE NOT NULL,
  listing_id VARCHAR NOT NULL,
  intraday_simple_return DOUBLE NOT NULL,
  open_split_adjusted DOUBLE NOT NULL,
  close_split_adjusted DOUBLE NOT NULL,
  action_set_hash VARCHAR NOT NULL,
  row_hash VARCHAR NOT NULL
);

-- Current candidate and selected scores share their shape and keep separate artifact kinds.
CREATE TABLE IF NOT EXISTS lake.results.alpha_current_score (
  artifact_id VARCHAR NOT NULL,
  body_ordinal BIGINT NOT NULL,
  formation_session DATE NOT NULL,
  listing_id VARCHAR NOT NULL,
  score DOUBLE,
  availability VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS lake.results.alpha_sector_ema (
  artifact_id VARCHAR NOT NULL,
  body_ordinal BIGINT NOT NULL,
  formation_session DATE NOT NULL,
  sector_id VARCHAR NOT NULL,
  ema_excess_log_return DOUBLE,
  ordinal_sector_score DOUBLE
);
