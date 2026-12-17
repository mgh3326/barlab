import argparse
import hashlib
import json
import subprocess
import sys
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from barlab.confluence import study
from barlab.minute_store.binance_archive import Shard


def archive_fixture(root: Path):
    shard = Shard("USDT", "BTCUSDT", "2020-12")
    path = root / shard.key
    path.parent.mkdir(parents=True)
    start = datetime(2020, 12, 9, tzinfo=UTC)
    rows = []
    for minute in range(60 * 60):
        timestamp = int((start + timedelta(minutes=minute)).timestamp() * 1000)
        price = 100 if minute < 60 else 104 if minute < 120 else 110
        rows.append(
            f"{timestamp},{price},{price + 1},{price - 1},{price},1,"
            f"{timestamp + 59999},{price},1,0,0,0\n"
        )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("bars.csv", "".join(rows))
    record = {
        "kind": "klines_1m",
        "path": shard.key,
        "market": shard.market,
        "symbol": shard.symbol,
        "period": shard.period,
        "url": shard.url,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "rows": len(rows),
    }
    (root / "binance/manifest.jsonl").write_text(json.dumps(record) + "\n")
    return record


def test_refused_test_window_never_opens_archive_or_creates_output(
    tmp_path, monkeypatch
):
    def fail(*args, **kwargs):
        pytest.fail("archive read before TEST authorization")

    monkeypatch.setattr(study, "archive_index", fail)
    args = argparse.Namespace(
        window="test",
        test_look=None,
        manifest=tmp_path / "missing.json",
        archive_root=tmp_path / "unreadable",
        out=tmp_path / "out",
    )
    with pytest.raises(ValueError, match="sealed"):
        study.run(args)
    assert not args.out.exists()


def test_test_look_requires_matching_sealed_manifest_and_utc_date(
    tmp_path, monkeypatch
):
    class Earlier(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2027, 1, 1, 23, 59, tzinfo=UTC)

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2027, 1, 2, tzinfo=UTC)

    manifest = {
        "manifest_format": "experiment-manifest/v1",
        "hypothesis_id": "H-confluence-9258",
        "status": "sealed",
        "splits": {"test": {"period": ["2026-07-01", "2026-12-31"]}},
        "hashes": {
            "prereg_sha256": hashlib.sha256(study.PRE_REG.read_bytes()).hexdigest()
        },
    }
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    digest = study.canonical_sha256(manifest)
    monkeypatch.setattr(study, "datetime", Earlier)
    with pytest.raises(ValueError, match="sealed"):
        study.authorize_window("test", digest, path)
    monkeypatch.setattr(study, "datetime", Later)
    assert study.authorize_window("test", digest, path) == manifest
    with pytest.raises(ValueError, match="matching"):
        study.authorize_window("test", "0" * 64, path)
    manifest["status"] = "draft"
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="matching"):
        study.authorize_window("test", study.canonical_sha256(manifest), path)


def test_bucket_classification_excludes_unknown_context():
    frame = pl.DataFrame(
        {
            "direction": ["bull", "bull", "bear", "bear", "bull"],
            "trend_structure_1d": ["range", "up", "up", "down", None],
            "trend_sma_1d": ["range", "up", "up", "down", None],
            "trend_structure_1w": ["range", "up", "up", "down", None],
            "trend_sma_1w": ["range", "up", "up", "down", None],
            "in_htf_zone": [False, False, True, True, True],
        }
    )
    assert study.classify(frame)["bucket_trend_structure_1d"].to_list() == [
        "B0",
        "B1",
        "B2",
        "B3",
        None,
    ]


def test_week_bootstrap_and_test_verdict_require_both_groups():
    rows = []
    for i in range(40):
        for bucket, net in (
            ("B0", -0.05 + 0.001 * (i % 3)),
            ("B3", 0.3 + 0.001 * (i % 3)),
        ):
            rows.append(
                {
                    "tf": "1h",
                    "outcome_status": "closed",
                    "bucket": bucket,
                    "decision_at": datetime(2024, 1, 1, tzinfo=UTC)
                    + timedelta(weeks=i),
                    "net_r": net,
                }
            )
    frame = pl.DataFrame(rows)
    intervals, _ = study._bootstrap(frame, "bucket", "1h")
    b0 = frame.filter(pl.col("bucket") == "B0")["net_r"].to_list()
    b3 = frame.filter(pl.col("bucket") == "B3")["net_r"].to_list()
    assert intervals["B3"][0] > 0
    assert intervals["B3-B0"][0] > 0.34
    assert study.test_verdict(b0, b3, intervals, 9, 2) == "SUPPORTED"
    assert study.test_verdict(b0[:29], b3, intervals, 9, 2) == "INCONCLUSIVE"
    assert study.test_verdict(b0, b3, intervals, 1, 2) == "NOT_SUPPORTED"


