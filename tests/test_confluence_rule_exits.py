from datetime import timedelta
from math import nextafter

import polars as pl
import pytest

from barlab.confluence import combos, rule_exits
from barlab.confluence.events import EVENT_SCHEMA
from barlab.confluence.rule_outcomes import label_rule_outcomes
from tests.test_confluence_combos import AT, event

HOUR = timedelta(hours=1)


def outcomes(
    kind,
    candles,
    *,
    signal=2,
    stop=95.0,
    short=False,
    peer=False,
    hours=None,
    zone=None,
):
    hours = list(range(len(candles))) if hours is None else hours
    close_at = AT + (hours[signal] + 1) * HOUR
    if zone is None:
        zone = (130.0, 140.0) if short else (100.0, 110.0)
    rows = [
        event(
            kind,
            decision_at=close_at,
            available_at=close_at,
            direction="bear" if short else "bull",
            zone_lo=zone[0],
            zone_hi=zone[1],
            invalidation=240 - stop if short else stop,
        )
    ]
    if peer:
        rows.append(
            {**rows[0], "evidence_type": "channel_touch", "detector": "channel_touch"}
        )
    bars = pl.DataFrame(
        [
            {
                "symbol": "X",
                "time": AT + hours[index] * HOUR,
                "open": 240 - close if short else close,
                "high": 240 - low if short else high,
                "low": 240 - high if short else low,
                "close": 240 - close if short else close,
            }
            for index, (low, high, close) in enumerate(candles)
        ]
    )
    grouped = combos.group_candidates(pl.DataFrame(rows, schema=EVENT_SCHEMA))
    return label_rule_outcomes(grouped, {"1h": bars})


@pytest.mark.parametrize("short", [False, True])
def test_ob_partial_fill_half_take_then_stop_at_weighted_entry(short):
    result = outcomes(
        "order_block",
        [
            (100, 120, 110),
            (95, 110, 100),
            (100, 130, 125),
            (110, 130, 120),
            (105, 130, 120),
            (106, 130, 122),
            (99, 140, 110),
        ],
        short=short,
        peer=True,
    ).to_dicts()
    rule, channel = result
    assert rule["entry_at"] == AT + 3 * HOUR
    assert [rule[f"filled_{level}"] for level in ("near", "mid", "far")] == [
        True,
        True,
        None,
    ]
    assert rule["t1_hit"] and rule["exit_reason"] == "break_even"
    average = 132.5 if short else 107.5
    assert rule["net_r"] == pytest.approx((0.25 * 22.5 - 0.0025 * 0.5 * average) / 8.75)
    assert channel["outcome_status"] == "no_rule"
    assert channel["combination"] == rule["combination"] == "channel_touch+order_block"


def test_fvg_far_fill_and_stop_coincide_and_override_target():
    rule = outcomes(
        "fvg",
        [(90, 100, 95), (95, 125, 120), (110, 130, 120), (100, 140, 120)],
        stop=90,
    ).row(0, named=True)
    assert rule["filled_far"] and rule["exit_reason"] == "stop"
    assert rule["t1_hit"] is False
    assert rule["net_r"] == pytest.approx(-1 - 0.0025 * 103.75 / 3.75)


def test_fvg_formation_uses_all_three_bars():
    rule = outcomes(
        "fvg",
        [
            (90, 100, 95),
            (95, 125, 120),
            (110, 115, 113),
            (110, 120, 118),
            (111, 122, 119),
            (110, 129, 121),
            (110, 124, 120),
        ],
    ).row(0, named=True)
    assert rule["t1_hit"] and rule["exit_reason"] == "break_even"
    assert rule["net_r"] == pytest.approx((0.125 * 15 - 0.0025 * 0.25 * 110) / 3.75)


@pytest.mark.parametrize("target, status", [(116.875, "closed"), (116.87, "skipped_r")])
def test_ob_full_fill_average_defines_inclusive_r_filter(target, status):
    rule = outcomes(
        "order_block",
        [(100, 110, 105), (95, 110, 100), (100, target, 115), (95, 120, 110)],
    ).row(0, named=True)
    assert rule["outcome_status"] == status
    if status == "closed":
        assert rule["exit_reason"] == "stop" and rule["filled_far"]
    else:
        assert rule["entry_at"] is None and not rule["split_posted"]


