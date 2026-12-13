"""Stream checksum-manifested Binance spot archives into the minute store."""

from __future__ import annotations

import fcntl
import uuid
import zipfile
from collections.abc import Iterator
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from .binance_archive import (
    KIND,
    LOCK,
    MONTH,
    csv_rows,
    digest_of,
    manifest_records,
    month_start,
    next_month,
    shard_from_record,
)
from .db import Store
from .loading import LoaderRefused, LoadReport, chunked

CORPUS = "binance-spot-1m"
TABLE = "crypto_minute_bars"
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _timestamp(value: str) -> tuple[datetime, timedelta]:
    # Ported from auto_trader b80074632c research/binance_archive/reader.py.
    raw = int(value)
    tick = timedelta(microseconds=1 if raw >= 10**14 else 1000)
    return EPOCH + raw * tick, tick


def _rows(
    archive: zipfile.ZipFile, key: str, record: dict
) -> Iterator[tuple[Any, ...]]:
    shard = shard_from_record(key, record)
    if MONTH.fullmatch(shard.period):
        first = month_start(shard.period)
        end = next_month(first)
    else:
        first = date.fromisoformat(shard.period)
        end = first + timedelta(days=1)
    fetched_at = datetime.fromisoformat(record["fetched_at"])
    if fetched_at.utcoffset() is None:
        raise ValueError("fetched_at must include an offset")
    previous = None
    for row in csv_rows(archive):
        start, _ = _timestamp(row[0])
        close, tick = _timestamp(row[6])
        if (
            start.second
            or start.microsecond
            or not first <= start.date() < end
            or close + tick != start + timedelta(minutes=1)
            or close >= fetched_at
            or (previous is not None and start <= previous)
        ):
            raise ValueError("invalid, open or unordered Binance minute")
        amounts = tuple(Decimal(row[i]) for i in (1, 2, 3, 4, 5, 7))
        trades = int(row[8])
        if any(not amount.is_finite() or amount < 0 for amount in amounts):
            raise ValueError("invalid Binance amount")
        if not 0 <= trades < 2**63:
            raise ValueError("invalid Binance trade count")
        previous = start
        yield (
            "BINANCE_SPOT",
            shard.market,
            shard.symbol,
            start,
            *amounts,
            trades,
            "BINANCE_ARCHIVE",
            fetched_at,
        )


async def load_binance(store: Store, root: Path) -> LoadReport:
    root = root.expanduser().resolve()
    directory = root / "binance" / KIND
    if not directory.is_dir():
        raise LoaderRefused(f"no Binance spot archives at {directory}")
    # Monthly files sort before their daily files so they take precedence on a
    # fresh DB. Daily files still get their own restart and count evidence.
    lock_path = root / LOCK
    with lock_path.open("rb") if lock_path.exists() else nullcontext() as lock:
        if lock is not None:
            fcntl.flock(lock, fcntl.LOCK_SH)
        files = sorted(
            directory.glob("*/*.zip"), key=lambda path: (path.parent, path.stem)
        )
        records = manifest_records(root)
    if not files:
        raise LoaderRefused(f"no Binance ZIP files at {directory}")
    done = await store.loaded_files(CORPUS)
    batch_id = f"backfill-load-{CORPUS}-{uuid.uuid4().hex[:8]}"
    report = LoadReport(corpus=CORPUS, files_total=len(files))
    for path in files:
        key = path.relative_to(root).as_posix()
        file_key = key
        expected = read = inserted = 0
        reason = None
        try:
            record = records[key]
            shard_from_record(key, record)
            file_key = f"{key}#{record['sha256']}"
            if file_key in done:
                report.files_skipped_resume += 1
                continue
            with path.open("rb") as stream:
                if digest_of(stream) != record["sha256"]:
                    raise ValueError("archive checksum mismatch")
                stream.seek(0)
                with zipfile.ZipFile(stream) as archive:
                    # Older crash-recovery records may lack a count. Use the
                    # raw CSV record count and independently validate all rows.
                    declared = record["rows"]
                    expected = (
                        sum(1 for _ in csv_rows(archive))
                        if declared is None
                        else declared
                    )
                    if type(expected) is not int or expected <= 0:
                        expected = 0
                        raise ValueError("manifest has no positive row count")
                    read = sum(1 for _ in _rows(archive, key, record))
                    if read != expected:
                        raise ValueError(f"rows_read {read} != manifest {expected}")
                    for batch in chunked(_rows(archive, key, record)):
                        inserted += await store.load_batch(TABLE, batch)
        except Exception as exc:
            report.files_error += 1
            # Database errors can contain connection details.
            reason = type(exc).__name__
            report.errors.append({"file": key, "reason": reason})
        else:
            report.files_done += 1
        report.rows_read += read
        report.rows_inserted += inserted
        await store.record_load(
            {
                "corpus": CORPUS,
                "file_key": file_key,
                "target_table": TABLE,
                "status": "error" if reason else "done",
                "rows_expected": expected,
                "rows_read": read,
                "rows_inserted": inserted,
                "reason": reason,
                "batch_id": batch_id,
            }
        )
    return report