def test_archive_snapshot_and_missing_minute(tmp_path):
    archive_fixture(tmp_path)
    records = study.archive_index(tmp_path)
    inventory = study.dataset_manifest(tmp_path, records)
    assert inventory["symbols"] == [
        {
            "symbol": "BTCUSDT",
            "first_bar": "2020-12-09T00:00:00+00:00",
            "last_bar": "2020-12-11T11:59:00+00:00",
        }
    ]
    minutes = study.read_shard(tmp_path, records[0])
    assert study._aggregate(minutes, "1h", 60).height == 60
    missing = minutes.filter(pl.col("time") != datetime(2020, 12, 9, 0, 30, tzinfo=UTC))
    assert study._aggregate(missing, "1h", 60).height == 59


def test_dev_reader_never_opens_later_window_shards(tmp_path, monkeypatch):
    record = archive_fixture(tmp_path)
    later = dict(record, period="2026-07", path="binance/klines_1m/BTCUSDT/2026-07.zip")
    opened = []
    reader = study.read_shard

    def tracked(root, shard):
        opened.append(shard["period"])
        if shard["period"] == "2026-07":
            pytest.fail("opened a TEST shard during DEV")
        return reader(root, shard)

    monkeypatch.setattr(study, "read_shard", tracked)
    study._hours_for_symbol(tmp_path, [record, later], "BTCUSDT", "dev")
    assert opened == ["2020-12"]


def test_window_boundaries_apply_purge_and_gap_to_events(monkeypatch):
    start, end = study.WINDOWS["dev"]
    assert study.GAP >= timedelta(hours=48 * 4)
    assert study.PURGE >= timedelta(hours=48 * 4)
    times = [
        start + study.GAP - timedelta(minutes=1),
        start + study.GAP,
        end - study.PURGE - study.GAP - timedelta(minutes=1),
        end - study.PURGE - study.GAP,
    ]
    records = []
    for moment in times:
        record = dict.fromkeys(study.events.EVENT_SCHEMA)
        record.update(
            symbol="BTCUSDT",
            market="crypto",
            tf="1h",
            evidence_type="fvg",
            direction="bull",
            decision_at=moment,
            available_at=moment,
            invalidation=90.0,
        )
        records.append(record)
    found = pl.DataFrame(records, schema=study.events.EVENT_SCHEMA)
    monkeypatch.setattr(study.events, "build_events", lambda *args, **kwargs: found)
    hours = pl.DataFrame(
        schema={
            "symbol": pl.String,
            "time": pl.Datetime("us", "UTC"),
            **{
                name: pl.Float64
                for name in ("open", "high", "low", "close", "volume", "value")
            },
        }
    )
    result = study.analyze_hours(hours, "dev")
    assert result["available_at"].to_list() == times[1:3]


def test_cli_smoke_on_offline_archive(tmp_path):
    root, output = tmp_path / "archive", tmp_path / "runs"
    archive_fixture(root)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "barlab.confluence.study",
            "--window",
            "dev",
            "--archive-root",
            str(root),
            "--out",
            str(output),
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert (output / "dev/outcomes.parquet").is_file()
    outcomes = pl.read_parquet(output / "dev/outcomes.parquet")
    assert outcomes.filter(pl.col("outcome_status") == "closed").height > 0
    entered = outcomes.filter(pl.col("entry_at").is_not_null())
    assert (entered["entry_at"] >= entered["available_at"]).all()
    summary = (output / "dev/summary.md").read_text()
    assert "trend_structure_1d" in summary and "no TEST verdict" in summary
    assert "TEST verdict:" not in summary
    table = summary.split("### trend_structure_1d", 1)[1].strip().split("\n\n", 1)[0]
    assert "| 1h | B3 |" in table and "| 4h | B3 |" in table
    baseline = summary.split("Synthetic null baseline", 1)[1].split(
        "### trend_sma_1d", 1
    )[0]
    for tf in ("1h", "4h"):
        for bucket in ("B0", "B1", "B2", "B3"):
            assert f"| {tf} | {bucket} |" in baseline


