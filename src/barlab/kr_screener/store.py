"""Read and atomically append the existing KR screener publications."""

import json
from dataclasses import asdict
from datetime import date, datetime
from uuid import UUID, uuid4

import asyncpg

from .evaluation import Evaluation
from .grades import DEFINITION_VERSION
from .inputs import SessionInputs

_INSERT_RUN = """
    INSERT INTO public.kr_screener_runs (
        id, preset_id, preset_version, session_date, computed_at, cutoff, input_basis,
        status, checked, passed, undeterminable_symbols, undeterminable, missing_metrics, caveats
    ) VALUES (
        $1, $2, $3, $4, $5, $6, $7::jsonb,
        $8, $9, $10, $11, $12::jsonb, $13::jsonb, $14::jsonb
    )
"""
_INSERT_ROWS = """
    INSERT INTO public.kr_screener_rows (run_id, symbol, rank, metric_values)
    VALUES ($1, $2, $3, $4::jsonb)
"""
_LATEST_RUN = """
    WITH latest AS (
        SELECT id, preset_id, preset_version AS version, session_date, computed_at,
               cutoff, input_basis, status, checked, passed, undeterminable_symbols,
               undeterminable, missing_metrics, caveats
        FROM public.kr_screener_runs
        WHERE preset_id = $1 AND session_date = $2
        ORDER BY computed_at DESC, id DESC
        LIMIT 1
    )
    SELECT latest.*, ARRAY(
        SELECT DISTINCT peer.preset_id
        FROM public.kr_screener_runs AS peer
        WHERE peer.preset_id = ANY($3::text[])
          AND peer.session_date = latest.session_date
          AND peer.computed_at = latest.computed_at
          AND peer.cutoff = latest.cutoff AND peer.input_basis = latest.input_basis
        ORDER BY peer.preset_id
    ) AS preset_scope
    FROM latest
"""
_RUN_ROWS = """
    SELECT symbol, rank, metric_values
    FROM public.kr_screener_rows
    WHERE run_id = $1
    ORDER BY rank
"""
_INSERT_GRADE_RUN = """
    INSERT INTO public.kr_grade_runs (
        id, definition_version, session_date, computed_at, cutoff, input_basis, row_count
    ) VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7)
"""
_INSERT_GRADE_ROWS = """
    INSERT INTO public.kr_grade_rows (
        run_id, symbol, ordinal, sector, points, letters, missing_inputs, reasons
    ) VALUES ($1, $2, $3, $4, $5::jsonb, $6::jsonb, $7::jsonb, $8::jsonb)
"""
_LATEST_GRADE_RUN = """
    SELECT id, definition_version, session_date, cutoff, input_basis, row_count
    FROM public.kr_grade_runs
    WHERE session_date = $1
    ORDER BY computed_at DESC, id DESC
    LIMIT 1
"""
_GRADE_ROWS = """
    SELECT symbol, ordinal, sector, points, letters, missing_inputs, reasons
    FROM public.kr_grade_rows
    WHERE run_id = $1
    ORDER BY ordinal
"""
_RUN_JSON = ("input_basis", "undeterminable", "missing_metrics", "caveats")
_GRADE_ROW_JSON = ("points", "letters", "missing_inputs", "reasons")


def dumps(value: object) -> str:
    return json.dumps(value, default=str, ensure_ascii=False)


def run_payload(inputs: SessionInputs, evaluation: Evaluation) -> dict:
    summary = evaluation.summary()
    summary.pop("family")
    return {
        **summary,
        "session_date": inputs.day,
        "cutoff": inputs.cutoff,
        "input_basis": inputs.basis,
        "missing_metrics": list(evaluation.missing_metrics),
        "rows": [
            {
                "symbol": row.symbol,
                "rank": row.rank,
                "metric_values": json.loads(dumps(row.values)),
            }
            for row in evaluation.ranked
        ],
    }


def grade_payload(inputs: SessionInputs) -> dict:
    return {
        "definition_version": DEFINITION_VERSION,
        "session_date": inputs.day,
        "cutoff": inputs.cutoff,
        "input_basis": inputs.basis,
        "row_count": len(inputs.grades),
        "rows": [
            {"ordinal": ordinal, **json.loads(dumps(asdict(row)))}
            for ordinal, row in enumerate(inputs.grades, start=1)
        ],
    }


async def persist(
    db: asyncpg.Connection,
    inputs: SessionInputs,
    evaluation: Evaluation,
    *,
    computed_at: datetime,
) -> UUID:
    if inputs.unavailable_reason or evaluation.unavailable_reason:
        raise ValueError("입력 근거가 부족해 프리셋 결과를 발행할 수 없습니다.")
    run_id = uuid4()
    run = run_payload(inputs, evaluation)
    async with db.transaction():
        await db.execute(
            _INSERT_RUN,
            run_id,
            run["preset_id"],
            run["version"],
            inputs.day,
            computed_at,
            inputs.cutoff,
            dumps(inputs.basis),
            run["status"],
            run["checked"],
            run["passed"],
            run["undeterminable_symbols"],
            dumps(run["undeterminable"]),
            dumps(run["missing_metrics"]),
            dumps(run["caveats"]),
        )
        if run["rows"]:
            await db.executemany(
                _INSERT_ROWS,
                [
                    (run_id, row["symbol"], row["rank"], dumps(row["metric_values"]))
                    for row in run["rows"]
                ],
            )
    return run_id


async def persist_grades(
    db: asyncpg.Connection,
    inputs: SessionInputs,
    *,
    computed_at: datetime,
) -> UUID:
    if inputs.unavailable_reason or not inputs.grades:
        raise ValueError("입력 근거가 부족해 업종 등급을 발행할 수 없습니다.")
    run_id = uuid4()
    run = grade_payload(inputs)
    async with db.transaction():
        await db.execute(
            _INSERT_GRADE_RUN,
            run_id,
            DEFINITION_VERSION,
            inputs.day,
            computed_at,
            inputs.cutoff,
            dumps(inputs.basis),
            run["row_count"],
        )
        await db.executemany(
            _INSERT_GRADE_ROWS,
            [
                (
                    run_id,
                    row["symbol"],
                    row["ordinal"],
                    row["sector"],
                    *(dumps(row[key]) for key in _GRADE_ROW_JSON),
                )
                for row in run["rows"]
            ],
        )
    return run_id


def _decode(record: asyncpg.Record, fields: tuple[str, ...]) -> dict:
    row = dict(record)
    for key in fields:
        row[key] = json.loads(row[key])
    return row


async def latest_run(
    db: asyncpg.Connection,
    preset: str,
    day: date,
    catalog: list[str],
) -> dict | None:
    run = await db.fetchrow(_LATEST_RUN, preset, day, catalog)
    if run is None:
        return None
    rows = await db.fetch(_RUN_ROWS, run["id"])
    return {
        **_decode(run, _RUN_JSON),
        "rows": [_decode(row, ("metric_values",)) for row in rows],
    }


async def latest_grades(db: asyncpg.Connection, day: date) -> dict | None:
    run = await db.fetchrow(_LATEST_GRADE_RUN, day)
    if run is None:
        return None
    rows = await db.fetch(_GRADE_ROWS, run["id"])
    return {
        **_decode(run, ("input_basis",)),
        "rows": [_decode(row, _GRADE_ROW_JSON) for row in rows],
    }
