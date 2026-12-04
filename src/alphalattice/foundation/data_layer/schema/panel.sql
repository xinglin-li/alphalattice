-- Each admitted Panel body has one catalog descriptor, including a compatibility body.
CREATE TABLE IF NOT EXISTS lake.results.panel_body (
  artifact_id VARCHAR NOT NULL,
  kind VARCHAR NOT NULL,
  content_hash VARCHAR NOT NULL,
  schema_wire BLOB NOT NULL,
  body_digest VARCHAR NOT NULL,
  row_count BIGINT NOT NULL,
  storage_form VARCHAR NOT NULL
);

-- A direct Panel body retains its input order. Factor columns are added by named Arrow schema.
CREATE TABLE IF NOT EXISTS lake.results.panel_part (
  artifact_id VARCHAR NOT NULL,
  row_no BIGINT NOT NULL
);
