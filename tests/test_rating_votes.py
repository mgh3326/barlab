"""Technical rating votes on fixed bar fixtures (hk 8970). No database.

Ported from auto_trader ``tests/services/technical_rating/test_rating.py``. The
voting rules are the TradingView published ones (AT hk 8628); every expected
value below follows from the rule named in its comment.
"""

from __future__ import annotations

from math import sin

import pytest

from barlab.technical_rating.votes import (
    MA_KEYS,
    OSC_KEYS,
    Bar,
    aggregate,
    awesome,
    bull_bear,
    calculate,
    compare,
    directional,
    ichimoku,
    reversal,
    stochastic,
)


@pytest.mark.parametrize(
    ("rule", "buy", "neutral", "sell"),
    [
        # compare: |a-b| within 1e-12 of the larger magnitude is a tie.
        (compare, (101, 100), (100, 100), (99, 100)),
        # Ichimoku: close > conversion > base > a > b buys; reversed sells.
        (ichimoku, (5, 4, 3, 2, 1), (5, 4, 3, 2, 2), (1, 2, 3, 4, 5)),
        # RSI: below 30 and rising buys; above 70 and falling sells.
        (reversal, (25, 24, 30, 70), (30, 28, 30, 70), (75, 76, 30, 70)),
        # Stoch: k, d < 20 and k crossing above d buys.
        (stochastic, (19, 18), (20, 18), (81, 82)),
        (
            reversal,
            (-110, -120, -100, 100),
            (-100, -110, -100, 100),
            (110, 120, -100, 100),
        ),
        # ADX: adx > 20 rising with +DI above -DI buys.
        (directional, (25, 24, 20, 10), (20, 19, 20, 10), (24, 25, 10, 20)),
        # AO: zero cross, or turn (value > previous < older).
        (awesome, (1, 0, -1), (1, 2, 3), (-1, 0, 1)),
        (awesome, (2, 1, 3), (3, 2, 1), (-2, -1, -3)),
        (compare, (2, 1), (0, 0), (-2, -1)),
        (compare, (0, -1), (1, 1), (-1, 0)),
        (reversal, (-85, -86, -80, -20), (-80, -81, -80, -20), (-15, -14, -80, -20)),
        (bull_bear, (1, 1, 2, -1, -2), (0, 1, 2, -1, -2), (-1, 1, 2, -1, -2)),
    ],
    ids=[
        "ma",
        "ichimoku",
        "rsi",
        "stoch",
        "cci",
        "adx",
        "ao-cross",
        "ao-turn",
        "momentum",
        "macd",
        "williams",
        "bull-bear",
    ],
)
def test_component_vote(rule, buy, neutral, sell):
    assert rule(*buy) == 1
    assert rule(*neutral) == 0
    assert rule(*sell) == -1


def test_stochastic_rsi_requires_trend():
    assert stochastic(19, 18, -1, rsi=True) == 1
    assert stochastic(19, 18, 1, rsi=True) == 0
    assert stochastic(81, 82, 1, rsi=True) == -1
    assert stochastic(81, 82, -1, rsi=True) == 0


def test_all_is_equal_weight_mean_of_group_means():
    votes = dict.fromkeys(MA_KEYS, 1) | dict.fromkeys(OSC_KEYS, -1)
    votes["RSI"] = 1
    rating = aggregate(votes, {})
    assert rating.ma == 1  # 15 MA votes of +1
    assert rating.other == pytest.approx(-9 / 11)  # one +1 and ten -1 over 11
    assert rating.overall == pytest.approx(1 / 11)  # (1 - 9/11) / 2
    del votes["RSI"]
    # a group with a missing vote has no score, so All is empty
    assert aggregate(votes, {"RSI": "insufficient_history"}).overall is None


@pytest.mark.parametrize(("trend", "expected"), [(1, 1), (-1, -1)])
def test_settled_bar_fixture(trend, expected):
    # 400 bars drifting by +-1 a day with a +-2.5 ripple: close is above (below) every
    # trailing average, so each SMA/EMA and VWMA20 votes the drift direction.
    bars = []
    for index in range(400):
        close = 500 + trend * index + sin(index / 2) * 2.5
        bars.append(Bar(close + 0.4, close - 0.4, close, 100))
    rating = calculate(bars)
    assert set(rating.votes) == set(MA_KEYS + OSC_KEYS)
    assert rating.missing_reasons == {}
    for period in (10, 20, 30, 50, 100, 200):
        assert rating.votes[f"SMA{period}"] == expected
        assert rating.votes[f"EMA{period}"] == expected
    assert rating.votes["VWMA20"] == expected


@pytest.mark.parametrize(("trend", "expected"), [(1, 1), (0, 0), (-1, -1)])
def test_ultimate_oscillator_distinguishes_thresholds(trend, expected):
    # 29 bars, +-0.25 range: UO is 100 on a steady rise (> 70: buy), 50 when flat
    # (neutral) and 0 on a steady fall (< 30: sell).
    closes = [100 + trend * index for index in range(29)]
    rating = calculate(
        [Bar(close + 0.25, close - 0.25, close, 100) for close in closes]
    )
    assert rating.votes["UO"] == expected


def test_missing_session_and_undefined_are_distinct_from_neutral():
    assert set(calculate([]).missing_reasons.values()) == {"missing_session_bar"}
    # 400 bars at 10 with no volume: price comparisons are ties (0), but the volume
    # weighted average and the ultimate oscillator are undefined.
    rating = calculate([Bar(10, 10, 10, 0)] * 400)
    assert rating.votes["SMA200"] == 0
    assert rating.votes["EMA200"] == 0
    assert rating.missing_reasons["VWMA20"] == "undefined_indicator"
    assert rating.missing_reasons["UO"] == "undefined_indicator"
    assert rating.overall is None


def test_invalid_bars_make_every_component_invalid():
    rating = calculate([Bar(10, 11, 10.5, 1)] * 399 + [Bar(10, 11, 12, 1)])
    # close above high on the last bar
    assert set(rating.missing_reasons.values()) == {"invalid_bar"}
    assert rating.votes == {} and rating.overall is None


def test_short_history_reports_insufficient_history_per_component():
    rating = calculate([Bar(11, 9, 10, 1)] * 15)
    # SMA10 needs 10 bars, SMA20 needs 20; Mom needs 12, MACD 34.
    assert "SMA10" in rating.votes and "SMA20" not in rating.votes
    assert rating.missing_reasons["SMA20"] == "insufficient_history"
    assert rating.missing_reasons["MACD"] == "insufficient_history"


def test_only_the_last_400_bars_count():
    base = [Bar(11, 9, 10, 1)] * 400
    assert calculate([Bar(500, 1, 100, 1)] * 50 + base).votes == calculate(base).votes
