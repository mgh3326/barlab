"""KR market temperature on the desktop (hk 8611 port, hk 8970).

    python -m barlab.temperature [--date YYYY-MM-DD] [--commit]
    python -m barlab.temperature --compare --date YYYY-MM-DD

Computes ``kr-market-temperature/v1`` for one settled KRX session and prints a
JSON summary. The default is a dry run that writes nothing. ``--commit``
inserts the row (insert-only; an existing (session, version) row is kept) and
requires every active symbol to have a settled bar or a documented cause for
its absence, else it is refused as ``collection_incomplete``. ``--compare``
recomputes the session read-only and diffs it against the row AT stored.

Reads go through ``AT_PI_READ_DSN`` (read-only transactions); writes through
``AT_PI_WRITE_DSN`` (``at_barlab_writer``). ``--date`` defaults to the previous
KRX session; an earlier session is recorded as ``backfilled``. Refusals exit 2.
The schedule is not registered here; see deploy/dagu/barlab-kr-market-temperature/.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date

from barlab.mirror.compare_source import add_source_arguments, run_comparing
from barlab.mirror.reader import open_read_transaction
from barlab.pi import pi_read_transaction
from barlab.signals import krx_calendar
from barlab.signals.pipeline import today_kst
from barlab.signals.store import connect_writer

from . import store
from .compare import compare_session
from .pipeline import DEFINITION_VERSION, build_snapshot


def _print(payload: dict[str, object]) -> None:
    print(json.dumps(payload, default=str, sort_keys=True))


def _refusal(reason: str) -> int:
    _print({"status": "refused", "reason": reason})
    return 2


def _already_recorded(day: date) -> int:
    _print(
        {
            "status": "already_recorded",
            "session_date": day.isoformat(),
            "definition_version": DEFINITION_VERSION,
        }
    )
    return 0


async def record(day: date | None, *, commit: bool, compare: bool = False) -> int:
    previous = krx_calendar.previous_trading_session(today_kst())
    target = day or previous
    if previous is None or target is None:
        return _refusal("calendar_unknown")
    if target > previous or not krx_calendar.is_trading_session(target):
        return _refusal("not_settled_session")

    async with open_read_transaction(pi_read_transaction) as reader:
        if commit and await store.snapshot_exists(reader, target):
            return _already_recorded(target)
        snapshot = await build_snapshot(
            reader, target, backfilled=target < previous, require_complete=commit
        )
        if snapshot is None:
            return _refusal(
                "collection_incomplete" if commit else "settled_inputs_unavailable"
            )
        if compare:
            diff = await compare_session(reader, snapshot, target)
            _print(diff)
            return 0 if diff["match"] else 1
    status = "dry_run"
    if commit:
        writer = await connect_writer()
        try:
            async with writer.transaction():
                inserted = await store.insert_snapshot(writer, snapshot)
        finally:
            await writer.close()
        if not inserted:
            return _already_recorded(target)
        status = "committed"
    _print({"status": status, **snapshot.as_row()})
    return 0


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--date", type=date.fromisoformat, default=None)
    parser.add_argument(
        "--compare",
        action="store_true",
        help="recompute --date and diff against the stored row (read-only)",
    )
    parser.add_argument("--commit", action="store_true")
    add_source_arguments(parser)
    args = parser.parse_args(argv)
    if args.compare and args.commit:
        parser.error("--compare is read-only and takes no --commit")
    if args.compare and args.date is None:
        parser.error("--compare needs --date")
    return args


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    return run_comparing(
        lambda: record(args.date, commit=args.commit, compare=args.compare), args
    )


if __name__ == "__main__":
    sys.exit(main())
