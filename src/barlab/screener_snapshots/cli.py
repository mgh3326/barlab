"""Build KR/US screener snapshots from stored daily candles.

    python -m barlab.screener_snapshots --market kr|us [--date D]
        [--commit|--dry-run] [--compare]

Dry-run is the default. ``--compare`` is read-only. No live market-data API is
called; symbols without stored bars are skipped as ``unavailable OHLCV data``.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from barlab.mirror.compare_source import add_source_arguments, run_comparing
from barlab.mirror.reader import open_read_transaction
from barlab.pi import pi_read_transaction
from barlab.signals import krx_calendar

from .compare import diff_rows
from .pipeline import add_missing_reasons, build_snapshots
from .store import changed_rows, connect_writer, load_bars, load_stored, write_changed


def _print(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, default=str, sort_keys=True))


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--market", choices=("kr", "us"), required=True)
    parser.add_argument("--date", type=date.fromisoformat, default=None)
    parser.add_argument("--compare", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--commit", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    add_source_arguments(parser)
    args = parser.parse_args(argv)
    if args.compare and args.commit:
        parser.error("--compare is read-only and cannot be combined with --commit")
    return args


async def run(
    market: str,
    day: date,
    *,
    commit: bool = False,
    compare: bool = False,
    reader: Any | None = None,
    writer: Any | None = None,
) -> dict[str, Any]:
    async def _load(conn: Any):
        symbols, bars = await load_bars(conn, market, day)
        snapshots, _ = build_snapshots(market, bars, today=day)
        missing = add_missing_reasons(snapshots, symbols)
        stored = await load_stored(conn, market, snapshots, day)
        return symbols, snapshots, missing, stored

    if reader is None:
        async with open_read_transaction(pi_read_transaction) as conn:
            symbols, snapshots, missing, stored = await _load(conn)
    else:
        symbols, snapshots, missing, stored = await _load(reader)
    if compare:
        return diff_rows(market, day, snapshots, stored)

    changed = changed_rows(snapshots, stored)
    written = 0
    if commit and changed:
        if writer is None:
            conn = await connect_writer()
            try:
                # Re-read immediately before writing so only rows that differ
                # from the writer's current view are sent to the upsert.
                latest_stored = await load_stored(conn, market, snapshots, day)
                changed = changed_rows(snapshots, latest_stored)
                written = await write_changed(conn, changed)
            finally:
                await conn.close()
        else:
            latest_stored = await load_stored(writer, market, snapshots, day)
            changed = changed_rows(snapshots, latest_stored)
            written = await write_changed(writer, changed)
    return {
        "status": "committed" if commit else "dry_run",
        "market": market,
        "date": day.isoformat(),
        "symbols": len(symbols),
        "built": len(snapshots),
        "skipped": len(missing),
        "missing_reasons": dict(Counter(missing.values())),
        "changed": len(changed),
        "written": written,
    }


async def _run(args: argparse.Namespace) -> int:
    day = args.date
    if day is None:
        day = _expected_baseline_date(args.market, datetime.now(UTC))
    try:
        result = await run(args.market, day, commit=args.commit, compare=args.compare)
    except ValueError as exc:
        _print({"status": "refused", "reason": str(exc)})
        return 2
    _print(result)
    return (0 if result["match"] else 1) if args.compare else 0


def _expected_baseline_date(market: str, now: datetime) -> date:
    """Same completed-session cutoff used by AT's pinned freshness helper."""
    tz = ZoneInfo("Asia/Seoul" if market == "kr" else "America/New_York")
    local = now.astimezone(tz)
    today = local.date()
    if market == "kr":
        is_session = krx_calendar.is_trading_session(today)
        if is_session and (local.hour, local.minute) >= (16, 20):
            return today
        previous = krx_calendar.previous_trading_session(
            today if is_session else today + timedelta(days=1)
        )
        if previous is None:
            raise ValueError("calendar_unknown")
        return previous
    import exchange_calendars as xcals
    import pandas as pd

    calendar = xcals.get_calendar("XNYS")
    is_session = bool(calendar.is_session(pd.Timestamp(today)))
    if is_session and (local.hour, local.minute) >= (17, 20):
        return today
    sessions = calendar.sessions_in_range(
        pd.Timestamp(today - timedelta(days=10)), pd.Timestamp(today)
    )
    prior_sessions = [session.date() for session in sessions if session.date() < today]
    if prior_sessions:
        return prior_sessions[-1]
    prior = today - timedelta(days=1)
    while prior.weekday() >= 5:
        prior -= timedelta(days=1)
    return prior


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    return run_comparing(lambda: _run(args), args)


if __name__ == "__main__":
    sys.exit(main())
