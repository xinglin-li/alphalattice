-- A company's days, a listing a piece: the workspace's own from the first day it has, and before that the older prices a
-- fund's filings brought of each number the company was filed under, the newer first, as a strategy's judge takes them.
-- An older listing is the company's whose own one closed, later splits undone, where a filing says the security did, or
-- closed as it did on the first day the two share; or whose own one has no price yet, while the newest filing names it.
-- A list's older reference prices are the index's the workspace has under that ticker.
-- Two numbers of one ticker that closed alike are one company. The present bearer of a ticker has it plain, and an earlier
-- one is called by it and its number. Older prices read before the company's last split here wait for their next reading.
-- A session without older prices keeps the plain view of market.sql that this one replaces: planning these steps alone
-- takes a question a fifth of a second. For the same reason each stored table is named as few times as it can be.
CREATE OR REPLACE VIEW market_piece AS
WITH extent AS MATERIALIZED (SELECT * FROM market_extent
), alias AS MATERIALIZED (SELECT * FROM market_alias
), present AS MATERIALIZED (SELECT * FROM market_present
), told AS MATERIALIZED (
  SELECT n.family, n.name, n.definition_id, v.version, v.spec FROM log.definition_lineage n
  JOIN log.definition_version v ON v.definition_id = n.definition_id JOIN log.event e ON e.seq = v.registered_seq
  WHERE (n.family = 'filing_price_receipt' OR n.family = 'universe' AND contains(n.name, '/filings/')) AND e.recorded_us <= known_until()
), held AS (
  SELECT definition_id AS list, version, CAST(json_extract_string(spec, '$.report_day') AS DATE) AS reported,
         json_extract_string(spec, '$.accession') AS accession, unnest(CAST(json_extract(spec, '$.positions') AS JSON[])) AS position
  FROM told WHERE family = 'universe'
), filed AS MATERIALIZED (
  SELECT list, version, reported, coalesce(nullif(position ->> '$.source.isin', ''), accession || '/' || (position ->> '$.source_key')) AS number,
         list_filter([position ->> '$.source.as_filed_ticker', position ->> '$.source.ticker'], lambda one: one <> '') AS tickers,
         TRY_CAST(position ->> '$.source.filed_value_usd' AS DOUBLE) / nullif(TRY_CAST(position ->> '$.source.filed_shares' AS DOUBLE), 0) AS close
  FROM held
), called AS (
  SELECT list, number, arg_max(tickers[1], version) FILTER (len(tickers) > 0) AS ticker,
         max(version) AS version, list_distinct(flatten(list(tickers))) AS tickers
  FROM filed GROUP BY list, number
  UNION ALL SELECT split_part(name, '/', 2), 'reference/' || split_part(name, '/', 4), split_part(name, '/', 4), NULL, [split_part(name, '/', 4)]
  FROM told WHERE family = 'filing_price_receipt' AND split_part(name, '/', 3) = 'reference'
), read AS (
  SELECT 'filing/' || name AS symbol, max(CAST(json_extract_string(spec, '$.read_through') AS DATE)) AS read_through
  FROM told WHERE family = 'filing_price_receipt' GROUP BY ALL
), past AS MATERIALIZED (
  SELECT p.listing_id, c.list, c.number, c.ticker, c.version = (SELECT max(version) FROM told WHERE definition_id = c.list) AS stands, c.tickers, r.read_through, d.source, d.first_day, d.last_day
  FROM read r JOIN alias p ON p.symbol = r.symbol JOIN extent d ON d.listing_id = p.listing_id
  JOIN called c ON r.symbol = 'filing/' || split_part(r.symbol, '/', 2) || '/' || c.list || '/' || c.number
), asked AS MATERIALIZED (
  SELECT DISTINCT l.listing_id AS older, l.list, l.number, l.stands AND o.first_day IS NULL AS bare, o.listing_id, o.source
  FROM (SELECT listing_id, list, number, stands, unnest(tickers) AS ticker FROM past) l
  JOIN alias a ON a.plain = replace(l.ticker, '-', '.') JOIN present o ON o.listing_id = a.listing_id
), bar AS MATERIALIZED (
  SELECT b.listing_id, b.session_date, b.close FROM (SELECT listing_id, source FROM past UNION SELECT listing_id, source FROM asked) l
  JOIN raw_bar_latest b ON b.listing_id = l.listing_id AND b.provider_id = l.source
), split AS MATERIALIZED (
  SELECT a.listing_id, a.effective_date, any_value(a.ratio) AS ratio FROM (SELECT DISTINCT listing_id, source FROM asked) l
  JOIN lake.world.corporate_action a ON a.listing_id = l.listing_id AND a.provider_id = l.source
  ANTI JOIN (SELECT version_id FROM lake.world.superseded WHERE table_id = world_table_id('corporate_action')) s ON s.version_id = a.version_id
  WHERE NOT a.retracted AND a.kind = 'split' GROUP BY ALL
), quarter AS (
  SELECT f.reported, max(b.session_date) AS session_date FROM (SELECT DISTINCT reported FROM filed) f
  JOIN (SELECT DISTINCT session_date FROM bar) b ON b.session_date BETWEEN f.reported - 14 AND f.reported GROUP BY ALL
), tied AS (
  SELECT older, min(listing_id) AS listing_id FROM (
    SELECT older, listing_id FROM asked WHERE bare OR starts_with(number, 'reference/')
    UNION ALL SELECT older, listing_id FROM (
      SELECT k.older, k.listing_id, f.close, b.close * coalesce(product(s.ratio), 1) AS own
      FROM asked k JOIN filed f ON f.list = k.list AND f.number = k.number JOIN quarter q ON q.reported = f.reported
      JOIN bar b ON b.listing_id = k.listing_id AND b.session_date = q.session_date
      LEFT JOIN split s ON s.listing_id = k.listing_id AND s.effective_date > q.session_date
      GROUP BY k.older, k.listing_id, f.version, f.close, b.close
    ) WHERE abs(own - close) <= greatest(0.01, 0.001 * close)
    UNION ALL SELECT k.older, k.listing_id FROM asked k JOIN bar x ON x.listing_id = k.older
    JOIN bar y ON y.listing_id = k.listing_id AND y.session_date = x.session_date
    GROUP BY ALL HAVING abs(arg_min(x.close / y.close, x.session_date) - 1) <= 0.001
  ) GROUP BY ALL
), ordered AS (
  SELECT l.*, t.listing_id AS kept, lag(l.listing_id) OVER newest AS newer, lag(l.number) OVER newest AS newer_number, lag(t.listing_id) OVER newest AS newer_kept
  FROM past l LEFT JOIN tied t ON t.older = l.listing_id
  WINDOW newest AS (PARTITION BY l.ticker ORDER BY l.last_day DESC, l.first_day, l.listing_id)
), alike AS (
  SELECT o.listing_id FROM ordered o JOIN bar x ON x.listing_id = o.listing_id JOIN bar y ON y.listing_id = o.newer AND y.session_date = x.session_date
  GROUP BY ALL HAVING abs(arg_min(x.close / y.close, x.session_date) - 1) <= 0.001
), parted AS (
  SELECT o.*, sum(CASE WHEN o.number = o.newer_number OR o.kept = o.newer_kept OR a.listing_id IS NOT NULL THEN 0 ELSE 1 END)
           OVER (PARTITION BY o.ticker ORDER BY o.last_day DESC, o.first_day, o.listing_id ROWS UNBOUNDED PRECEDING) AS part
  FROM ordered o LEFT JOIN alike a ON a.listing_id = o.listing_id
), whole AS (
  SELECT * EXCLUDE (kept), max(kept) OVER company AS kept, first_value(number) OVER (PARTITION BY ticker, part ORDER BY last_day DESC, first_day, listing_id) AS known_by
  FROM parted WINDOW company AS (PARTITION BY ticker, part)
), piece AS (
  SELECT coalesce(o.symbol, CASE WHEN w.part = 1 AND b.symbol IS NULL THEN w.ticker ELSE w.ticker || '.' || w.known_by END) AS symbol,
         w.listing_id, w.source, w.first_day, w.last_day, false AS own, w.tickers FROM whole w
  LEFT JOIN present o ON o.listing_id = w.kept LEFT JOIN present b ON b.symbol = w.ticker
  WHERE NOT EXISTS (SELECT 1 FROM split s WHERE s.listing_id = w.kept AND s.effective_date > w.read_through)
  UNION ALL SELECT symbol, listing_id, source, first_day, last_day, true, NULL FROM present
)
SELECT symbol, listing_id, source, first_day, least(last_day, before) AS last_day, own, tickers, since, before, share FROM (
  SELECT *, CASE WHEN count(*) OVER (PARTITION BY symbol) > 1 THEN first_day END AS since,
         min(first_day) OVER (newest ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS before, first_value(listing_id) OVER newest AS share
  FROM piece WINDOW newest AS (PARTITION BY symbol ORDER BY own DESC, last_day DESC NULLS LAST, first_day, listing_id)
);
