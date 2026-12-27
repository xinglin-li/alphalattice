-- The market in a person's words, defined in the reading process alone, which holds the log and the catalog (reading.py).
-- Four views an agent's statement reads (sql_read.py), each naming a share by the symbol it trades under today, for all
-- its days. None holds an id, a provider, a clock or a version. What each column is, in a line, stands in surface.json.
-- A share is a listing under its display symbol. Where two have had one symbol, it is the one its source gives it to
-- today: an ended name yields to one that stands, and an earlier one to a later, before either has a price.
CREATE VIEW market_alias AS
SELECT p.listing_id, p.symbol, replace(p.symbol, '-', '.') AS plain, p.valid_from, p.valid_to, p.known_asof, p.version_id,
       n.name = 'display' AS shown FROM lake.world.provider_symbol p
JOIN log.definition_lineage n ON n.definition_id = p.provider_id AND n.family = 'provider' AND n.name <> 'alphalattice-0.2.7-listing'
WHERE NOT p.retracted
  AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = world_table_id('provider_symbol') AND s.version_id = p.version_id);

CREATE VIEW market_share AS
SELECT s.symbol, s.listing_id, d.first_day, d.last_day FROM (
  SELECT * FROM market_alias WHERE shown
  QUALIFY row_number() OVER (PARTITION BY listing_id ORDER BY known_asof DESC, valid_from DESC, version_id DESC) = 1
) s LEFT JOIN (SELECT listing_id, plain, max(valid_from) AS since, bool_or(valid_to IS NULL) AS stands
               FROM market_alias WHERE NOT shown GROUP BY ALL) q ON q.listing_id = s.listing_id AND q.plain = s.plain
LEFT JOIN (SELECT listing_id, min(session_date) AS first_day, max(session_date) AS last_day FROM raw_bar_latest GROUP BY ALL) d
  ON d.listing_id = s.listing_id
QUALIFY row_number() OVER (PARTITION BY s.symbol ORDER BY coalesce(q.stands, true) DESC, coalesce(q.since, s.valid_from) DESC,
                           s.known_asof DESC, d.last_day DESC NULLS LAST, s.listing_id) = 1;

CREATE VIEW market_sector AS
SELECT r.listing_id, r.sector_code AS sector, r.known_asof FROM lake.world.sector r
WHERE NOT r.retracted AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = world_table_id('sector') AND s.version_id = r.version_id)
QUALIFY row_number() OVER (PARTITION BY r.listing_id ORDER BY r.valid_from DESC) = 1;

