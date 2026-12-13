from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from barlab.minute_store.columns import US_COLUMNS
from barlab.minute_store.loading import LoaderRefused, NullStore
from barlab.minute_store.us_corpus import CORPUS, load_us_corpus

from .fakes import FakeStore

T = [
    datetime(2024, 3, 11, 7, 59, tzinfo=UTC),  # 03:59 ET -> UNKNOWN
    datetime(2024, 3, 11, 8, 0, tzinfo=UTC),  # 04:00 EDT -> US_PRE
    datetime(2024, 3, 11, 13, 30, tzinfo=UTC),  # 09:30 -> US_REGULAR
    datetime(2024, 3, 11, 20, 0, tzinfo=UTC),  # 16:00 -> US_POST
]


def _rows(symbol: str, times: list[datetime], session: str) -> list[dict]:
    return [
        {
            "symbol": symbol,
            "ts_utc": t,
            "session_date": session,
            "open": 1.0 + i,
            "high": 2.0 + i,
            "low": 0.5,
            "close": 1.5,
            "volume": 100 + i,
            "trade_count": 7,
            "vwap": 1.2,
        }
        for i, t in enumerate(times)
    ]


def _corpus(root: Path, files: dict[str, list[dict]], declared: int | None) -> None:
    for name, rows in files.items():
        path = root / "dataset" / "freq=1m" / "market=us" / "year=2024" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.Table.from_pylist(rows), path)
    phases = (
        [] if declared is None else [{"timeframe": "1m", "rows_exploration": declared}]
    )
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "corpus_id": CORPUS,
                "generated_at": "2026-08-04T01:02:03Z",
                "phases": phases,
            }
        )
    )


def run(coro):
    return asyncio.run(coro)


def test_load_maps_columns_segments_and_marks_the_batch(tmp_path: Path) -> None:
    _corpus(tmp_path, {"part-2024-00000.parquet": _rows("SYNTH", T, "2024-03-11")}, 4)
    store = FakeStore()
    report = run(load_us_corpus(store, tmp_path))
    assert report.ok and report.rows_read == report.rows_inserted == 4
    rows = sorted(store.tables["us_minute_bars"].values(), key=lambda r: r["time_utc"])
    assert list(rows[0]) == list(US_COLUMNS)
    assert [r["session_segment"] for r in rows] == [
        "UNKNOWN",
        "US_PRE",
        "US_REGULAR",
        "US_POST",
    ]
    assert {r["source"] for r in rows} == {"ALPACA"}
    assert {r["venue"] for r in rows} == {"SIP"}
    assert all("backfill" in r["batch_id"] for r in rows)
    assert rows[0]["session_date"].isoformat() == "2024-03-11"
    assert rows[0]["fetched_at"] == datetime(2026, 8, 4, 1, 2, 3, tzinfo=UTC)
    assert report.checks["manifest_rows"]["state"] == "compared"


def test_resume_skips_done_files_and_inserts_nothing_twice(tmp_path: Path) -> None:
    _corpus(tmp_path, {"a.parquet": _rows("SYNTH", T, "2024-03-11")}, 4)
    store = FakeStore()
    run(load_us_corpus(store, tmp_path))
    again = run(load_us_corpus(store, tmp_path))
    assert again.files_skipped_resume == 1 and again.files_done == 0
    assert len(store.tables["us_minute_bars"]) == 4


def test_unique_key_makes_a_reloaded_file_insert_zero(tmp_path: Path) -> None:
    _corpus(tmp_path, {"a.parquet": _rows("SYNTH", T, "2024-03-11")}, 4)
    store = FakeStore()
    run(load_us_corpus(store, tmp_path))
    store.loads.clear()  # lose the load_manifest, keep the rows
    again = run(load_us_corpus(store, tmp_path))
    assert again.rows_read == 4 and again.rows_inserted == 0


def test_manifest_row_count_mismatch_fails_the_report(tmp_path: Path) -> None:
    _corpus(tmp_path, {"a.parquet": _rows("SYNTH", T, "2024-03-11")}, 5)
    report = run(load_us_corpus(FakeStore(), tmp_path))
    assert not report.ok
    assert report.checks["manifest_rows"]["declared_rows_exploration"] == 5


def test_manifest_without_rows_for_freq_is_not_ok(tmp_path: Path) -> None:
    _corpus(tmp_path, {"a.parquet": _rows("SYNTH", T, "2024-03-11")}, None)
    report = run(load_us_corpus(FakeStore(), tmp_path))
    assert report.checks["manifest_rows"]["state"] == "manifest_has_no_rows_for_freq"
    assert not report.ok


