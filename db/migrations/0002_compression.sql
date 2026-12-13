-- +goose Up
-- Enable compression after historical bulk loading.

ALTER TABLE kr_minute_bars SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'venue, symbol',
    timescaledb.compress_orderby = 'time_utc'
);
SELECT add_compression_policy('kr_minute_bars', INTERVAL '30 days', if_not_exists => TRUE);

ALTER TABLE us_minute_bars SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'symbol',
    timescaledb.compress_orderby = 'time_utc'
);
SELECT add_compression_policy('us_minute_bars', INTERVAL '30 days', if_not_exists => TRUE);
