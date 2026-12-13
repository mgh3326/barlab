"""Write-once Binance spot 1m archive, compatible with the research layout.

Ported from auto_trader b80074632c research/binance_archive/archive.py and
research/crypto_universe/public_http.py (spot klines only).
"""

from __future__ import annotations

import csv
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import BinaryIO

from .loading import LoaderRefused

DEFAULT_ROOT = Path("/mnt/research-hdd/barlab/binance")
KIND = "klines_1m"
MANIFEST = Path("binance/manifest.jsonl")
LOCK = Path("binance/.archive.lock")
SYMBOL = re.compile(r"[A-Z0-9]{1,30}")
MONTH = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")
ARCHIVE_URL = re.compile(
    r"https://data\.binance\.vision/data/spot/(monthly|daily)/klines/"
    r"([A-Z0-9]{1,30})/1m/\2-1m-[0-9]{4}-[0-9]{2}(?:-[0-9]{2})?\.zip"
    r"(?:\.CHECKSUM)?"
)
SHA256 = re.compile(r"[0-9a-f]{64}")
HEADER = ("open_time", "opentime")
Fetch = Callable[[str, BinaryIO], None]


@dataclass(frozen=True)
class Shard:
    market: str
    symbol: str
    period: str

    @property
    def key(self) -> str:
        return f"binance/{KIND}/{self.symbol}/{self.period}.zip"

    @property
    def url(self) -> str:
        cadence = "monthly" if MONTH.fullmatch(self.period) else "daily"
        return (
            f"https://data.binance.vision/data/spot/{cadence}/klines/"
            f"{self.symbol}/1m/{self.symbol}-1m-{self.period}.zip"
        )


def select_pairs(symbols: str | None, top: int | None = None) -> dict[str, str]:
    if top is not None:
        checkout = Path(__file__).resolve().parents[3]
        path = checkout / "contracts/binance/binance-usdt-top.txt"
        if not path.is_file():
            path = Path(sys.prefix) / "binance-usdt-top.txt"
        ranking = path.read_text(encoding="ascii").splitlines()
        if not 1 <= top <= len(ranking):
            raise LoaderRefused(f"--top must be between 1 and {len(ranking)}")
        symbols = ",".join(ranking[:top])
    pairs: dict[str, str] = {}
    for item in (symbols or "").split(","):
        market, sep, symbol = item.strip().partition(":")
        if not sep:
            symbol, market = market, "USDT"
        if (
            not SYMBOL.fullmatch(market)
            or not SYMBOL.fullmatch(symbol)
            or not symbol.endswith(market)
            or symbol == market
            or (symbol in pairs and market != pairs[symbol])
        ):
            raise LoaderRefused("use comma-separated SYMBOL (USDT) or MARKET:SYMBOL")
        pairs[symbol] = market
    return pairs


def month_start(period: str) -> date:
    if not MONTH.fullmatch(period):
        raise LoaderRefused("months must use YYYY-MM")
    return date.fromisoformat(period + "-01")


def next_month(first: date) -> date:
    return date(first.year + (first.month == 12), first.month % 12 + 1, 1)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ArchiveUnavailable(RuntimeError):
    """The public archive returned 404."""


def public_fetch(url: str, output: BinaryIO) -> None:
    if not ARCHIVE_URL.fullmatch(url):
        raise LoaderRefused("URL is outside the Binance spot 1m archive allowlist")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(url, timeout=60) as response:
            if response.status != 200:
                raise LoaderRefused(f"HTTP {response.status} for {url}")
            shutil.copyfileobj(response, output)
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code == 404:
            raise ArchiveUnavailable(url) from exc
        raise LoaderRefused(f"HTTP {exc.code} for {url}") from exc


def digest_of(stream: BinaryIO) -> str:
    return hashlib.file_digest(stream, "sha256").hexdigest()


def csv_rows(archive: zipfile.ZipFile) -> Iterator[list[str]]:
    members = [
        member for member in archive.infolist() if member.filename.endswith(".csv")
    ]
    if not members:
        raise ValueError("archive has no CSV")
    for member in members:
        with (
            archive.open(member) as raw,
            io.TextIOWrapper(raw, encoding="utf-8") as text,
        ):
            rows = csv.reader(text, strict=True)
            for index, row in enumerate(rows):
                if not row or (index == 0 and row[0].strip().lower() in HEADER):
                    continue
                if len(row) != 12 or not row[0].isascii() or not row[0].isdigit():
                    raise ValueError("malformed Binance kline row")
                yield row


def manifest_records(root: Path) -> dict[str, dict]:
    records: dict[str, dict] = {}
    path = root / MANIFEST
    if path.exists():
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    record = json.loads(line)
                    records[record["path"]] = record
                except (ValueError, KeyError, TypeError):
                    # An interrupted append can leave a truncated record.
                    continue
    return records