def test_partial_load_is_not_compared(tmp_path: Path) -> None:
    _corpus(
        tmp_path,
        {
            "a.parquet": _rows("SYNTH", T, "2024-03-11"),
            "b.parquet": _rows("FAKE", T, "2024-03-11"),
        },
        8,
    )
    report = run(load_us_corpus(FakeStore(), tmp_path, limit_files=1))
    assert report.checks["manifest_rows"]["state"] == "partial_load_not_compared"
    assert report.files_done == 1


def test_a_bad_file_is_recorded_and_the_run_continues(tmp_path: Path) -> None:
    bad = [
        {k: v for k, v in r.items() if k != "vwap"}
        for r in _rows("BAD", T, "2024-03-11")
    ]
    _corpus(
        tmp_path, {"a.parquet": bad, "b.parquet": _rows("FAKE", T, "2024-03-11")}, 8
    )
    store = FakeStore()
    report = run(load_us_corpus(store, tmp_path))
    assert report.files_error == 1 and report.files_done == 1 and not report.ok
    assert [r["status"] for r in store.loads] == ["error", "done"]
    assert store.loads[0]["reason"] == "ValueError"


def test_holdout_session_dates_abort_the_load(tmp_path: Path) -> None:
    _corpus(tmp_path, {"a.parquet": _rows("SYNTH", T, "2025-03-11")}, 4)
    store = FakeStore()
    with pytest.raises(LoaderRefused, match="holdout"):
        run(load_us_corpus(store, tmp_path))
    assert not store.tables["us_minute_bars"]


def test_a_holdout_directory_is_never_opened(tmp_path: Path) -> None:
    root = tmp_path / "holdout" / "us-intraday-corpus-v1"
    _corpus(root, {"a.parquet": _rows("SYNTH", T, "2024-03-11")}, 4)
    with pytest.raises(LoaderRefused, match="holdout"):
        run(load_us_corpus(FakeStore(), root))


def test_dry_run_reads_and_checks_but_writes_nothing(tmp_path: Path) -> None:
    _corpus(tmp_path, {"a.parquet": _rows("SYNTH", T, "2024-03-11")}, 4)
    report = run(load_us_corpus(NullStore(), tmp_path))
    assert report.rows_read == 4 and report.rows_inserted == 0 and report.ok


def test_manifest_counts_only_current_one_minute_file_keys(tmp_path: Path) -> None:
    _corpus(tmp_path, {"a.parquet": _rows("SYNTH", T, "2024-03-11")}, 4)
    manifest_file = tmp_path / "manifest.json"
    manifest = json.loads(manifest_file.read_text())
    manifest["phases"].insert(0, {"timeframe": "1h", "rows_exploration": 900})
    manifest_file.write_text(json.dumps(manifest))
    store = FakeStore()
    store.loads.extend(
        {
            "corpus": CORPUS,
            "file_key": key,
            "status": "done",
            "rows_read": 900,
        }
        for key in ("dataset/freq=1h/a.parquet", "dataset/freq=1m/old.parquet")
    )
    report = run(load_us_corpus(store, tmp_path))
    assert report.ok
    assert report.checks["manifest_rows"] == {
        "declared_rows_exploration": 4,
        "files_done": 1,
        "files_total": 1,
        "rows_done": 4,
        "ok": True,
        "state": "compared",
    }


def test_api_refuses_other_frequency_before_accessing_corpus(tmp_path: Path) -> None:
    with pytest.raises(LoaderRefused, match="only the 1m"):
        run(load_us_corpus(FakeStore(), tmp_path, freq="1h"))


@pytest.mark.parametrize("sealed_day", ["2025-01-01", "2026-07-31"])
def test_sealed_interior_row_is_refused_even_with_false_session_date(
    tmp_path: Path,
    sealed_day: str,
) -> None:
    times = [
        T[0],
        datetime.fromisoformat(f"{sealed_day}T15:00:00+00:00"),
        datetime(2026, 8, 3, 15, tzinfo=UTC),
    ]
    rows = _rows("SYNTH", times, "2024-03-11")
    _corpus(tmp_path, {"a.parquet": rows}, 3)
    store = FakeStore()
    with pytest.raises(LoaderRefused, match="holdout"):
        run(load_us_corpus(store, tmp_path))
    assert not store.tables["us_minute_bars"]


def test_unreadable_footer_records_error_and_continues(tmp_path: Path) -> None:
    _corpus(tmp_path, {"b.parquet": _rows("SYNTH", T, "2024-03-11")}, 4)
    valid = next(tmp_path.rglob("b.parquet"))
    valid.with_name("a.parquet").write_bytes(b"invalid parquet footer")
    store = FakeStore()
    report = run(load_us_corpus(store, tmp_path))
    assert (report.files_error, report.files_done, report.rows_inserted) == (1, 1, 4)
    assert [row["status"] for row in store.loads] == ["error", "done"]
    assert store.loads[0]["rows_expected"] == 0
