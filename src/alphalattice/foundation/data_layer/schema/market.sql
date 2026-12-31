-- The market in a person's words, defined in the reading process alone, which holds the log and the catalog (reading.py).
-- Three views an agent's statement reads (sql_read.py), beside a declared table's own (schema/tables), each naming a share
-- by the symbol it trades under today, or last did, for all its days. None holds an id, a provider, a clock or a version.
-- What each column is, in a line, stands in surface.json.
CREATE VIEW market_alias AS
SELECT p.listing_id, p.symbol, replace(p.symbol, '-', '.') AS plain, p.valid_from, p.valid_to, p.known_asof, p.version_id,
       n.name IN ('display', 'asked-name') AS shown, n.name = 'asked-name' AS asked FROM lake.world.provider_symbol p
JOIN log.definition_lineage n ON n.definition_id = p.provider_id AND n.family = 'provider' AND n.name <> 'alphalattice-0.2.7-listing'
WHERE NOT p.retracted
  AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = world_table_id('provider_symbol') AND s.version_id = p.version_id);

-- What the file of each market here says of it, by the exchange's newest name: declared_market is written from
-- alphalattice.markets. The table is read once, since each mention of it is a scan to plan.
CREATE VIEW market_named AS
SELECT r.market_id, d.market, d.zone, d.of_the_unnamed, d.quote_scale, d.reach, d.day_ends, d.price_basis FROM (
  SELECT market_id, arg_max(mic, known_asof) AS mic FROM lake.world.market WHERE NOT retracted GROUP BY market_id
) r JOIN declared_market d ON d.mic = r.mic;

CREATE VIEW market_quote_terms AS
SELECT l.listing_id, l.currency, n.zone, n.quote_scale, n.reach, n.day_ends, n.price_basis
FROM lake.world.listing l LEFT JOIN market_named n ON n.market_id = l.market_id
WHERE NOT l.retracted
  AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = world_table_id('listing') AND s.version_id = l.version_id)
QUALIFY row_number() OVER (PARTITION BY l.listing_id ORDER BY l.known_asof DESC, l.version_id DESC) = 1;

-- The days a listing has prices on. Where two providers hold some, the one in use is the one that named the listing last,
-- as a strategy's judge takes it.
CREATE VIEW market_extent AS
SELECT b.listing_id, b.provider_id AS source, b.first_day, b.last_day FROM (
  SELECT listing_id, provider_id, min(session_date) AS first_day, max(session_date) AS last_day FROM raw_bar_latest GROUP BY ALL) b
LEFT JOIN (SELECT p.listing_id, p.provider_id, max(p.valid_from) AS named FROM lake.world.provider_symbol p
           ANTI JOIN (SELECT version_id FROM lake.world.superseded WHERE table_id = world_table_id('provider_symbol')) s ON s.version_id = p.version_id
           WHERE NOT p.retracted GROUP BY ALL) p ON p.listing_id = b.listing_id AND p.provider_id = b.provider_id
QUALIFY row_number() OVER (PARTITION BY b.listing_id ORDER BY p.named DESC NULLS LAST, b.last_day DESC, b.provider_id) = 1;

CREATE VIEW market_member AS
SELECT n.name AS list, r.listing_id, r.valid_from, r.valid_to FROM lake.world.universe_member r
JOIN log.definition_lineage n ON n.definition_id = r.universe_id AND n.family = 'universe' AND contains(n.name, '/')
WHERE NOT r.retracted
  AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = world_table_id('universe_member') AND s.version_id = r.version_id);

