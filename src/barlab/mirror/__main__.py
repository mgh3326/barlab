"""Local bar mirror CLI.

    python -m barlab.mirror sync [--market kr|us|crypto|all] [--data-dir DIR] [--full]

``sync`` reads pi through ``AT_PI_READ_DSN`` and updates the local DuckDB store
(default ``~/barlab-data/barlab.duckdb``, configured by ``BARLAB_DATA_DIR`` or
``--data-dir``). Daily rows are incremental by ``ingested_at``, revision rows by
``id``, minute evidence by ``retrieved_at`` / ``first_received_at``, each with a
small overlap re-read; every run records its watermark and row counts.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from barlab.pi import pi_read_transaction

from .store import store_path
from .sync import PiSource, sync_market


async def _sync(args: argparse.Namespace) -> int:
    async with pi_read_transaction() as conn:
        result = await sync_market(
            PiSource(conn),
            market=args.market,
            data_dir=args.data_dir,
            full=args.full,
        )
    print(json.dumps(result, sort_keys=True, default=str))
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    sync = commands.add_parser("sync", help="sync pi tables into the local store")
    sync.add_argument(
        "--market",
        choices=("kr", "us", "crypto", "all"),
        default="all",
    )
    sync.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="local store directory (default: BARLAB_DATA_DIR or ~/barlab-data)",
    )
    sync.add_argument(
        "--full",
        action="store_true",
        help="re-read complete source tables instead of the incremental watermark",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "sync":
        if args.data_dir is not None:
            target = store_path(args.data_dir)
            if not target.parent.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
        try:
            return asyncio.run(_sync(args))
        except (RuntimeError, ValueError, ConnectionError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
