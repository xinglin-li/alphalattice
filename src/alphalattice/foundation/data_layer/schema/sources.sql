-- What the person's own sources brought, by the one form of its kind, whoever the source is. The reading process folds the
-- workspace's kept files into the tables kept_* once a statement names a source_* view (source_tables.py, source_folds.sql):
-- one row for each thing told, as its newest reading has it. `since` is the reading that first brought what stands, `first_at`
-- the first that told the row at all, and a row whose figures an earlier reading had otherwise is corrected.
CREATE TEMP TABLE kept_price (
  source VARCHAR, market VARCHAR, symbol VARCHAR, day DATE, closed_at TIMESTAMPTZ, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE,
  volume DOUBLE, volume_unit VARCHAR, currency VARCHAR, prices_are VARCHAR, public_at TIMESTAMPTZ, beside VARCHAR,
  first_at TIMESTAMPTZ, since TIMESTAMPTZ, corrected BOOLEAN
);
CREATE TEMP TABLE kept_action (
  source VARCHAR, market VARCHAR, symbol VARCHAR, day DATE, split DOUBLE, dividend DOUBLE, currency VARCHAR, public_at TIMESTAMPTZ,
  beside_split VARCHAR, beside_dividend VARCHAR, split_since TIMESTAMPTZ, dividend_since TIMESTAMPTZ, corrected BOOLEAN
);
CREATE TEMP TABLE kept_value (
  source VARCHAR, symbol VARCHAR, day DATE, public_at TIMESTAMPTZ, value DOUBLE, unit VARCHAR, currency VARCHAR, beside VARCHAR,
  since TIMESTAMPTZ, corrected BOOLEAN
);
CREATE TEMP TABLE kept_row (source VARCHAR, symbol VARCHAR, day DATE, held JSON, read_at TIMESTAMPTZ);
CREATE TEMP TABLE kept_known (market VARCHAR, known_at TIMESTAMPTZ, known_day DATE);

-- A price's row is one with its day's split and dividend: a change of any of the three, or one first told after the price
-- was, corrects it.
CREATE TEMP VIEW told_price AS
WITH told AS (
  SELECT p.symbol, p.market, p.day, p.open, p.high, p.low, p.close, p.volume, p.volume_unit, a.split, a.dividend, p.currency, p.prices_are,
         p.source, greatest(p.public_at, a.public_at) AS public_at, greatest(p.since, a.split_since, a.dividend_since) AS read_at,
         p.corrected OR coalesce(a.corrected, false) OR coalesce(greatest(a.split_since, a.dividend_since) > p.first_at, false) AS corrected,
         p.beside, CASE WHEN a.beside_split IS DISTINCT FROM p.beside THEN a.beside_split END AS beside_split,
         CASE WHEN a.beside_dividend IS DISTINCT FROM p.beside THEN a.beside_dividend END AS beside_dividend
  FROM kept_price p LEFT JOIN kept_action a ON a.source = p.source AND a.market = p.market AND a.symbol = p.symbol AND a.day = p.day
  UNION ALL
  SELECT symbol, market, day, NULL, NULL, NULL, NULL, NULL, NULL, split, dividend, currency, NULL, source, public_at,
         greatest(split_since, dividend_since), corrected, NULL, beside_split, beside_dividend
  FROM kept_action a ANTI JOIN kept_price p ON a.source = p.source AND a.market = p.market AND a.symbol = p.symbol AND a.day = p.day
)
SELECT *, CASE WHEN corrected THEN greatest(public_at, read_at) ELSE public_at END AS known_at FROM told;

CREATE TEMP VIEW source_price AS
SELECT t.symbol, t.market, t.day, t.open, t.high, t.low, t.close, t.volume, t.volume_unit, t.split, t.dividend, t.currency, t.prices_are,
       t.source, k.known_day, t.public_at, t.read_at, t.corrected, t.beside,
       CASE WHEN coalesce(t.beside_split, t.beside_dividend) IS NOT NULL  -- the patch leaves out the one that is null
            THEN json_merge_patch('{}', json_object('split', t.beside_split::JSON, 'dividend', t.beside_dividend::JSON)) END AS beside_action
FROM told_price t LEFT JOIN kept_known k ON k.market = t.market AND k.known_at = t.known_at;

CREATE TEMP VIEW source_value AS
SELECT symbol, day, value, unit, currency, source, public_at,
       lead(public_at) OVER (PARTITION BY source, symbol, day ORDER BY public_at) AS replaced_at, since AS read_at, corrected, beside
FROM kept_value;

CREATE TEMP VIEW source_row AS SELECT source, symbol, day, held, read_at FROM kept_row;
