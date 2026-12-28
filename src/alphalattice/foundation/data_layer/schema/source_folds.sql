-- How one kept file's rows, `brought`, are folded into what stands (sources.sql), a statement a form and in the order of
-- source_tables.FORMS. The files are folded in the order they were kept: the same figures read again change nothing, other
-- figures stand from their own reading on, and what is only told beside them is the newest. What came
-- with a split is a split's alone to change, and so with a dividend.
MERGE INTO kept_price k USING brought b
ON k.source = b.provider AND k.market = b.market AND k.symbol = b.source_id AND k.day = b.date AND k.closed_at = b.closed_at
WHEN MATCHED AND (k.ended_at IS NOT NULL OR (k.open, k.high, k.low, k.close, k.volume, k.prices_are, k.currency)
             IS DISTINCT FROM (b.open, b.high, b.low, b.close, b.volume, b.prices_are, b.currency))
THEN UPDATE SET open = b.open, high = b.high, low = b.low, close = b.close, volume = b.volume, volume_unit = b.volume_unit, currency = b.currency,
                prices_are = b.prices_are, public_at = b.public_at, beside = b.beside, since = b.fetched_at, corrected = true, ended_at = NULL
WHEN MATCHED AND (k.volume_unit, k.public_at, k.beside) IS DISTINCT FROM (b.volume_unit, b.public_at, b.beside)
THEN UPDATE SET volume_unit = b.volume_unit, public_at = b.public_at, beside = b.beside
WHEN NOT MATCHED THEN INSERT VALUES (
  b.provider, b.market, b.source_id, b.date, b.closed_at, b.open, b.high, b.low, b.close, b.volume, b.volume_unit, b.currency, b.prices_are,
  b.public_at, b.beside, b.fetched_at, b.fetched_at, false, NULL);

MERGE INTO kept_action k USING brought b
ON k.source = b.provider AND k.market = b.market AND k.symbol = b.source_id AND k.day = b.date
WHEN MATCHED AND (k.split_ended_at IS NOT NULL OR k.split IS DISTINCT FROM b.split_ratio)
THEN UPDATE SET split = b.split_ratio, split_since = b.fetched_at, split_ended_at = NULL,
                corrected = k.corrected OR k.split IS NOT NULL,
                public_at = greatest(k.public_at, b.public_at), beside_split = b.beside
WHEN MATCHED AND (k.public_at, k.beside_split) IS DISTINCT FROM (b.public_at, b.beside) THEN UPDATE SET public_at = b.public_at, beside_split = b.beside
WHEN NOT MATCHED THEN INSERT VALUES (
  b.provider, b.market, b.source_id, b.date, b.split_ratio, NULL, NULL, b.public_at, b.beside, NULL, b.fetched_at, NULL, false, NULL, NULL);

MERGE INTO kept_action k USING brought b
ON k.source = b.provider AND k.market = b.market AND k.symbol = b.source_id AND k.day = b.date
WHEN MATCHED AND (k.dividend_ended_at IS NOT NULL OR (k.dividend, k.currency) IS DISTINCT FROM (b.amount, b.currency))
THEN UPDATE SET dividend = b.amount, currency = b.currency, dividend_since = b.fetched_at, dividend_ended_at = NULL,
                corrected = k.corrected OR k.dividend IS NOT NULL,
                public_at = greatest(k.public_at, b.public_at), beside_dividend = b.beside
WHEN MATCHED AND (k.public_at, k.beside_dividend) IS DISTINCT FROM (b.public_at, b.beside) THEN UPDATE SET public_at = b.public_at, beside_dividend = b.beside
WHEN NOT MATCHED THEN INSERT VALUES (
  b.provider, b.market, b.source_id, b.date, NULL, b.amount, b.currency, b.public_at, NULL, b.beside, NULL, b.fetched_at, false, NULL, NULL);

MERGE INTO kept_value k USING brought b
ON k.source = b.provider AND k.symbol = b.source_id AND k.day = b.date AND k.public_at = b.public_at
WHEN MATCHED AND (k.value, k.unit, k.currency) IS DISTINCT FROM (b.actual, b.unit, b.currency)
THEN UPDATE SET value = b.actual, unit = b.unit, currency = b.currency, beside = b.beside, since = b.fetched_at, corrected = true
WHEN MATCHED AND k.beside IS DISTINCT FROM b.beside THEN UPDATE SET beside = b.beside
WHEN NOT MATCHED THEN INSERT VALUES (
  b.provider, b.source_id, b.date, b.public_at, b.actual, b.unit, b.currency, b.beside, b.fetched_at, false);