def _append_manifest(root: Path, record: dict) -> None:
    with (root / MANIFEST).open("a+b") as stream:
        if stream.tell():
            stream.seek(-1, os.SEEK_END)
            if stream.read(1) != b"\n":
                stream.write(b"\n")
        stream.write(json.dumps(record, sort_keys=True).encode() + b"\n")
        stream.flush()
        os.fsync(stream.fileno())


def _expected_digest(shard: Shard, fetch: Fetch) -> str:
    with io.BytesIO() as checksum:
        fetch(shard.url + ".CHECKSUM", checksum)
        tokens = checksum.getvalue().decode("ascii").lower().split()
    if not tokens or not SHA256.fullmatch(tokens[0]):
        raise LoaderRefused(f"invalid SHA-256 checksum for {shard.url}")
    return tokens[0]


def _record(shard: Shard, path: Path, digest: str, rows: int) -> dict:
    stat = path.stat()
    return {
        "kind": KIND,
        "path": shard.key,
        "market": shard.market,
        "symbol": shard.symbol,
        "period": shard.period,
        "url": shard.url,
        "sha256": digest,
        "bytes": stat.st_size,
        "rows": rows,
        "fetched_at": datetime.fromtimestamp(stat.st_mtime, UTC).isoformat(),
    }


def shard_from_record(key: str, record: dict) -> Shard:
    symbol = record["symbol"]
    market = record.get("market", "USDT")
    if select_pairs(f"{market}:{symbol}") != {symbol: market}:
        raise ValueError("invalid manifest pair")
    shard = Shard(market, symbol, record["period"])
    if MONTH.fullmatch(shard.period):
        month_start(shard.period)
    elif date.fromisoformat(shard.period).isoformat() != shard.period:
        raise ValueError("invalid manifest period")
    if (
        record["kind"] != KIND
        or shard.key != key
        or shard.url != record["url"]
        or not SHA256.fullmatch(record["sha256"])
    ):
        raise ValueError("manifest metadata does not match spot 1m shard")
    return shard


def _fetch_shard(root: Path, shard: Shard, prior: dict | None, fetch: Fetch) -> str:
    path = root / shard.key
    if prior is not None and shard_from_record(shard.key, prior) != shard:
        raise LoaderRefused(f"manifest pair mismatch: {shard.key}")
    if path.exists():
        with path.open("rb") as stream:
            digest = digest_of(stream)
        expected = prior["sha256"] if prior else _expected_digest(shard, fetch)
        if digest != expected:
            raise LoaderRefused(f"published archive checksum mismatch: {shard.key}")
        if prior is None:
            # An interrupted run can leave a verified ZIP without its record.
            with zipfile.ZipFile(path) as archive:
                rows = sum(1 for _ in csv_rows(archive))
            _append_manifest(root, _record(shard, path, digest, rows))
        return "already_present"

    expected = _expected_digest(shard, fetch)
    if prior is not None and prior["sha256"] != expected:
        raise LoaderRefused(f"remote checksum changed: {shard.key}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=f".{path.name}.", suffix=".part", delete=False
    ) as stream:
        temp = Path(stream.name)
        try:
            fetch(shard.url, stream)
            stream.flush()
            stream.seek(0)
            if digest_of(stream) != expected:
                raise LoaderRefused(f"checksum mismatch: {shard.key}")
            with zipfile.ZipFile(temp) as archive:
                rows = sum(1 for _ in csv_rows(archive))
            os.fsync(stream.fileno())
            os.link(temp, path)
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
            if prior is None:
                _append_manifest(root, _record(shard, path, expected, rows))
        finally:
            temp.unlink(missing_ok=True)
    return "downloaded"


def fetch_archives(
    root: Path,
    pairs: dict[str, str],
    start: str,
    end: str,
    *,
    today: date | None = None,
    fetch: Fetch = public_fetch,
) -> dict[str, list[str]]:
    first, last = month_start(start), month_start(end)
    today = today or datetime.now(UTC).date()
    current = today.replace(day=1)
    if not first <= last <= current:
        raise LoaderRefused(
            "--from and --to must be ordered and no later than this UTC month"
        )

    root = root.expanduser().resolve()
    (root / MANIFEST.parent).mkdir(parents=True, exist_ok=True)
    result: dict[str, list[str]] = {
        "downloaded": [],
        "already_present": [],
        "unavailable": [],
    }
    with (root / LOCK).open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        records = manifest_records(root)
        month = first
        while month <= last:
            periods = (
                [month.isoformat()[:7]]
                if month < current
                else [
                    (month + timedelta(days=offset)).isoformat()
                    for offset in range((today - month).days)
                ]
            )
            for symbol, market in pairs.items():
                for period in periods:
                    shard = Shard(market, symbol, period)
                    try:
                        action = _fetch_shard(
                            root, shard, records.get(shard.key), fetch
                        )
                    except ArchiveUnavailable:
                        action = "unavailable"
                    result[action].append(shard.key)
            month = next_month(month)
    return result
