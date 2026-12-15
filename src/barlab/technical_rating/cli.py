"""KR/US technical rating on the desktop (hk 8628 port, hk 8970).

    python -m barlab.technical_rating --market kr|us [--date YYYY-MM-DD] [--commit]
    python -m barlab.technical_rating --market kr|us --compare --date YYYY-MM-DD

Rates every symbol/listing of one closed session with ``technical-rating/v1``
and prints a JSON summary. The default is a preview that writes nothing.
``--commit`` inserts the rows (insert-only; existing rows are kept).
``--compare`` recomputes the session read-only and diffs it against the rows AT
stored. A session whose deadline has not passed, or with no settled input, prints
``settled_inputs_unavailable`` and exits 2. ``--date`` defaults to the latest
session whose deadline has passed.

Reads go through ``AT_PI_READ_DSN``, writes through ``AT_PI_WRITE_DSN``
(``at_barlab_writer``). The schedule is not registered here; see
deploy/dagu/barlab-technical-rating/.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, date, datetime

from barlab.mirror.compare_source import add_source_arguments, run_comparing
from barlab.mirror.reader import open_read_transaction
from barlab.pi import pi_read_transaction
from barlab.signals.store import connect_writer

from . import store
from .compare import compare_session
from .pipeline import build_session
from .sessions import Market, default_session


def _print(payload: dict[str, object]) -> None:
    print(json.dumps(payload, default=str, sort_keys=True))


async def run(
    market: Market, day: date | None, *, commit: bool, compare: bool = False
) -> int:
    target = day or default_session(market, datetime.now(UTC))
    if target is None:
        _print({"status": "refused", "reason": "calendar_unknown", "market": market})
        return 2
    async with open_read_transaction(pi_read_transaction) as reader:
        snapshots = await build_session(reader, market, target)
        if compare and snapshots:
            diff = await compare_session(reader, snapshots, market, target)
            _print(diff)
            return 0 if diff["match"] else 1
    if commit and snapshots:
        writer = await connect_writer()
        try:
            await store.insert_session(writer, snapshots)
        finally:
            await writer.close()
    status = (
        ("recorded_or_already_present" if commit else "preview")
        if snapshots
        else "settled_inputs_unavailable"
    )
    _print(
        {
            "status": status,
            "market": market,
            "session_date": target.isoformat(),
            "eligible": len(snapshots),
        }
    )
    return 0 if snapshots else 2


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--market", required=True, choices=("kr", "us"))
    parser.add_argument("--date", type=date.fromisoformat, default=None)
    parser.add_argument(
        "--compare",
        action="store_true",
        help="recompute --date and diff against the stored rows (read-only)",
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
        lambda: run(args.market, args.date, commit=args.commit, compare=args.compare),
        args,
    )


if __name__ == "__main__":
    sys.exit(main())