-- A share is a listing under its display symbol. Where two have had one symbol, it is the one its source gives it to
-- today: an ended name yields to one that stands, and an earlier one to a later, before either has a price. A company
-- that was asked about has a listing of its own, shown until a list that holds the company has a price of its own for it:
-- from then on the list's is, however far its prices reach, and still is after the list let the company go while no later
-- price was asked for.
CREATE VIEW market_present AS
SELECT symbol, listing_id, source, first_day, last_day FROM (
SELECT s.symbol, s.listing_id, d.source, d.first_day, d.last_day, s.known_asof, coalesce(q.stands, true) AS stands,
       coalesce(q.since, s.valid_from) AS since, s.asked,
       bool_or(g.listing_id IS NOT NULL) OVER (PARTITION BY s.symbol) AS listed,
       max(d.last_day) FILTER (NOT s.asked) OVER (PARTITION BY s.symbol) AS listed_to FROM (
  SELECT * FROM market_alias WHERE shown
  QUALIFY row_number() OVER (PARTITION BY listing_id ORDER BY known_asof DESC, valid_from DESC, version_id DESC) = 1
) s LEFT JOIN (SELECT listing_id, plain, max(valid_from) AS since, bool_or(valid_to IS NULL) AS stands
               FROM market_alias WHERE NOT shown GROUP BY ALL) q ON q.listing_id = s.listing_id AND q.plain = s.plain
LEFT JOIN market_extent d ON d.listing_id = s.listing_id
LEFT JOIN (SELECT DISTINCT listing_id FROM market_member WHERE valid_to IS NULL) g ON g.listing_id = s.listing_id
) QUALIFY row_number() OVER (PARTITION BY symbol ORDER BY asked AND last_day IS NOT NULL AND (listed_to IS NULL OR NOT listed AND last_day > listed_to) DESC,
                             asked, stands DESC, since DESC, known_asof DESC, last_day DESC NULLS LAST, listing_id) = 1;

-- A company's days, a listing a piece: with no older prices here, the workspace's own listing and no more. Once a named
-- list has brought some, market_past.sql says instead which pieces a company has.
CREATE VIEW market_piece AS
SELECT symbol, listing_id, source, first_day, last_day, true AS own, CAST(NULL AS VARCHAR[]) AS tickers, CAST(NULL AS DATE) AS since,
       CAST(NULL AS DATE) AS before, listing_id AS share FROM market_present;

-- Each company by the listing that names it: the workspace's own, else the last of its older ones.
CREATE VIEW market_share AS
SELECT symbol, share AS listing_id, min(first_day) AS first_day, max(last_day) AS last_day FROM market_piece GROUP BY ALL;

-- What the sources said comes over a workspace at a time, as each is first opened (company_sectors_move.py). Until then
-- a company of its reads as the release before left it.
CREATE VIEW market_sector AS
SELECT listing_id, sector, known_asof FROM company_sector_latest
QUALIFY row_number() OVER (PARTITION BY listing_id ORDER BY observed_at DESC) = 1
UNION ALL
SELECT r.listing_id, r.sector_code AS sector, r.known_asof FROM lake.world.sector r
WHERE NOT r.retracted AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = world_table_id('sector') AND s.version_id = r.version_id)
  AND NOT EXISTS (SELECT 1 FROM company_sector_latest c WHERE c.listing_id = r.listing_id)
QUALIFY row_number() OVER (PARTITION BY r.listing_id ORDER BY r.valid_from DESC) = 1;

-- The adjacent closes cannot prove that this action was applied. The two filed closes agree
-- with the served closes before it, while the reported ratio raises both by 11.8 percent.
CREATE VIEW market_trade_close_dispute AS
SELECT DISTINCT a.listing_id, a.provider_id, m.symbol, a.effective_date, a.ratio
FROM corporate_action_versions a
JOIN market_alias m ON m.listing_id = a.listing_id AND m.shown AND m.symbol = 'IP'
JOIN log.definition_lineage p ON p.definition_id = a.provider_id AND p.family = 'provider' AND p.name = 'yfinance'
JOIN log.definition_version v USING (definition_id)
WHERE a.visible_to IS NULL AND NOT a.retracted AND a.kind = 'split'
  AND a.effective_date = DATE '2026-12-07' AND a.ratio = 1.118
QUALIFY row_number() OVER (PARTITION BY a.listing_id, a.provider_id ORDER BY v.version DESC) = 1
  AND json_extract_string(v.spec, '$.daily_price_basis') = 'split_adjusted';

