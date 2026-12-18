import json
from datetime import UTC, datetime, timedelta

import polars as pl

from barlab.confluence import combos, study
from barlab.confluence.events import EVENT_SCHEMA
from tests.test_confluence_study import archive_fixture

AT = datetime(2021, 1, 1, tzinfo=UTC)


def event(evidence, **fields):
    row = dict.fromkeys(EVENT_SCHEMA)
    row.update(
        market="crypto",
        symbol="X",
        tf="1h",
        direction="bull",
        evidence_type=evidence,
        detector=evidence,
        decision_at=AT,
        available_at=AT,
        zone_lo=100.0,
        zone_hi=110.0,
        trend_structure_1d="up",
    )
    return {**row, **fields}


def test_exact_evidence_needs_same_bar_available_peers_and_direct_zone_overlap():
    rows = [
        event("order_block"),
        event("sweep", zone_lo=110.0, zone_hi=115.0),
        event("sweep", zone_lo=110.0, zone_hi=115.0),
        event("channel_touch", zone_lo=108.0, zone_hi=109.0),
        event("fvg", zone_lo=114.0, zone_hi=120.0),
        event("fakeout", available_at=AT + timedelta(minutes=1)),
        event("fvg", decision_at=AT - timedelta(hours=1)),
        event("fvg", direction="bear"),
        event("fvg", market="other"),
        event("fvg", symbol="Y"),
        event("fvg", tf="4h"),
        event("level_touch", zone_lo=None),
        event("neckline_retest", detector="neckline_retest_control"),
        event("pattern:neckline"),
    ]
    grouped = combos.group_candidates(pl.DataFrame(rows, schema=EVENT_SCHEMA))
    assert grouped["combination"].to_list() == [
        "channel_touch+order_block+sweep",
        "fvg+order_block+sweep",
        "fvg+order_block+sweep",
        "channel_touch+order_block",
        "fvg+sweep",
        "channel_touch+fakeout+order_block+sweep",
        "fvg",
        "fvg",
        "fvg",
        "fvg",
        "fvg",
        "level_touch",
    ]


def test_regime_uses_only_its_own_daily_structure():
    candidates = combos.group_candidates(
        pl.DataFrame(
            [
                event("fvg", trend_structure_1d=label, trend_structure_1w="up")
                for label in ("up", "down", "range", None, "other")
            ],
            schema=EVENT_SCHEMA,
        )
    )
    assert candidates["regime"].to_list() == [
        "trend",
        "trend",
        "range",
        "unknown",
        "unknown",
    ]


def test_summary_counts_entries_and_labels_sparse_cells():
    closed = [
        event(
            "order_block",
            decision_at=AT + timedelta(weeks=i % 2),
            entry_at=AT,
            outcome_status="closed",
            net_r=value,
        )
        for i, value in enumerate([1.0, -0.5, 0.0] * 10)
    ]
    real = combos.group_candidates(
        pl.DataFrame(
            closed
            + [
                event("order_block", entry_at=AT, outcome_status="missing_bar"),
                event("order_block", entry_at=AT, outcome_status="tiny_risk"),
                event("order_block", entry_at=None, outcome_status="missing_bar"),
            ]
        )
    )
    synthetic = real.with_columns(pl.lit(-2.0).alias("net_r"))
    report = combos.statistics(real, [synthetic, synthetic.head(29)])
    assert (
        "| 1h | order_block | trend | 33 | 31 | 30 | 10/10/10 | "
        "0.1667 | 0.1667 to 0.1667 | 1 | -2.0000 | -2.0000 to -2.0000 |"
    ) in report
    assert (
        "| 4h | channel_touch+order_block+sweep | range | 0 | 0 | 0 | 0/0/0 | "
        "not enough data | not enough data | 0 | not enough data | not enough data |"
    ) in report


def test_original_seal_hash_and_dev_runner_isolation(tmp_path, monkeypatch):
    manifest = json.loads(study.DEFAULT_MANIFEST.read_text())

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2027, 1, 2, tzinfo=UTC)

    monkeypatch.setattr(study, "datetime", Later)
    assert (
        study.authorize_window(
            "test", study.canonical_sha256(manifest), study.DEFAULT_MANIFEST
        )
        == manifest
    )

    source = tmp_path / "source"
    dev = archive_fixture(source)
    later = [
        dict(dev, period=month, path=dev["path"].replace("2020-12", month))
        for month in ("2024-04", "2026-07")
    ]
    monkeypatch.setattr(study, "archive_index", lambda _: [dev, *later])
    monkeypatch.setattr(study, "NULL_SEEDS", (925800,))
    out = tmp_path / "out"
    assert combos.main(["--archive-root", str(source), "--out", str(out)]) == 0
    assert (
        (out / "combos-dev-summary.md")
        .read_text()
        .startswith("# Evidence combinations — DEV")
    )
