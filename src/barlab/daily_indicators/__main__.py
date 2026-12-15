"""Command-line entry point for settled daily indicator v2."""

import argparse
import json
from datetime import UTC, date, datetime

from barlab.mirror.compare_source import add_source_arguments, run_comparing
from barlab.mirror.reader import open_read_transaction
from barlab.pi import pi_read_transaction, pi_write_transaction
from barlab.signals.pipeline import SignalsRefused

from .compare import diff
from .pipeline import plan_rows
from .sessions import Market, input_windows, target_sessions
from .store import insert_rows, latest_rows, lock_market, read_bars, stored_keys


async def run(
    market: Market, count: int | None, day: date | None, *, commit: bool, compare: bool
) -> int:
    days = target_sessions(market, count or 1, day, now=datetime.now(UTC))
    if not days:
        raise ValueError("no settled sessions for the requested market and date")
    windows = input_windows(market, days)
    start = min(window[0] for window in windows.values())
    if commit:
        async with pi_write_transaction() as writer:
            await lock_market(writer, market)
            async with open_read_transaction(pi_read_transaction) as reader:
                raw = await read_bars(reader, market, start, days[-1])
            keys = await stored_keys(writer, market, days)
            inserted = await insert_rows(writer, plan_rows(market, raw, windows, keys))
        result = {"inserted": inserted}
    else:
        async with open_read_transaction(
            pi_read_transaction, isolation="repeatable_read"
        ) as reader:
            raw = await read_bars(reader, market, start, days[-1])
            if compare:
                stored = await latest_rows(reader, market, days)
            else:
                keys = await stored_keys(reader, market, days)
        if compare:
            result = diff(plan_rows(market, raw, windows), stored)
        else:
            result = {"pending": sum(1 for _ in plan_rows(market, raw, windows, keys))}
    print(json.dumps({"market": market, "sessions": days, **result}, default=str))
    return int(
        compare and any(result[name] for name in ("changed", "missing", "stored_only"))
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market", choices=["kr", "us"], required=True)
    sessions = parser.add_mutually_exclusive_group()
    sessions.add_argument(
        "--sessions", type=int, help="number of settled sessions (default: 1)"
    )
    sessions.add_argument("--date", type=date.fromisoformat)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--commit", action="store_true", help="insert new revisions")
    mode.add_argument(
        "--dry-run", action="store_true", help="count new revisions (default)"
    )
    parser.add_argument(
        "--compare", action="store_true", help="diff against stored v2 rows, read-only"
    )
    add_source_arguments(parser)
    args = parser.parse_args(argv)
    if args.sessions is not None and args.sessions <= 0:
        parser.error("--sessions must be positive")
    if args.commit and args.compare:
        parser.error("--compare cannot be combined with --commit")
    try:
        return run_comparing(
            lambda: run(
                args.market,
                args.sessions,
                args.date,
                commit=args.commit,
                compare=args.compare,
            ),
            args,
        )
    except (ConnectionError, RuntimeError, SignalsRefused, ValueError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