-- A provider's definition says what its prices carry (`daily_price_basis`), never guessed from a jump. A later split
-- changes only unadjusted prices, and only once a price has come in on or after the split. The return spans consecutive
-- observations. Each action goes with the first bar on or after its effective date. `close_as_traded` puts every later
-- split held here back into a price the provider adjusted, with an empty value before a disputed split.
-- Ratios are multiplied and dividends added in an order given here: in the engine's own the last bit changes by the run.
CREATE VIEW price AS
WITH piece AS MATERIALIZED (SELECT *, dense_rank() OVER (ORDER BY symbol) AS place FROM market_piece
), basis AS (
  SELECT definition_id, json_extract_string(spec, '$.daily_price_basis') AS basis_name,
         basis_name = 'unadjusted' AS raw FROM log.definition_version
  QUALIFY row_number() OVER (PARTITION BY definition_id ORDER BY version DESC) = 1 AND raw IS NOT NULL
), actions AS (
  SELECT a.provider_id, m.place, a.effective_date,
         coalesce(product(a.ratio ORDER BY a.ratio) FILTER (WHERE a.kind = 'split' AND b.raw), 1) AS ratio,
         coalesce(product(a.ratio ORDER BY a.ratio) FILTER (WHERE a.kind = 'split' AND NOT b.raw), 1) AS taken,
         coalesce(sum(a.amount ORDER BY a.amount) FILTER (WHERE a.kind = 'dividend'), 0) AS paid
  FROM lake.world.corporate_action a
  JOIN basis b ON b.definition_id = a.provider_id
  JOIN piece m ON m.listing_id = a.listing_id AND a.provider_id = m.source
    AND a.effective_date >= coalesce(m.since, a.effective_date) AND a.effective_date < coalesce(m.before, DATE '9999-12-31')
  ANTI JOIN (SELECT version_id FROM lake.world.superseded WHERE table_id = world_table_id('corporate_action')) s ON s.version_id = a.version_id
  WHERE NOT a.retracted AND a.kind IN ('split', 'dividend')
  GROUP BY ALL
), bars AS (
  SELECT r.listing_id, r.provider_id, m.place, r.session_date, r.open, r.high, r.low, r.close, r.volume,
         terms.currency, terms.quote_scale, terms.reach,
         CASE WHEN terms.day_ends = 'midnight' THEN terms.price_basis ELSE b.basis_name END AS price_basis,
         lag(r.session_date) OVER observed AS since, lag(r.close) OVER observed AS before
  FROM raw_bar_latest r LEFT JOIN basis b ON b.definition_id = r.provider_id
  JOIN piece m ON m.listing_id = r.listing_id AND r.provider_id = m.source
    AND r.session_date < coalesce(m.before, DATE '9999-12-31')
  LEFT JOIN market_quote_terms terms ON terms.listing_id = r.listing_id
  WHERE b.definition_id IS NOT NULL OR terms.day_ends = 'midnight'
  WINDOW observed AS (PARTITION BY m.place ORDER BY r.session_date)
), aligned AS (
  SELECT a.provider_id, a.place, a.effective_date, r.session_date, a.ratio, a.taken, a.paid,
         product(a.ratio) OVER (PARTITION BY a.provider_id, a.place, r.session_date
           ORDER BY a.effective_date ROWS BETWEEN 1 FOLLOWING AND UNBOUNDED FOLLOWING) AS later_splits
  FROM actions a ASOF JOIN bars r
    ON a.provider_id = r.provider_id AND a.place = r.place AND a.effective_date <= r.session_date
  WHERE a.effective_date > r.since OR a.effective_date = r.session_date
), applied AS (
  -- A payment is in the shares of its own day, after any same-day split.
  SELECT provider_id, place, session_date, product(ratio ORDER BY effective_date) AS split,
         product(taken ORDER BY effective_date) AS taken,
         sum(paid / coalesce(later_splits, 1) ORDER BY effective_date) AS paid
  FROM aligned GROUP BY ALL
), later AS (
  SELECT provider_id, place, session_date, product(split) OVER onwards AS shares, product(taken) OVER onwards AS taken
  FROM applied WHERE split <> 1 OR taken <> 1
  WINDOW onwards AS (PARTITION BY provider_id, place ORDER BY session_date ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING)
), today AS (
  SELECT r.listing_id, r.provider_id, m.symbol, c.sector, r.session_date AS day, coalesce(l.shares, 1) AS shares,
         coalesce(l.taken, 1) AS taken, r.open, r.high, r.low, r.close, r.volume,
         coalesce(a.paid, 0) AS paid, coalesce(a.split, 1) AS split, r.before, r.since,
         r.currency, r.quote_scale, r.reach, r.price_basis
  FROM bars r JOIN (SELECT DISTINCT place, symbol, share FROM piece) m ON m.place = r.place
  LEFT JOIN market_sector c ON c.listing_id = m.share
  LEFT JOIN applied a ON a.provider_id = r.provider_id AND a.place = r.place AND a.session_date = r.session_date
  ASOF LEFT JOIN later l
    ON l.provider_id = r.provider_id AND l.place = r.place AND r.session_date < l.session_date
)
SELECT symbol, sector, day, open / shares AS open, high / shares AS high, low / shares AS low, close / shares AS close,
       volume * shares AS volume, paid / shares AS dividend,
       CASE WHEN reach IS DISTINCT FROM 'asked about' THEN split * (close + paid) / before - 1 END AS total_return, since,
       CASE WHEN (price_basis IS NULL OR price_basis NOT IN ('indicative', 'vendor_chain')) AND NOT EXISTS (
         SELECT 1 FROM market_trade_close_dispute d
         WHERE d.listing_id = today.listing_id AND d.provider_id = today.provider_id AND day < d.effective_date
       ) THEN close * taken END AS close_as_traded,
       currency, quote_scale, price_basis FROM today;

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
WITH piece AS MATERIALIZED (SELECT * FROM market_piece
), share AS (
  SELECT symbol, share, min(first_day) AS first_day, max(last_day) AS last_day, flatten(list(tickers)) AS tickers FROM piece GROUP BY ALL
)
SELECT m.symbol, f.former_symbols, l.issuer_name AS name, c.sector, m.first_day, m.last_day,
       CAST(timezone(z.zone, greatest(l.known_asof, c.known_asof)) AS DATE) AS known_since FROM share m
