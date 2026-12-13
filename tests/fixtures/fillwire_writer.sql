-- Synthetic rows using fillwire@bded019's INSERT column lists and conflict keys.
INSERT INTO kr_minute_bars
    (venue, symbol, time_utc, session_date, open, high, low, close, volume, value,
     value_reason, value_basis, session_segment, source, adjustment, venue_pure,
     batch_id, fetched_at)
VALUES
    ('KRX', '000001', '2024-03-11 00:00Z', '2024-03-11', 1, 2, 1, 2, 3, 5,
     NULL, 'KIS_ACML_DIFF', 'KRX_REGULAR', 'KIS', 'RAW', TRUE,
     'synthetic-backfill', '2024-03-11 01:00Z')
ON CONFLICT (venue, symbol, time_utc, source) DO NOTHING;

INSERT INTO us_minute_bars
    (venue, symbol, time_utc, session_date, open, high, low, close, volume,
     session_segment, source, batch_id, fetched_at)
VALUES
    ('NASD', 'SYNTH', '2024-03-11 13:30Z', '2024-03-11', 1, 2, 1, 2, 3,
     'US_REGULAR', 'KIS', 'synthetic-backfill', '2024-03-11 14:30Z')
ON CONFLICT (symbol, time_utc, source) DO NOTHING;

INSERT INTO backfill_manifest
    (source, tr_id, symbol, venue, day, status, reason, rows, rows_inserted,
     calls, pages, rows_raw, rows_other_date, oldest_date_any, end_reason,
     first_bar, last_bar, segments, null_value, skipped_invalid, sha256,
     bytes, params, adjustment_basis, batch_id, fetched_at)
VALUES
    ('KIS', 'synthetic', '000001', 'KRX', '2024-03-11', 'ok', NULL, 1, 1,
     1, 1, 1, 0, '2024-03-11', 'synthetic',
     '2024-03-11 00:00Z', '2024-03-11 00:00Z', '{}', 0, 0, NULL,
     NULL, '{}', 'RAW', 'synthetic-backfill', '2024-03-11 01:00Z');
