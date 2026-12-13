from __future__ import annotations

import asyncio
import hashlib
import io
import json
import urllib.error
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from barlab.minute_store import binance_archive, cli
from barlab.minute_store.binance_archive import MANIFEST, Shard, fetch_archives
from barlab.minute_store.binance_loading import load_binance
from barlab.minute_store.loading import LoaderRefused
from tests.fakes import FakeStore

TODAY = date(2025, 1, 2)
PAIRS = {"BTCUSDT": "USDT"}
MONTHLY = Shard("USDT", "BTCUSDT", "2024-12")
DAILY = Shard("USDT", "BTCUSDT", "2025-01-01")


def zip_body(day, *, microseconds=False):
    scale = 10**6 if microseconds else 1000
    start = int(day.timestamp()) * scale
    close = start + 60 * scale - 1
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "klines.csv",
            f"{start},0.1234567890123456789,2,0.1,1,4,{close},5.01,7,2,3,0\n",
        )
    return stream.getvalue()


def fixtures():
    return {
        MONTHLY.url: zip_body(datetime(2024, 12, 1, tzinfo=UTC)),
        DAILY.url: zip_body(datetime(2025, 1, 1, tzinfo=UTC), microseconds=True),
    }


def fake_http(bodies, calls):
    def fetch(url, output):
        calls.append(url)
        if url.endswith(".CHECKSUM"):
            output.write(
                hashlib.sha256(bodies[url.removesuffix(".CHECKSUM")])
                .hexdigest()
                .encode()
            )
        else:
            output.write(bodies[url])

    return fetch


def test_fetch_and_load_resume(tmp_path, monkeypatch, capsys):
    calls = []
    fetch = fake_http(fixtures(), calls)
    monkeypatch.setattr(
        cli,
        "fetch_archives",
        lambda *args: fetch_archives(*args, today=TODAY, fetch=fetch),
    )
    argv = [
        "fetch-binance",
        "--root",
        str(tmp_path),
        "--top",
        "1",
        "--from",
        "2024-12",
        "--to",
        "2025-01",
    ]
    assert cli.main(argv) == 0
    assert json.loads(capsys.readouterr().out)["downloaded"] == [MONTHLY.key, DAILY.key]
    assert calls == [
        MONTHLY.url + ".CHECKSUM",
        MONTHLY.url,
        DAILY.url + ".CHECKSUM",
        DAILY.url,
    ]
    original_manifest = (tmp_path / MANIFEST).read_bytes()
    calls.clear()
    assert cli.main(argv) == 0
    assert json.loads(capsys.readouterr().out)["downloaded"] == []
    assert calls == []
    assert (tmp_path / MANIFEST).read_bytes() == original_manifest

    store = FakeStore()

    async def connect():
        return store

    argv = ["load-binance", "--root", str(tmp_path)]
    assert cli.main(argv + ["--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out)["rows_read"] == 2
    assert cli.main(argv, make_store=connect) == 0
    assert json.loads(capsys.readouterr().out)["rows_inserted"] == 2
    rows = list(store.tables["crypto_minute_bars"].values())
    assert [row["time_utc"] for row in rows] == [
        datetime(2024, 12, 1, tzinfo=UTC),
        datetime(2025, 1, 1, tzinfo=UTC),
    ]
    assert rows[0]["open"] == Decimal("0.1234567890123456789")
    assert rows[1]["quote_volume"] == Decimal("5.01")
    assert [(r["rows_expected"], r["rows_read"]) for r in store.loads] == [(1, 1)] * 2
    assert cli.main(argv, make_store=connect) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["files_skipped_resume"] == 2
    assert report["rows_inserted"] == 0
    assert store.batches == 2


@pytest.mark.parametrize("interrupted", [False, True])
def test_failed_download_never_publishes(tmp_path, interrupted):
    fixture = fixtures()[MONTHLY.url]

    def fetch(url, output):
        if url.endswith(".CHECKSUM"):
            output.write(hashlib.sha256(fixture).hexdigest().encode())
        else:
            output.write(fixture[:10])
            if interrupted:
                raise ConnectionError("fixture disconnected")

    with pytest.raises(ConnectionError if interrupted else LoaderRefused):
        fetch_archives(tmp_path, PAIRS, "2024-12", "2024-12", today=TODAY, fetch=fetch)
    assert not (tmp_path / MONTHLY.key).exists()
    assert not (tmp_path / MANIFEST).exists()
    assert not list(tmp_path.rglob("*.part"))


def test_archive_row_count_mismatch_refuses_before_insert(tmp_path):
    fetch_archives(
        tmp_path,
        PAIRS,
        "2024-12",
        "2024-12",
        today=TODAY,
        fetch=fake_http(fixtures(), []),
    )
    path = tmp_path / MANIFEST
    record = json.loads(path.read_text())
    record["rows"] = 2
    path.write_text(json.dumps(record) + "\n")
    store = FakeStore()
    report = asyncio.run(load_binance(store, tmp_path))
    assert not report.ok
    assert store.batches == 0
    assert store.loads[0]["status"] == "error"
    assert (store.loads[0]["rows_expected"], store.loads[0]["rows_read"]) == (2, 1)


def test_legacy_manifest_and_interrupted_publish_recovery(tmp_path):
    fetch_archives(
        tmp_path,
        PAIRS,
        "2024-12",
        "2024-12",
        today=TODAY,
        fetch=fake_http(fixtures(), []),
    )
    path = tmp_path / MANIFEST
    path.write_text('{"truncated":')
    calls = []
    fetch_archives(
        tmp_path,
        PAIRS,
        "2024-12",
        "2024-12",
        today=TODAY,
        fetch=fake_http(fixtures(), calls),
    )
    assert calls == [MONTHLY.url + ".CHECKSUM"]
    record = json.loads(path.read_text().splitlines()[-1])
    del record["market"]
    record["rows"] = None
    path.write_text(json.dumps(record) + "\n")
    report = asyncio.run(load_binance(FakeStore(), tmp_path))
    assert report.ok and report.rows_inserted == 1


@pytest.mark.parametrize(
    "url",
    [
        "https://other.example/" + MONTHLY.url,
        MONTHLY.url.replace("https://", "http://"),
        MONTHLY.url.replace("/1m/", "/1m/../"),
        MONTHLY.url.replace("/spot/", "/futures/"),
        MONTHLY.url + "?x=1",
    ],
)
def test_public_fetch_refuses_before_open(url, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("opener created for disallowed URL")

    monkeypatch.setattr(binance_archive.urllib.request, "build_opener", unexpected)
    with pytest.raises(LoaderRefused, match="allowlist"):
        binance_archive.public_fetch(url, io.BytesIO())


def test_public_fetch_refuses_redirect(monkeypatch):
    def fake_open(self, url, timeout):
        assert self.handle_open["https"]
        assert any(isinstance(h, binance_archive._NoRedirect) for h in self.handlers)
        raise urllib.error.HTTPError(url, 302, "redirect", {}, None)

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", fake_open)
    with pytest.raises(LoaderRefused, match="HTTP 302"):
        binance_archive.public_fetch(MONTHLY.url, io.BytesIO())
    assert (
        binance_archive._NoRedirect().redirect_request(
            None, None, 302, None, {}, "https://other.example/"
        )
        is None
    )
