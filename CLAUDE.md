# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

barlab is a **public** repository for chart-pattern research on session-aware minute bars. It also holds Polars ports of batch jobs from the `auto_trader` repo. In code and docs, "AT" means auto_trader, "pi" is the Postgres host serving AT's data, "desktop" is the research machine, and "hk NNNN" is a task ID in an external tracker.

## Commands

Python 3.13 and uv. CI's `verify` job runs the sync, both ruff commands and the full test suite.

```sh
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest -q                                   # full suite, several minutes
uv run --locked pytest -q tests/test_signals_rules.py       # one file
uv run --locked pytest -q tests/test_purity.py -k <name>    # one test
python3 scripts/check_public.py                             # hygiene scan of HEAD (--staged for the index)
git config core.hooksPath .githooks                         # run that scan on staged files at commit
```

Tests use synthetic fixtures and need no database. There is no pytest-asyncio: decorate `async def` tests with `tests.aio.aio`. `tests.fakes.FakeStore` stands in for the research database.

CI's `migration` job applies `db/migrations` with Goose to a TimescaleDB container and requires the baseline schema to equal `tests/fixtures/auto_trader_schema.sql`.

## Two databases

| | Research DB (desktop TimescaleDB) | pi Postgres |
|---|---|---|
| Holds | Long-history minute bars, load manifests | Daily bars, official KRX bars, universe, derived AT tables |
| Env | `RESEARCH_PG_DSN` | `AT_PI_READ_DSN` (read-only role), `AT_PI_WRITE_DSN` (writer role) |
| Schema owner | `db/migrations/` here | auto_trader |
| Code | `minute_store/` | `pi.py` and the ported job packages |

DSNs come from the process environment only. Changes to pi tables or grants are made in auto_trader, not here.

The research tables are shared with fillwire, a separate collector that writes the same columns, so don't rename or retype them. Migrations are forward-only, and applying them to the research DB needs operator approval.

## Minute store

The `barlab` CLI (`minute_store/cli.py`) has `load-us-corpus`, `load-toss`, `fetch-binance` and `load-binance`. The three loaders accept `--dry-run`, which reads and validates without a DB. Loads restart per file (or symbol) through `load_manifest`, and inserts are `ON CONFLICT DO NOTHING`, so the first stored row wins.

- `time_utc` is always the bar **start**. Session labels come from `session.py`; `purity.py` decides whether a bar's venue, volume and price basis are usable.
- Keep source quirks as stored (padding rows, combined-venue Toss bars, synthetic `value`) and judge them at read time. Never fill in missing minutes.
- The US corpus has a sealed holdout (sessions 2025-01-01 to 2026-07-31). The loader aborts if it meets one; don't read or work around it.

Column meanings are in `src/barlab/minute_store/README.md`; the session and purity rules are in `contracts/minute-bars.md`.

## Ported AT jobs

`signals`, `temperature`, `technical_rating`, `kr_swing`, `kr_screener`, `daily_indicators` and `screener_snapshots` each recompute something AT already stores, and run as `python -m barlab.<package>`. Most split into:

- `pipeline.py`: reads and Polars computation, no writes
- `store.py`: the only writer of that package's tables
- `compare.py`: read-only diff against the rows AT stored
- `cli.py`: the default is a dry run; `--commit` writes, `--compare` diffs. Exit codes (`job.run_job`): 0 done, 1 compare mismatch only, 2 refused or failed

What spans the packages:

- **Parity is the requirement.** Output must match AT's stored rows, including refusal reasons and the text form of numbers. Odd-looking arithmetic (scaled integers, exact `Decimal`, fused Wilder math) is there for that reason. Golden fixtures in `tests/fixtures/` pin it, and `--compare` checks it against live rows.
- **Settled bars only.** In the KR jobs a daily bar generally counts once its last write falls on a KST date after its session, with official KRX rows as an overlay. A run with incomplete collection is refused rather than partly written.
- **Definitions are versioned.** Changing a rule or parameter means a new definition version, not an edit; `signals` refuses a definition whose stored hash differs.
- **Writes are insert-only** with `ON CONFLICT DO NOTHING` or appended revisions. The exception is `screener_snapshots`, which upserts changed rows.
- **Shared code sits at the top level**: `session.py` (the exchange calendars and KRX notice closures), `krx_calendar.py`, `kst.py`, `pi.py` (connections and write helpers) and `job.py`. The frame builders in `signals.pipeline` and `signals.rules` are also imported by other jobs. A change to any of these can move several outputs. `signals/krx_calendar.py` only re-exports the old path for `patterns.record`.

## Pattern and confluence research

`patterns/` and `confluence/` are original research, not ports of an AT job.

- **Detectors** (`cup_handle`, `diamond`, `consolidation`, `head_shoulders`, `flag_pennant`, `double_top_bottom`) are pure functions over Polars frames, each with a read-only CLI. `cup_handle.py` also holds the shared bar loading, cleaning and CLI parser the others import. Daily bars come from pi; 1h and 4h bars come from fillwire's chart API (`FILLWIRE_CHART_API_URL`, `FILLWIRE_CHART_API_TOKEN`).
- **`patterns.record`** is the only writer here: a dry run by default, and `--commit` appends to AT's `public.chart_pattern_*` tables.
- **`patterns.null`** is the block-bootstrap random-price baseline, reused by the confluence studies.
- **`confluence`** builds events stamped with when they became knowable (`events.py`, which carries no outcome columns) and labels outcomes separately. The studies read an offline Binance archive.

`tests/test_research_golden.py` pins detector, null and confluence output on synthetic bars; its docstring has the re-record command for intended changes.

The confluence study is pre-registered in `docs/research/confluence/PREREG.md`. Its TEST window (2026-07-01 to 2026-12-31) is sealed: don't read those bars or bypass `study.authorize_window`. The hash in `manifest.json` covers `PREREG.md` up to the "DEV-only evidence combinations" heading, so leave that part byte-for-byte unchanged and append new DEV-only studies at the end.

The YAML files in `deploy/dagu/` are unregistered copies of schedules. Registering them and cutting over from AT is the operator's decision.

## Public repository rules

Raw quotes, detailed results and run outputs stay out of Git (`data/`, `runs/` and `artifacts/` are ignored). Only code, contracts, synthetic fixtures and publishable aggregate reports go in. `scripts/check_public.py` also rejects files over 1 MiB, notebook outputs, values in `.env.example`, and symlinks. CI scans every commit in a PR, so removing a violation in a later commit does not clear it.

Docs are written in Korean, sometimes with an English version alongside; update both where both exist.