def test_sweep_reclaim_close_and_confirmed_opposite_pivot_targets():
    history = [
        (105, high, 110) for high in (112, 114, 125, 114, 112, 114, 135, 114, 112)
    ]
    rule = outcomes(
        "sweep",
        [*history, (100, 120, 110), (104, 135, 120)],
        signal=9,
        stop=100,
    ).row(0, named=True)
    assert rule["entry_at"] == AT + 10 * HOUR
    assert rule["t1_hit"] and rule["exit_reason"] == "target2"
    assert rule["net_r"] == pytest.approx((0.5 * 15 + 0.5 * 25 - 0.0025 * 110) / 10)
    assert rule["split_posted"] is False


def test_sweep_does_not_use_unconfirmed_swing_or_its_signal_wick_as_exit():
    history = [(105, high, 110) for high in (112, 114, 125, 114, 112, 114, 140)]
    rule = outcomes(
        "sweep",
        [*history, (100, 130, 110), (104, 129, 120), (110, 135, 125)],
        signal=7,
        stop=100,
    ).row(0, named=True)
    assert rule["entry_at"] == AT + 8 * HOUR
    assert rule["t1_hit"] and rule["exit_reason"] == "break_even"


def test_comparison_counts_skips_and_denominates_fills_by_posted_ladders():
    closed = outcomes(
        "order_block",
        [(100, 110, 105), (95, 110, 100), (100, 120, 115), (95, 120, 110)],
    )
    skipped = outcomes(
        "order_block",
        [(100, 110, 105), (95, 110, 100), (100, 116, 115), (95, 120, 110)],
    )
    reference = "| 1h | order_block | trend | 5 | 4 | 3 | 1/2/0 | 0.1 | -0.1 to 0.2 | 0 | not enough data | not enough data |"
    rows = rule_exits.comparison(pl.concat([closed, skipped]), [], reference)
    assert "| trend | #33 | 5 | 4 | 3 |" in rows
    assert "| trend | Rule | 2 | 1 | 1 | 0/1/0 | not enough data |" in rows
    assert "| 1 | 1/1 (100.0%) | 1/1 (100.0%) | 1/1 (100.0%) |" in rows


def test_runner_uses_only_dev_bars_for_actual_and_null(tmp_path, monkeypatch):
    from barlab.confluence import study
    from tests.test_confluence_study import archive_fixture

    source = tmp_path / "source"
    dev = archive_fixture(source)
    later = [
        dict(dev, period=month, path=dev["path"].replace("2020-12", month))
        for month in ("2024-04", "2026-07")
    ]
    monkeypatch.setattr(study, "archive_index", lambda _: [dev, *later])
    monkeypatch.setattr(study, "NULL_SEEDS", (925800,))
    out = tmp_path / "out"
    rule_exits.run(source, out)
    report = (out / "rule-exits-dev-summary.md").read_text()
    assert "| 1h | order_block | trend | #33 |" in report
    assert "| 1h | order_block | trend | Rule |" in report
    assert len(list(out.glob("_cache/*/*/*.parquet"))) == 2


def test_adjacent_fvg_prices_keep_positive_full_fill_risk():
    far = 1.0
    near = nextafter(far, 2.0)
    rule = outcomes(
        "fvg",
        [(0.9, far, 0.95), (0.98, 1.1, 1.05), (near, 1.15, 1.1), (far, 1.2, 1.1)],
        zone=(far, near),
    ).row(0, named=True)
    assert rule["outcome_status"] == "closed"
    assert rule["exit_reason"] == "stop" and rule["filled_far"]
    assert rule["net_r"] == pytest.approx(
        -1 - 0.0025 / (0.375 * (near - far)), rel=1e-15
    )


@pytest.mark.parametrize(
    "kind,hours", [("fvg", [0, 2, 3, 4]), ("order_block", [0, 1, 3, 4])]
)
def test_formation_gap_keeps_candidate_without_scoring(kind, hours):
    rule = outcomes(
        kind,
        [(90, 100, 95), (95, 125, 105), (110, 130, 125), (95, 140, 120)],
        hours=hours,
    ).row(0, named=True)
    assert rule["combination"] == kind
    assert rule["outcome_status"] == "missing_formation"
    assert rule["entry_at"] is None and rule["net_r"] is None
