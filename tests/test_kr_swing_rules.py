"""KR swing fixed-bar rule tests. No database.

Every expected number below is derived from the AT hk 8231 rule copied in the
test docstring: close > prior 200-session high, SMA20 > SMA60 > SMA120,
20-session median traded value >= 3e9 KRW, next-open entry with a +3% gap cap,
and horizon returns net of 25 bp. The fixtures are fixed and small enough that
the derivation is part of the assertion, not a snapshot of this port.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from barlab.kr_swing import rules
from barlab.kr_swing.pipeline import window_metrics
from barlab.kr_swing.rules import Bar

START = date(2026, 1, 2)


def _bar(
    index: int,
    close: str,
    *,
    high: str | None = None,
    low: str | None = None,
    open_: str | None = None,
    value: str = "5000000000",
) -> Bar:
    c = Decimal(close)
    return Bar(
        session=START + timedelta(days=index),
        open=Decimal(open_) if open_ is not None else c,
        high=Decimal(high) if high is not None else c,
        low=Decimal(low) if low is not None else c,
        close=c,
        value=Decimal(value),
    )


def _rising(count: int, *, value: str = "5000000000") -> list[Bar]:
    return [_bar(i, str(100 + i), value=value) for i in range(count)]


def _evaluation(bars: list[Bar]) -> rules.Evaluation:
    metrics = window_metrics(bars)
    assert metrics is not None
    return rules.evaluation_from_windows(
        session=bars[-1].session,
        close=bars[-1].close,
        prior_high=metrics.prior_high,
        sma=metrics.sma,
        median_value=metrics.median_value,
        relative_strength=metrics.relative_strength,
    )


def test_pre_registered_constants_are_locked() -> None:
    assert rules.RULE_VERSION == "kr-swing-200d-v1"
    assert rules.BREAKOUT_LOOKBACK == 200
    assert (rules.SMA_SHORT, rules.SMA_MID, rules.SMA_LONG) == (20, 60, 120)
    assert rules.VALUE_FLOOR_KRW == Decimal("3000000000")
    assert rules.GAP_CAP == Decimal("0.03")
    assert rules.TARGET_RETURN == Decimal("0.10")
    assert rules.STOP_RETURN == Decimal("-0.07")
    assert rules.ROUND_TRIP_COST == Decimal("0.0025")
    assert rules.HORIZONS == (1, 5, 20)
    assert rules.DISPLAY_ONLY_SYMBOLS == frozenset({"267260", "034020"})


def test_fixed_rising_fixture_matches_the_derived_at_window_values() -> None:
    """Closes 100..300 and constant 5e9 value give exact hand-derived values.

    AT derivation: prior high is close 299; SMA20 is mean(281..300)=290.5,
    SMA60 mean(241..300)=270.5, SMA120 mean(181..300)=240.5; median value is
    5e9; the 20-session return base is close 280, so RS is evaluated in AT order as 300/280-1
    (not the algebraically reassociated 1/14; Decimal rounding order is part of
    the stored string).
    """
    evaluation = _evaluation(_rising(201))
    assert evaluation.prior_high == Decimal("299")
    assert evaluation.sma[20] == Decimal("290.5")
    assert evaluation.sma[60] == Decimal("270.5")
    assert evaluation.sma[120] == Decimal("240.5")
    assert evaluation.median_value == Decimal("5000000000")
    assert evaluation.relative_strength == Decimal("300") / Decimal("280") - Decimal(1)
    assert evaluation.group_a and evaluation.group_b
    conditions = evaluation.conditions()
    assert conditions["sma20"] == "290.5"
    assert conditions["median_value_krw"] == "5000000000"


def test_even_median_uses_the_mean_of_the_two_middle_values_exactly() -> None:
    """For last values 1e9..20e9, the AT median is (10e9+11e9)/2 = 10.5e9."""
    bars = _rising(200, value="1000000000")
    for index in range(181, 201):
        rank = index - 180
        bars.append(_bar(index, str(100 + index), value=str(rank * 1_000_000_000)))
    metrics = window_metrics(bars)
    assert metrics is not None
    assert metrics.median_value == Decimal("10500000000")


def test_short_history_is_not_evaluated() -> None:
    assert window_metrics(_rising(120)) is None


def test_close_equal_to_prior_high_is_not_a_breakout() -> None:
    bars = _rising(200)
    bars.append(_bar(200, str(bars[-1].high)))
    evaluation = _evaluation(bars)
    assert evaluation.breakout is False
    assert evaluation.group_a is False


def test_low_median_value_blocks_group_a_but_not_group_b() -> None:
    bars = _rising(201, value="1000000")
    evaluation = _evaluation(bars)
    assert evaluation.breakout is True
    assert evaluation.value_ok is False
    assert evaluation.group_a is False
    assert evaluation.group_b is True


def test_falling_averages_block_alignment() -> None:
    declining = [_bar(i, str(500 - i)) for i in range(200)]
    evaluation = _evaluation([*declining, _bar(200, "520")])
    assert evaluation.breakout is True
    assert evaluation.aligned is False
    assert evaluation.group_a is False


def test_select_control_is_deterministic_and_excludes_group_a() -> None:
    candidates = {
        "000001": (Decimal("0.30"), Decimal("9e9")),
        "000002": (Decimal("0.20"), Decimal("8e9")),
        "000003": (Decimal("0.10"), Decimal("1e9")),
        "000004": (Decimal("0.05"), Decimal("7e9")),
    }
    picked = rules.select_control(candidates, count=2, exclude=frozenset({"000001"}))
    assert "000001" not in picked
    assert len(picked) == 2
    assert picked == rules.select_control(
        candidates, count=2, exclude=frozenset({"000001"})
    )


def test_label_waits_for_the_horizon_to_settle() -> None:
    forward = [_bar(300 + i, "101") for i in range(3)]
    rows = rules.label(Decimal("100"), forward)
    horizons = {(row.kind, row.horizon) for row in rows}
    assert ("horizon", 1) in horizons
    assert ("horizon", 5) not in horizons
    assert ("first_touch", 20) not in horizons


def test_next_open_entry_and_net_return_after_cost() -> None:
    """AT derivation: entry 101, exit 101, gross 0, net 0 - 0.0025."""
    forward = [_bar(300, "101", open_="101", high="102", low="100")]
    (row,) = [r for r in rules.label(Decimal("100"), forward) if r.horizon == 1]
    assert row.fill_status == "filled"
    assert row.entry_price == Decimal("101")
    assert row.net_return == Decimal("-0.0025")


def test_open_gap_above_cap_is_unfilled_with_no_return() -> None:
    """AT derivation: open 104 is above close 100 * 1.03, so no fill/return."""
    forward = [_bar(300, "120", open_="104", high="105", low="103")]
    (row,) = [r for r in rules.label(Decimal("100"), forward) if r.horizon == 1]
    assert row.fill_status == "unfilled_gap"
    assert row.entry_price is None
    assert row.net_return is None


def test_first_touch_target_stop_and_same_bar_unresolved() -> None:
    """Target is entry*1.10=110 and stop entry*0.93=93 for an entry of 100."""
    entry_bar = _bar(300, "100", open_="100", high="100", low="100")
    quiet = [_bar(301 + i, "100") for i in range(18)]
    target_hit = _bar(319, "100", high="111", low="99")
    (first,) = [
        r for r in rules.label(Decimal("100"), [entry_bar, *quiet, target_hit]) if r.kind == "first_touch"
    ]
    assert first.touch_result == "target"

    both = _bar(319, "100", high="111", low="92")
    (unresolved,) = [
        r for r in rules.label(Decimal("100"), [entry_bar, *quiet, both]) if r.kind == "first_touch"
    ]
    assert unresolved.touch_result == "unresolved"

    stop_hit = _bar(319, "100", high="101", low="92")
    (stopped,) = [
        r for r in rules.label(Decimal("100"), [entry_bar, *quiet, stop_hit]) if r.kind == "first_touch"
    ]
    assert stopped.touch_result == "stop"


def test_non_positive_open_is_pending_not_a_return() -> None:
    assert rules.decide_entry(Decimal("100"), _bar(300, "100", open_="0")) is None


def test_stored_entry_is_not_changed_by_a_later_revision_of_the_entry_bar() -> None:
    stored = ("filled", Decimal("101"))
    forward = [
        _bar(300, "101", open_="104", high="105", low="100"),
        _bar(301, "102"),
    ]
    (row,) = [
        r
        for r in rules.label(Decimal("100"), forward, decision=stored)
        if r.horizon == 1
    ]
    assert row.fill_status == "filled"
    assert row.entry_price == Decimal("101")