JOIN (SELECT r.listing_id, r.market_id, r.issuer_name, r.known_asof FROM lake.world.listing r WHERE NOT r.retracted
      AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = world_table_id('listing') AND s.version_id = r.version_id)) l
  ON l.listing_id = m.share
LEFT JOIN market_named z ON z.market_id = l.market_id
LEFT JOIN market_sector c ON c.listing_id = m.share
LEFT JOIN (SELECT symbol, string_agg(DISTINCT named, ', ' ORDER BY named) AS former_symbols FROM (
             SELECT o.symbol, p.symbol AS named FROM market_alias p JOIN share o ON o.share = p.listing_id WHERE NOT starts_with(p.symbol, 'filing/')
             UNION ALL SELECT symbol, unnest(tickers) FROM share
           ) WHERE replace(named, '-', '.') <> replace(symbol, '-', '.') GROUP BY ALL) f
  ON f.symbol = m.symbol;

CREATE VIEW member AS
SELECT substr(r.list, 12) AS list, m.symbol, r.valid_from AS since, r.valid_to AS until FROM market_member r
JOIN market_share m ON m.listing_id = r.listing_id WHERE starts_with(r.list, 'index-list/');

-- Each market's sessions with the moment each closed, a half day's own: the first one at or after a moment is the first at
-- whose close that moment's news was public. The exchanges of one file share its sessions, whichever of them brought one.
-- Those of the market that a listing naming none is of stand once more under no market_id.
CREATE VIEW market_close AS
SELECT unnest(any_value(n.sharing)) AS market_id, r.session_date, max(r.close_utc) AS closed_at FROM lake.world.session r
JOIN (SELECT market_id, market, list(market_id) OVER (PARTITION BY market) || if(of_the_unnamed, [NULL::UUID], []) AS sharing
      FROM market_named) n ON n.market_id = r.market_id
WHERE NOT r.retracted AND r.close_utc IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM lake.world.superseded s WHERE s.table_id = world_table_id('session') AND s.version_id = r.version_id)
GROUP BY n.market, r.session_date;