def test_week_bootstrap_does_not_hide_resamples_with_empty_buckets():
    frame = pl.DataFrame(
        [
            {
                "tf": "1h",
                "outcome_status": "closed",
                "bucket": "B0",
                "net_r": 0.0,
                "decision_at": datetime(2024, 1, 1, tzinfo=UTC),
            },
            {
                "tf": "1h",
                "outcome_status": "closed",
                "bucket": "B3",
                "net_r": 1.0,
                "decision_at": datetime(2024, 1, 8, tzinfo=UTC),
            },
        ]
    )
    intervals, _ = study._bootstrap(frame, "bucket", "1h")
    assert intervals["B3-B0"] == (None, None)


@pytest.mark.parametrize("kind", ["fvg", "order_block"])
@pytest.mark.parametrize("genuine_touches", [False, True])
def test_primary_events_and_htf_context_exclude_translated_controls(
    monkeypatch, kind, genuine_touches
):
    moment = datetime(2020, 12, 9, 2, tzinfo=UTC)
    hours = pl.DataFrame(
        [
            {
                "symbol": "X",
                "time": moment + timedelta(hours=i),
                "open": 95.0,
                "high": 96.0,
                "low": 94.0,
                "close": 95.0,
                "volume": 1.0,
                "value": 95.0,
            }
            for i in (-2, -1, 0, 1)
        ]
    )

    def item(tf, detector, lo, hi, at):
        return {
            "symbol": "X",
            "market": "crypto",
            "tf": tf,
            "evidence_type": kind,
            "direction": "bull",
            "decision_at": at,
            "available_at": at,
            "zone_lo": lo,
            "zone_hi": hi,
            "invalidation": 89.0,
            "detector": detector,
        }

    real = item("1h", kind, 98.0, 102.0, moment)
    control = item("1h", kind + "_control", 93.0, 97.0, moment)
    htf_real = item(
        "1d",
        kind,
        93.0 if genuine_touches else 98.0,
        97.0 if genuine_touches else 102.0,
        moment - timedelta(days=1),
    )
    htf_control = item("1d", kind + "_control", 93.0, 97.0, moment - timedelta(days=1))

    def zone(event):
        return {
            "symbol": event["symbol"],
            "tf": event["tf"],
            "zone_kind": kind,
            "direction": event["direction"],
            "available_at": event["available_at"],
            "zone_lo": event["zone_lo"],
            "zone_hi": event["zone_hi"],
            "invalidation": event["invalidation"],
        }

    def detect(bars, *, market, tf):
        if tf == "1h":
            return study.events.TimeframeDetection([real, control], [])
        if tf == "1d":
            return study.events.TimeframeDetection(
                [htf_real, htf_control], [zone(htf_real), zone(htf_control)]
            )
        return study.events.TimeframeDetection([], [])

    monkeypatch.setattr(study.events, "detect_timeframe_events", detect)
    result = study.analyze_hours(hours, "dev")
    assert result["detector"].to_list() == [kind]
    assert result["in_htf_zone"].to_list() == [genuine_touches]


def test_validation_reader_includes_causal_prewindow_history(monkeypatch, tmp_path):
    records = [
        {"symbol": "BTCUSDT", "period": "2024-03"},
        {"symbol": "BTCUSDT", "period": "2024-04"},
    ]

    def read(root, record):
        start = (
            datetime(2024, 3, 31, 23, tzinfo=UTC)
            if record["period"] == "2024-03"
            else datetime(2024, 4, 1, tzinfo=UTC)
        )
        return pl.DataFrame(
            [
                {
                    "symbol": "BTCUSDT",
                    "time": start + timedelta(minutes=i),
                    "open": 100.0,
                    "high": 101.0,
                    "low": 99.0,
                    "close": 100.0,
                    "volume": 1.0,
                    "value": 100.0,
                }
                for i in range(60)
            ]
        )

    monkeypatch.setattr(study, "read_shard", read)
    frame = study._hours_for_symbol(tmp_path, records, "BTCUSDT", "validation")
    assert frame["time"].to_list() == [
        datetime(2024, 3, 31, 23, tzinfo=UTC),
        datetime(2024, 4, 1, 0, tzinfo=UTC),
    ]