-- A provider's definition says what its prices carry. A later split changes only unadjusted
-- prices, and only once a price has come in on or after the split. The return spans consecutive
-- observations. Each action goes with the first bar on or after its effective date.
CREATE VIEW price AS
WITH basis AS (
  SELECT definition_id, json_extract_string(spec, '$.daily_price_basis') = 'unadjusted' AS raw FROM log.definition_version
  QUALIFY row_number() OVER (PARTITION BY definition_id ORDER BY version DESC) = 1 AND raw IS NOT NULL
), actions AS (
  SELECT a.provider_id, a.listing_id, a.effective_date,
         coalesce(product(a.ratio) FILTER (WHERE a.kind = 'split' AND b.raw), 1) AS ratio,
         coalesce(sum(a.amount) FILTER (WHERE a.kind = 'dividend'), 0) AS paid
  FROM lake.world.corporate_action a
  JOIN basis b ON b.definition_id = a.provider_id
  ANTI JOIN (SELECT version_id FROM lake.world.superseded WHERE table_id = world_table_id('corporate_action')) s ON s.version_id = a.version_id
  WHERE NOT a.retracted AND a.kind IN ('split', 'dividend')
  GROUP BY ALL
), bars AS (
  SELECT r.provider_id, r.listing_id, r.session_date, r.open, r.high, r.low, r.close, r.volume,
         lag(r.session_date) OVER observed AS since, lag(r.close) OVER observed AS before
  FROM raw_bar_latest r JOIN basis b ON b.definition_id = r.provider_id
  WINDOW observed AS (PARTITION BY r.listing_id ORDER BY r.session_date)
), aligned AS (
  SELECT a.provider_id, a.listing_id, r.session_date, a.ratio, a.paid,
         product(a.ratio) OVER (PARTITION BY a.provider_id, a.listing_id, r.session_date
           ORDER BY a.effective_date ROWS BETWEEN 1 FOLLOWING AND UNBOUNDED FOLLOWING) AS later_splits
  FROM actions a ASOF JOIN bars r
    ON a.provider_id = r.provider_id AND a.listing_id = r.listing_id AND a.effective_date <= r.session_date
  WHERE a.effective_date > r.since OR a.effective_date = r.session_date
), applied AS (
  -- A payment is in the shares of its own day, after any same-day split.
  SELECT provider_id, listing_id, session_date, product(ratio) AS split,
         sum(paid / coalesce(later_splits, 1)) AS paid
  FROM aligned GROUP BY ALL
), later AS (
  SELECT provider_id, listing_id, session_date,
         product(split) OVER (PARTITION BY provider_id, listing_id ORDER BY session_date
           ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING) AS shares
  FROM applied WHERE split <> 1
), today AS (
  SELECT m.symbol, c.sector, r.session_date AS day, coalesce(l.shares, 1) AS shares, r.open, r.high, r.low, r.close, r.volume,
         coalesce(a.paid, 0) AS paid, coalesce(a.split, 1) AS split, r.before, r.since
  FROM bars r JOIN market_share m ON m.listing_id = r.listing_id
  LEFT JOIN market_sector c ON c.listing_id = r.listing_id
  LEFT JOIN applied a ON a.provider_id = r.provider_id AND a.listing_id = r.listing_id AND a.session_date = r.session_date
  ASOF LEFT JOIN later l
    ON l.provider_id = r.provider_id AND l.listing_id = r.listing_id AND r.session_date < l.session_date
)
SELECT symbol, sector, day, open / shares AS open, high / shares AS high, low / shares AS low, close / shares AS close,
       volume * shares AS volume, paid / shares AS dividend, split * (close + paid) / before - 1 AS total_return, since FROM today;

-- The preceding session can differ from the preceding observation. The lookup uses the listing's
-- calendar, whose preceding day is computed before selecting the requested date.
CREATE MACRO previous_session(share_symbol, share_day) AS (
  SELECT max(c.prior_day)
  FROM (
    SELECT r.market_id, r.session_date, lag(r.session_date) OVER (PARTITION BY r.market_id ORDER BY r.session_date) AS prior_day
    FROM lake.world.session r
    WHERE NOT r.retracted AND NOT EXISTS
      (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = world_table_id('session') AND s.version_id = r.version_id)
  ) c
  JOIN lake.world.listing l ON l.market_id = c.market_id
  JOIN market_share m ON m.listing_id = l.listing_id
  WHERE m.symbol = share_symbol AND c.session_date = share_day
    AND NOT l.retracted AND NOT EXISTS
      (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = world_table_id('listing') AND s.version_id = l.version_id)
);

CREATE VIEW company AS
SELECT m.symbol, f.former_symbols, l.issuer_name AS name, c.sector, m.first_day, m.last_day,
       CAST(timezone('America/New_York', greatest(l.known_asof, c.known_asof)) AS DATE) AS known_since FROM market_share m
JOIN (SELECT r.listing_id, r.issuer_name, r.known_asof FROM lake.world.listing r WHERE NOT r.retracted
      AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = world_table_id('listing') AND s.version_id = r.version_id)) l
  ON l.listing_id = m.listing_id
