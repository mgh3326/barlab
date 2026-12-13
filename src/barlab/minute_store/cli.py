"""Desktop minute-store loader commands."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from .binance_archive import DEFAULT_ROOT, fetch_archives, select_pairs
from .binance_loading import load_binance
from .db import DsnMissing, PgStore, Store
from .loading import LoaderRefused, NullStore
from .toss_staging import load_toss_staging
from .us_corpus import FREQUENCY, load_us_corpus

StoreFactory = Callable[[], Awaitable[Any]]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="minute_store")
    sub = parser.add_subparsers(dest="command", required=True)
    us = sub.add_parser("load-us-corpus")
    us.add_argument("--root", required=True, type=Path)
    us.add_argument("--freq", choices=(FREQUENCY,), default=FREQUENCY)
    toss = sub.add_parser("load-toss")
    toss.add_argument("--root", required=True, type=Path)
    toss.add_argument("--symbols", help="comma separated; default all")
    for p in (us, toss):
        p.add_argument("--dry-run", action="store_true", help="read and check, no DB")
        p.add_argument("--limit", type=int, help="max new files/symbols this run")
    fetch = sub.add_parser("fetch-binance")
    fetch.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    selection = fetch.add_mutually_exclusive_group(required=True)
    selection.add_argument("--symbols", help="comma-separated SYMBOL or MARKET:SYMBOL")
    selection.add_argument(
        "--top", type=int, help="take N pairs from the static USDT ranking"
    )
    fetch.add_argument("--from", dest="start_month", required=True, metavar="YYYY-MM")
    fetch.add_argument("--to", dest="end_month", required=True, metavar="YYYY-MM")
    load = sub.add_parser("load-binance")
    load.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    load.add_argument("--dry-run", action="store_true", help="read and check, no DB")
    return parser


async def _run(args: argparse.Namespace, make_store: StoreFactory) -> int:
    store: Store = NullStore() if args.dry_run else await make_store()  # type: ignore[assignment]
    try:
        if args.command == "load-us-corpus":
            report = await load_us_corpus(
                store, args.root, freq=args.freq, limit_files=args.limit
            )
        elif args.command == "load-binance":
            report = await load_binance(store, args.root)
        else:
            symbols = (
                [s.strip() for s in args.symbols.split(",")] if args.symbols else None
            )
            report = await load_toss_staging(
                store, args.root, symbols=symbols, limit_symbols=args.limit
            )
    except LoaderRefused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    finally:
        await store.close()
    print(json.dumps(report.as_dict(), indent=2, sort_keys=True, default=str))
    return 0 if report.ok else 1


def main(
    argv: list[str] | None = None, *, make_store: StoreFactory = PgStore.connect
) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "fetch-binance":
            pairs = select_pairs(args.symbols, args.top)
            result = fetch_archives(args.root, pairs, args.start_month, args.end_month)
            print(json.dumps(result, indent=2, sort_keys=True))
            return 0
        return asyncio.run(_run(args, make_store))
    except (DsnMissing, LoaderRefused) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"error: {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
