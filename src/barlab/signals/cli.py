"""Manual KR confirmed daily signals from the desktop (hk 8600, hk 8969).

    python -m barlab.signals [--date YYYY-MM-DD] [--commit]
    python -m barlab.signals --compare --date YYYY-MM-DD

Computes the three v1 signals (52-week-high proximity, volume surge, relative
strength) for one settled KRX session over every active KOSPI/KOSDAQ ``STOCK``
and prints a JSON summary. The default is a dry run that writes nothing. A
commit appends one run row, any definition not yet stored, and the events not
already captured for that session; a re-run never rewrites a first capture.

Reads go through ``AT_PI_READ_DSN`` (``at_barlab_reader``, read-only
transactions). Writes go through ``AT_PI_WRITE_DSN`` (``at_barlab_writer``,
INSERT on the three signal tables only) in one transaction. ``--compare`` is
read-only: it recomputes the session and diffs against what AT already stored.

``--date`` defaults to the latest settled KRX session. A past session may be
named for a comparison run; such a run is marked ``backfilled``. A session that
is not yet settled, not a trading day, or whose collection is too incomplete is
refused with a closed reason (exit code 2).

The schedule is not registered here; see deploy/dagu/barlab-kr-signals/.
"""

from __future__ import annotations

import argparse
import json
import resource
import sys
from collections import Counter
from datetime import date

from barlab.mirror.compare_source import add_source_arguments, run_comparing
from barlab.mirror.reader import open_read_transaction
from barlab.pi import pi_read_transaction

from . import store
from .compare import compare_session
from .krx_calendar import previous_trading_session
from .pipeline import (
    UNIVERSE_BASIS,
    SignalsRefused,
    plan_session,
    today_kst,
)
from .store import DefinitionDrift


def _refusal(reason: str, day: date | None) -> int:
    payload: dict[str, object] = {"status": "refused", "reason": reason}
    if day is not None:
        payload["session_date"] = day.isoformat()
    print(json.dumps(payload, sort_keys=True))
    return 2


def _iso(value: object) -> str | None:
    return value.isoformat() if hasattr(value, "isoformat") else None


def _peak_rss_mb() -> float:
    """Peak resident set of this process in MB (getrusage; macOS bytes, Linux KiB)."""
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss / (1024 * 1024) if sys.platform == "darwin" else rss / 1024


async def _run(day: date | None, *, commit: bool, compare: bool) -> int:
    run_day = today_kst()
    target = day or previous_trading_session(run_day)
    if target is None:
        return _refusal("calendar_unknown", None)
    if compare and commit:
        return _refusal("compare_is_read_only", target)
    try:
        async with open_read_transaction(pi_read_transaction) as reader:
            try:
                plan = await plan_session(reader, target, run_day=run_day)
            except SignalsRefused as exc:
                return _refusal(exc.code, target)
            if compare:
                diff = await compare_session(reader, plan, target)
                diff["peak_rss_mb"] = round(_peak_rss_mb(), 1)
                print(json.dumps(diff, sort_keys=True, default=str))
                return 0 if diff["match"] else 1
    except SignalsRefused as exc:
        return _refusal(exc.code, target)
    versions = {
        name: definition.version for name, definition in plan.definitions.items()
    }
    planned = Counter(f"{event.signal}.{event.stage}" for event in plan.result.events)
    summary: dict[str, object] = {
        "status": "dry_run",
        "session_date": target.isoformat(),
        "backfilled": plan.backfilled,
        "definition_versions": versions,
        "universe_basis": UNIVERSE_BASIS,
        "input_basis_at": _iso(plan.result.input_basis_at),
        "last_good_receipt_at": _iso(plan.result.last_good_receipt_at),
        "counts": plan.counts,
        "planned_events": dict(sorted(planned.items())),
        "peak_rss_mb": round(_peak_rss_mb(), 1),
    }
    if commit:
        writer = await store.connect_writer()
        try:
            try:
                written = await store.write_run(
                    writer, plan, universe_basis=UNIVERSE_BASIS
                )
            except DefinitionDrift as exc:
                return _refusal(f"definition_drift: {exc}", target)
        finally:
            await writer.close()
        summary.update(
            {
                "status": "committed",
                "run_id": written.run_id,
                "computed_at": written.computed_at.isoformat(),
                "events_inserted": written.events_inserted,
                "events_already_captured": len(plan.result.events)
                - written.events_inserted,
            }
        )
    print(json.dumps(summary, sort_keys=True, default=str))
    return 0


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--date", type=date.fromisoformat, default=None)
    parser.add_argument(
        "--compare",
        action="store_true",
        help="recompute --date and diff against stored rows (read-only)",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--commit", action="store_true")
    group.add_argument("--dry-run", action="store_true")
    add_source_arguments(parser)
    args = parser.parse_args(argv)
    if args.compare and args.commit:
        parser.error("--compare is read-only and takes no --commit")
    return args


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    return run_comparing(
        lambda: _run(args.date, commit=bool(args.commit), compare=args.compare),
        args,
    )


if __name__ == "__main__":
    sys.exit(main())