def test_causal_weekly_context_ignores_future_and_warmup_events(monkeypatch):
    t = datetime(2026, 7, 10, tzinfo=UTC)
    first = t - timedelta(weeks=55)
    count = 55 * 7 * 24 + 49

    def price(index):
        return 100.0 + 0.01 * index if first + timedelta(hours=index) < t else 40.0

    hours = pl.DataFrame(
        [
            {
                "symbol": "X",
                "time": first + timedelta(hours=i),
                "open": price(i),
                "high": price(i) + 0.2,
                "low": price(i) - 0.2,
                "close": price(i),
                "volume": 1.0,
                "value": price(i),
            }
            for i in range(count)
        ]
    )

    def make(at):
        return {
            "symbol": "X",
            "market": "crypto",
            "tf": "1h",
            "evidence_type": "fvg",
            "direction": "bull",
            "decision_at": at,
            "available_at": at,
            "zone_lo": 90.0,
            "zone_hi": 91.0,
            "invalidation": 90.0,
            "detector": "fvg",
        }

    def detect(bars, *, market, tf):
        if tf == "1d":
            zone = {
                "symbol": "X",
                "tf": "1d",
                "zone_kind": "level",
                "direction": "bull",
                "available_at": t - timedelta(days=30),
                "zone_lo": 180.0,
                "zone_hi": 200.0,
                "invalidation": 50.0,
            }
            return study.events.TimeframeDetection([], [zone])
        if tf != "1h":
            return study.events.TimeframeDetection([], [])
        return study.events.TimeframeDetection(
            [make(t - timedelta(days=20)), make(t)], []
        )

    monkeypatch.setattr(study.events, "detect_timeframe_events", detect)
    full = study.analyze_hours(hours, "test")
    prefix = study.analyze_hours(hours.filter(pl.col("time") < t), "test")
    columns = [
        "decision_at",
        "trend_structure_1d",
        "trend_sma_1d",
        "trend_structure_1w",
        "trend_sma_1w",
        "in_htf_zone",
    ]
    assert full.select(columns).to_dicts() == prefix.select(columns).to_dicts()
    assert full["decision_at"].to_list() == [t]
    assert full["trend_sma_1w"].to_list() == ["up"]
    assert full["in_htf_zone"].to_list() == [True]


def test_null_blocks_never_move_a_gap_return_into_a_contiguous_hour(
    monkeypatch, tmp_path
):
    start = datetime(2024, 1, 1, tzinfo=UTC)
    rows = []
    for i in [*range(6), *range(8, 14)]:
        price = 100 + i if i < 6 else 200 + i
        rows.append(
            {
                "symbol": "X",
                "time": start + timedelta(hours=i),
                "open": float(price),
                "high": price * 1.01,
                "low": price * 0.99,
                "close": float(price),
                "volume": 1.0,
                "value": float(price),
            }
        )
    original = pl.DataFrame(rows)
    seen = []
    monkeypatch.setattr(study, "NULL_SEEDS", (0,))
    monkeypatch.setattr(study, "_hours_for_symbol", lambda *args: original)

    def capture(frame, window):
        seen.append(frame)
        return pl.DataFrame({"sample": [1]})

    monkeypatch.setattr(study, "analyze_hours", capture)
    study.run_symbol(tmp_path, [], "X", "dev", tmp_path / "cache")
    synthetic = seen[1]
    assert synthetic["time"].to_list() == original["time"].to_list()
    moments, closes = synthetic["time"].to_list(), synthetic["close"].to_list()
    for index in range(1, len(moments)):
        if moments[index] - moments[index - 1] == timedelta(hours=1):
            assert closes[index] / closes[index - 1] < 1.1


def test_null_gaps_preserve_the_observed_cross_gap_price_ratio():
    start = datetime(2024, 1, 1, tzinfo=UTC)
    first = [100, 101, 102, 105, 108, 106, 104, 103, 102, 101, 100, 100]
    second = [100, 101, 102, 101, 100, 99, 100, 101, 102, 103, 102, 101]
    rows = []
    for i, price in enumerate(first + second):
        offset = i if i < len(first) else i + 2
        rows.append(
            {
                "symbol": "X",
                "time": start + timedelta(hours=offset),
                "open": float(price),
                "high": price * 1.01,
                "low": price * 0.99,
                "close": float(price),
                "volume": 2.0,
                "value": price * 2.0,
            }
        )
    original = pl.DataFrame(rows)
    synthetic = study._null_hours(original, 0)
    boundary = len(first)
    observed_ratio = original["close"][boundary] / original["close"][boundary - 1]
    synthetic_ratio = synthetic["close"][boundary] / synthetic["close"][boundary - 1]
    assert synthetic_ratio == pytest.approx(observed_ratio)
    scale = synthetic["close"][boundary] / original["close"][boundary]
    for column in ("open", "high", "low", "close", "value"):
        assert synthetic[column][boundary] == pytest.approx(
            original[column][boundary] * scale
        )
    assert synthetic["volume"][boundary] == original["volume"][boundary]
