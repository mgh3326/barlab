-- +goose Up
-- Enable compression after historical bulk loading.
ALTER TABLE crypto_minute_bars SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'venue, market, symbol',
    timescaledb.compress_orderby = 'time_utc'
);
SELECT add_compression_policy('crypto_minute_bars', INTERVAL '30 days', if_not_exists => TRUE);
