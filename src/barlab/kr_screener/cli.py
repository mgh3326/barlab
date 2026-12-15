"""KR 프리셋 스크리너와 업종 등급을 계산합니다."""

import argparse
from collections import defaultdict
from contextlib import nullcontext
from datetime import UTC, date, datetime

from barlab.mirror.compare_source import add_source_arguments, run_comparing
from barlab.mirror.reader import open_read_transaction
from barlab.pi import pi_read_transaction
from barlab.signals.store import connect_writer

from . import store
from .catalog import PRESETS, Preset
from .compare import diff_publication
from .evaluation import evaluate
from .inputs import load_inputs, session_cutoff


async def _compare(reader, day, now, override, presets, *, grades):
    if grades:
        stored = await store.latest_grades(reader, day)
        cutoff = session_cutoff(day, now, override or (stored and stored["cutoff"]))
        inputs = await load_inputs(reader, day, cutoff, (), grades=True)
        diff = diff_publication(store.grade_payload(inputs), stored)
        return {
            "session_date": day,
            "cutoff": cutoff,
            "unavailable_reason": inputs.unavailable_reason,
            **diff,
        }

    catalog = list(PRESETS)
    stored = {
        preset.id: await store.latest_run(reader, preset.id, day, catalog)
        for preset in presets
    }
    batches: dict[tuple[datetime, tuple[str, ...]], list[Preset]] = defaultdict(list)
    selected = tuple(sorted(preset.id for preset in presets))
    for preset in presets:
        latest = stored[preset.id]
        cutoff = session_cutoff(day, now, override or (latest and latest["cutoff"]))
        scope = tuple(latest["preset_scope"]) if latest else selected
        batches[cutoff, scope].append(preset)

    diffs = {}
    for (cutoff, scope), group in batches.items():
        # Preserve the combined source basis of the selected stored batch.
        inputs = await load_inputs(
            reader, day, cutoff, tuple(PRESETS[key] for key in scope)
        )
        for preset in group:
            result = evaluate(
                preset, inputs.universe, unavailable_reason=inputs.unavailable_reason
            )
            diffs[preset.id] = {
                "cutoff": cutoff,
                "unavailable_reason": inputs.unavailable_reason,
                **diff_publication(
                    store.run_payload(inputs, result), stored[preset.id]
                ),
            }
    return {
        "session_date": day,
        "match": all(diff["match"] for diff in diffs.values()),
        "runs": diffs,
    }


async def _run(args: argparse.Namespace) -> int:
    now = datetime.now(UTC)
    day = args.date
    grades = args.command == "grades"
    if grades:
        presets = ()
    elif args.all:
        presets = tuple(PRESETS.values())
    else:
        presets = (PRESETS[args.preset],)
    cutoff = session_cutoff(day, now, args.cutoff)

    async with open_read_transaction(pi_read_transaction) as reader:
        await reader.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        if args.compare:
            diff = await _compare(reader, day, now, args.cutoff, presets, grades=grades)
            print(store.dumps(diff))
            refused = diff.get("unavailable_reason") or any(
                run["unavailable_reason"] for run in diff.get("runs", {}).values()
            )
            return 2 if refused else 0 if diff["match"] else 1
        inputs = await load_inputs(reader, day, cutoff, presets, grades=grades)

    summary = {
        "mode": "refused" if inputs.unavailable_reason else "dry_run",
        "session_date": day,
        "cutoff": cutoff,
        "input_basis": inputs.basis,
        "unavailable_reason": inputs.unavailable_reason,
    }
    computed_at = datetime.now(UTC)
    writer = (
        await connect_writer()
        if args.commit and not inputs.unavailable_reason
        else None
    )
    try:
        if grades:
            summary.update(store.grade_payload(inputs))
            if writer is not None:
                summary["run_id"] = await store.persist_grades(
                    writer, inputs, computed_at=computed_at
                )
        else:
            summary["runs"] = []
            # The latest-run comparison reconstructs the input scope from the
            # committed peers, so the preset batch must publish together.
            async with writer.transaction() if writer is not None else nullcontext():
                for preset in presets:
                    evaluation = evaluate(
                        preset,
                        inputs.universe,
                        unavailable_reason=inputs.unavailable_reason,
                    )
                    run = evaluation.summary()
                    run["top10"] = [
                        {
                            "symbol": row.symbol,
                            "rank": row.rank,
                            "metric_values": row.values,
                        }
                        for row in evaluation.ranked[:10]
                    ]
                    if writer is not None:
                        run["run_id"] = await store.persist(
                            writer, inputs, evaluation, computed_at=computed_at
                        )
                    summary["runs"].append(run)
        if writer is not None:
            summary["mode"] = "committed"
    finally:
        if writer is not None:
            await writer.close()
    print(store.dumps(summary))
    return 2 if inputs.unavailable_reason else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="KR 프리셋을 평가합니다.")
    grades = commands.add_parser("grades", help="KR 업종 등급을 계산합니다.")
    selection = run.add_mutually_exclusive_group(required=True)
    selection.add_argument("--preset", choices=PRESETS)
    selection.add_argument("--all", action="store_true")
    for command in (run, grades):
        command.add_argument("--date", type=date.fromisoformat, required=True)
        command.add_argument("--cutoff", type=datetime.fromisoformat, metavar="ISO8601")
        mode = command.add_mutually_exclusive_group()
        mode.add_argument("--commit", action="store_true")
        mode.add_argument("--dry-run", action="store_true")
        command.add_argument(
            "--compare",
            action="store_true",
            help="최신 발행본의 컷오프로 다시 계산해 저장값과 비교합니다. --cutoff로 변경할 수 있습니다.",
        )
        add_source_arguments(command)
    args = parser.parse_args(argv)
    if args.commit and args.compare:
        parser.error("--compare와 --commit은 함께 사용할 수 없습니다.")
    try:
        return run_comparing(lambda: _run(args), args)
    except ValueError as exc:
        parser.error(str(exc))
