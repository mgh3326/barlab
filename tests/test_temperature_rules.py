"""Temperature component rules on fixed bar fixtures (hk 8970). No database.

Ported from auto_trader ``tests/services/kr_market_temperature/test_temperature.py``.
Each expectation is derived from the AT rule in the comment above it; the
fixtures are the AT ones, so a divergence from AT shows up here first.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import polars as pl
import pytest

from barlab.temperature import pipeline as temperature

DAY = date(2026, 12, 8)
SESSIONS = [
    DAY - timedelta(days=i)
    for i in range(380, -1, -1)
    if (DAY - timedelta(days=i)).weekday() < 5
]
LAST = len(SESSIONS) - 1


def bar(close=100, high=100, *, settled=True):
    return (str(close), str(high), settled)


def make_grid(universe, sessions=SESSIONS):
    """Dense grid for ``{symbol: {session: (close, high, settled)}}``."""
    index = {day: i for i, day in enumerate(sessions)}
    rows = [
        (symbol, index[day], *values)
        for symbol, series in universe.items()
        for day, values in series.items()
    ]
    closes, highs = [r[2] for r in rows], [r[3] for r in rows]
    (c, h), (c_ok, h_ok), scale = temperature.scaled_prices([closes, highs])
    bars = pl.DataFrame(
        {
            "symbol": [r[0] for r in rows],
            "sidx": [r[1] for r in rows],
            "close": c,
            "high": h,
            "close_ok": c_ok,
            "high_ok": h_ok,
            "settled": [r[4] for r in rows],
        },
        schema={
            "symbol": pl.String,
            "sidx": pl.Int32,
            "close": pl.Int64,
            "high": pl.Int64,
            "close_ok": pl.Boolean,
            "high_ok": pl.Boolean,
            "settled": pl.Boolean,
        },
    )
    symbols = pl.DataFrame({"symbol": list(universe)})
    return temperature.dense_grid(symbols, bars, len(sessions)), scale


def calculate(universe, indicators=None):
    grid, scale = make_grid(universe)
    return temperature.calculate_temperature(grid, SESSIONS, scale, indicators)


def test_component_shares_and_denominators():
    # base: every session close 100, high 100.
    base = dict.fromkeys(SESSIONS, bar())
    positive = {**base, SESSIONS[-2]: bar(99), DAY: bar(105, 110)}
    negative = {**base, DAY: bar(90)}
    recent_listing = {DAY: bar(100)}
    values, counts = calculate(
        {"up": positive, "down": negative, "listing": recent_listing}
    )
    # long: 105*200=21000 > 198*100+99+105=20004 -> 1; 90*200=18000 > 19990 -> 0.
    # short: 105*20=2100 > 18*100+99+105=2004 -> 1; 90*20=1800 > 1990 -> 0.
    # rising: 105 > 99 -> 1; 90 > 100 -> 0.   near_high: 105 >= .95*110 -> 1; 90 >= 95 -> 0.
    # RSI: flat, one -1 then +6 -> avg_gain 6/14, avg_loss 13/14*1/14 -> RSI 86.6 (>=70: +1);
    #      flat then -10 -> avg_gain 0 -> RSI 0 (<=30: -1). Net (1 - 1) * 100 / 2 = 0.
    # Each share is 1 of 2 checked = 50. The listing has one bar -> insufficient_history.
    assert values == dict.fromkeys(temperature.COMPONENTS, 50) | {
        "overheat_minus_oversold": 0
    }
    for count in counts.values():
        assert count == {"checked": 2, "excluded": {"insufficient_history": 1}}


def test_short_history_excludes_only_components_that_need_longer_windows():
    series = dict.fromkeys(SESSIONS[-20:], bar())
    values, counts = calculate({"stock": series | {DAY: bar(90)}})
    # 20 bars: long (200) and near_high (52 weeks) lack history; short: 90*20=1800 <
    # 19*100+90=1990 -> 0; rising 90 > 100 -> 0; RSI flat then -10 -> 0 -> -100.
    assert values == {
        "long_trend": None,
        "short_trend": 0,
        "rising_share": 0,
        "near_high": None,
        "overheat_minus_oversold": -100,
    }
    assert counts["near_high"]["excluded"] == {"insufficient_history": 1}


@pytest.mark.parametrize(
    "component,missing,override,reason",
    [
        # no bar on the session / a bar written the same day / an unsettled or
        # absent history bar / non-finite or non-positive prices (AT order).
        ("rising_share", DAY, None, "missing_session_bar"),
        ("rising_share", DAY, bar(settled=False), "unsettled_bar"),
        ("rising_share", SESSIONS[-2], bar(settled=False), "unsettled_bar"),
        ("rising_share", SESSIONS[-2], None, "missing_history_bar"),
        ("long_trend", SESSIONS[-10], bar("NaN"), "invalid_price"),
        ("near_high", SESSIONS[-7], bar(high=0), "invalid_price"),
        # constant closes: avg_loss is exactly 0 and the last close is not above the
        # first, so the shared RSI stays undefined.
        ("overheat_minus_oversold", None, None, "undefined_rsi"),
    ],
)
def test_exclusion_reason(component, missing, override, reason):
    series = dict.fromkeys(SESSIONS, bar())
    if missing is not None:
        if override is None:
            del series[missing]
        else:
            series[missing] = override
    values, counts = calculate({"stock": series})
    assert values[component] is None
    assert counts[component] == {"checked": 0, "excluded": {reason: 1}}


def test_first_problem_in_session_order_names_the_reason():
    # AT walks the window oldest first: a gap before an unsettled bar is a gap.
    series = dict.fromkeys(SESSIONS, bar())
    del series[SESSIONS[-5]]
    series[SESSIONS[-3]] = bar(settled=False)
    _, counts = calculate({"stock": series})
    assert counts["short_trend"]["excluded"] == {"missing_history_bar": 1}
    series = dict.fromkeys(SESSIONS, bar())
    series[SESSIONS[-5]] = bar(settled=False)
    del series[SESSIONS[-3]]
    _, counts = calculate({"stock": series})
    assert counts["short_trend"]["excluded"] == {"unsettled_bar": 1}


def test_ties_and_near_high_inclusive_boundary():
    series = dict.fromkeys(SESSIONS, bar(95, 100))
    values, _ = calculate({"stock": series})
    # close == mean is not above it (0); 95 >= .95 * 100 is inclusive (1).
    assert values == {
        "long_trend": 0,
        "short_trend": 0,
        "rising_share": 0,
        "near_high": 100,
        "overheat_minus_oversold": None,
    }


def test_scaled_prices_keep_decimal_comparisons_exact():
    # 94.99 < .95 * 100 = 95 while 95.00 is on the boundary: needs exact decimals.
    for close, expected in (("94.99", 0), ("95.00", 100)):
        series = dict.fromkeys(SESSIONS, bar(close, "100.00"))
        assert calculate({"s": series})[0]["near_high"] == expected


def window_prices(series):
    return [float(series[day][0]) for day in SESSIONS[-RSI_WINDOW:]]


RSI_WINDOW = 250


def stored(rsi, prices):
    return {
        "rsi14": rsi,
        "rsi_input_fingerprint": temperature.input_fingerprint(prices),
    }


def test_rsi_inclusive_thresholds_and_net_points_from_a_matching_stored_value():
    series = dict.fromkeys(SESSIONS, bar())
    prices = window_prices(series)
    assert len(prices) == 250
    # AT: net = int(rsi >= 70) - int(rsi <= 30), both inclusive.
    for rsi, expected in [(70, 100), (30, -100), (50, 0), (70.0001, 100)]:
        values, _ = calculate({"stock": series}, {"stock": stored(rsi, prices)})
        assert values["overheat_minus_oversold"] == expected


def test_stored_value_is_ignored_when_its_fingerprint_differs():
    series = dict.fromkeys(SESSIONS, bar())
    wrong = stored(70, [1.0])
    values, counts = calculate({"stock": series}, {"stock": wrong})
    assert values["overheat_minus_oversold"] is None
    assert counts["overheat_minus_oversold"]["excluded"] == {"undefined_rsi": 1}


def pandas_rsi(close):
    """AT ``calculate_rsi_series`` (app.services.technical_math), verbatim."""
    close = pd.Series(close)
    delta = close.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = (-delta).where(delta < 0, 0.0)
    avg_gain = gain.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def test_polars_rsi_matches_the_pandas_formula_and_a_stored_value_is_equivalent():
    rng = np.random.default_rng(7)
    closes = np.round(100 + np.cumsum(rng.normal(0, 1.5, len(SESSIONS))), 0)
    closes = np.maximum(closes, 1)
    series = {day: bar(int(c), int(c)) for day, c in zip(SESSIONS, closes, strict=True)}
    grid, scale = make_grid({"stock": series})
    rsi = temperature.rsi_windows(grid, ["stock"], LAST, scale)
    expected = pandas_rsi(closes[-250:])
    assert rsi["rsi"][0] == pytest.approx(expected.iloc[-1], abs=1e-9)
    prices = [float(c) for c in closes[-250:]]
    assert rsi["prices"][0].to_list() == prices
    plain, _ = calculate({"stock": series})
    cached, _ = calculate(
        {"stock": series}, {"stock": stored(expected.iloc[-1], prices)}
    )
    assert plain == cached


def test_stored_rsi_with_a_revised_window_is_recomputed():
    series = dict.fromkeys(SESSIONS, bar())
    series[DAY] = bar(1010, 1010)
    old = window_prices(dict.fromkeys(SESSIONS, bar()))
    values, _ = calculate({"stock": series}, {"stock": stored(30, old)})
    # flat then +910: avg_loss 0 -> undefined, strictly non-decreasing and rose -> +1.
    assert values["overheat_minus_oversold"] == 100


def test_strictly_rising_window_is_overheated():
    series = {day: bar(100 + i) for i, day in enumerate(SESSIONS[-15:])}
    values, counts = calculate({"stock": series})
    # 15 rising closes: no loss at all -> RSI undefined -> non-decreasing and rose -> +1.
    assert values["overheat_minus_oversold"] == 100
    assert counts["overheat_minus_oversold"] == {"checked": 1, "excluded": {}}


def test_rsi_seed_stops_at_the_first_unknown_session():
    # A gap 20 sessions back: the Wilder seed is the 15-bar window plus only the
    # known sessions after the gap, so the gap changes nothing for the base window.
    series = dict.fromkeys(SESSIONS, bar())
    del series[SESSIONS[-20]]
    grid, scale = make_grid({"stock": series})
    extension = temperature._rsi_extension(grid, LAST)
    assert extension["extension"].to_list() == [4]  # sessions -19..-16


def test_composite_v1():
    values = dict(
        zip(temperature.COMPONENTS, (18.6, 72.4, 77.8, 4.9, 4.4), strict=True)
    )
    # (18.6 + 72.4 + 77.8 + 4.9 + 4.4 + 50) / 5 = 45.62
    assert temperature.composite(values) == pytest.approx(45.62)
    assert temperature.composite(values | {"short_trend": None}) is None