LEFT JOIN market_sector c ON c.listing_id = m.listing_id
LEFT JOIN (SELECT p.listing_id, string_agg(DISTINCT p.symbol, ', ' ORDER BY p.symbol) AS former_symbols
           FROM market_alias p JOIN market_share o ON o.listing_id = p.listing_id
           WHERE p.plain <> replace(o.symbol, '-', '.') GROUP BY ALL) f
  ON f.listing_id = m.listing_id;

CREATE VIEW member AS
SELECT substr(n.name, 12) AS list, m.symbol, r.valid_from AS since, r.valid_to AS until FROM lake.world.universe_member r
JOIN log.definition_lineage n ON n.definition_id = r.universe_id AND n.family = 'universe' AND starts_with(n.name, 'index-list/')
JOIN market_share m ON m.listing_id = r.listing_id
WHERE NOT r.retracted
  AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = world_table_id('universe_member') AND s.version_id = r.version_id);

-- The filings of the public source alone, never a document a person brought. Each is kept under the symbol its company
-- was asked for by on the day it was fetched, an old filing too, so the share that had that symbol on that day is the
-- company, and its symbol today is read from there. Empty where the day is not kept, or the share has no symbol any more.
-- What the SEC accepts from 17:30 on it dates, and shows, on its next working day, save the few forms it shows that evening
-- and dates the same: so the later of the day it was accepted and the day it is dated is the one it was public.
-- `known_day` is the first session at whose close it was public: from the moment it was accepted, or from 06:00 in New
-- York on the day it is dated where that is later; with a date alone, from that day's end. Empty until such a session is
-- held here.
CREATE VIEW filing AS
WITH dated AS (
  SELECT r.version_id, r.entity_id, r.document_type AS form, r.report_period_end AS period_end, r.title, r.accepted_at, r.published_at,
         r.published_precision = 'DATE' AS a_date_alone, CAST(timezone('America/New_York', r.retrieved_at) AS DATE) AS fetched,
         CAST(timezone('America/New_York', r.accepted_at) AS DATE) AS accepted,
         CAST(timezone(if(r.published_precision = 'DATE', 'UTC', 'America/New_York'), r.published_at) AS DATE) AS shown
  FROM lake.world.evidence_doc r
  JOIN log.definition_lineage n ON n.definition_id = r.provider_id AND n.family = 'provider' AND n.name = 'SEC_EDGAR'
  WHERE NOT r.retracted
    AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = world_table_id('evidence_doc') AND s.version_id = r.version_id)
), filed AS (
  SELECT *, greatest(accepted, shown) AS public_day,
         CASE WHEN accepted_at IS NULL AND a_date_alone THEN timezone('America/New_York', shown + INTERVAL 1 DAY)
              WHEN shown > accepted THEN timezone('America/New_York', shown + INTERVAL 6 HOUR)
              ELSE coalesce(accepted_at, published_at) END AS public_at
  FROM dated
), closing AS (
  SELECT r.session_date, max(r.close_utc) AS closed_at FROM lake.world.session r
  WHERE NOT r.retracted AND r.close_utc IS NOT NULL
    AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = world_table_id('session') AND s.version_id = r.version_id)
  GROUP BY ALL
)
SELECT CASE WHEN f.fetched IS NOT NULL AND a.listing_id IS NULL THEN f.entity_id WHEN a.held THEN m.symbol END AS symbol,
       f.form, f.public_day, c.session_date AS known_day, f.period_end, f.title
FROM filed f ASOF LEFT JOIN closing c ON c.closed_at >= f.public_at
LEFT JOIN LATERAL (
  SELECT listing_id, valid_from, f.fetched BETWEEN valid_from AND coalesce(valid_to, DATE '9999-12-31') AS held
  FROM market_alias WHERE plain = replace(f.entity_id, '-', '.')
) a ON true LEFT JOIN market_share m ON m.listing_id = a.listing_id
WHERE f.public_day IS NOT NULL
QUALIFY row_number() OVER (PARTITION BY f.version_id ORDER BY a.held DESC NULLS LAST, a.valid_from DESC, a.listing_id) = 1;
