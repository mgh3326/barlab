"""Causal evidence detectors with no outcome or forward-return logic.

The order-block, fair-value-gap and channel geometry is a detection-only port of
``auto_trader/research/order_block/detect.py`` and
``auto_trader/research/fvg/detect.py``. Missing-bar outcome lifecycles, fills,
exits and scoring are deliberately outside this port.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

import polars as pl

PIVOT_ORDER = 2
ATR_PERIOD = 14
LEVEL_TOLERANCE_ATR = 0.3
CHANNEL_WINDOW_BARS = 200
CHANNEL_TOLERANCE_ATR = 0.1
ORDER_BLOCK_MIN_RISK_ATR = 0.1
ORDER_BLOCK_TOLERANCE_PCT = 0.0005
ORDER_BLOCK_TOLERANCE_TICKS = 2
DEFAULT_TICK_SIZE = 0.01
FVG_ANCHOR_BARS = 48


@dataclass(frozen=True)
class Bar:
    time: datetime
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class Pivot:
    index: int
    confirmed_index: int
    price: float
    is_high: bool


@dataclass(frozen=True)
class Line:
    idx0: int
    p0: float
    slope: float

    def at(self, idx: int) -> float:
        return self.p0 + self.slope * (idx - self.idx0)


@dataclass(frozen=True)
class Channel:
    upper: Line
    lower: Line
    last: int


@dataclass(frozen=True)
class LevelZone:
    level_id: int
    side: str
    active_index: int
    center: float
    tolerance: float
    zone_lo: float
    zone_hi: float
    available_at: datetime


@dataclass
class _Cluster:
    side: str
    prices: list[float]
    indices: list[int]
    tolerance: float

    @property
    def center(self) -> float:
        return sum(self.prices) / len(self.prices)


@dataclass(frozen=True)
class StructureDetection:
    events: list[dict[str, object]]
    zones: list[dict[str, object]]


def rows_by_symbol(bars: pl.DataFrame) -> Iterable[tuple[str, list[Bar]]]:
    ordered = bars.sort("symbol", "time", maintain_order=True)
    for key, group in ordered.group_by("symbol", maintain_order=True):
        symbol = key[0] if isinstance(key, tuple) else key
        rows = [
            Bar(
                time=row["time"],
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
            )
            for row in group.iter_rows(named=True)
        ]
        yield str(symbol), rows


def wilder_atr(rows: list[Bar], period: int = ATR_PERIOD) -> list[float]:
    """Wilder ATR; NaN until ``period`` true ranges exist."""
    n = len(rows)
    out = [math.nan] * n
    if n <= period:
        return out
    ranges = [rows[0].high - rows[0].low]
    for index in range(1, n):
        previous = rows[index - 1].close
        ranges.append(
            max(
                rows[index].high - rows[index].low,
                abs(rows[index].high - previous),
                abs(rows[index].low - previous),
            )
        )
    atr = sum(ranges[1 : period + 1]) / period
    out[period] = atr
    for index in range(period + 1, n):
        atr = (atr * (period - 1) + ranges[index]) / period
        out[index] = atr
    return out


def strict_pivots(rows: list[Bar], order: int = PIVOT_ORDER) -> list[Pivot]:
    """Strict pivots, each confirmed only when its right-side bars close."""
    pivots: list[Pivot] = []
    n = len(rows)
    for index in range(order, n - order):
        high = rows[index].high
        low = rows[index].low
        high_ok = low_ok = True
        for offset in range(1, order + 1):
            high_ok &= high > rows[index - offset].high
            high_ok &= high > rows[index + offset].high
            low_ok &= low < rows[index - offset].low
            low_ok &= low < rows[index + offset].low
        if high_ok and low_ok:
            continue
        if high_ok:
            pivots.append(Pivot(index, index + order, high, True))
        elif low_ok:
            pivots.append(Pivot(index, index + order, low, False))
    return pivots


def latest_pivot(
    pivots: list[Pivot],
    *,
    is_high: bool,
    max_index: int,
    confirmed_by: int,
) -> Pivot | None:
    for pivot in sorted(
        (p for p in pivots if p.is_high == is_high),
        key=lambda pivot: pivot.index,
        reverse=True,
    ):
        if pivot.index <= max_index and pivot.confirmed_index <= confirmed_by:
            return pivot
    return None


def _extreme(
    items: list[tuple[int, float]], after: int, before: int, highest: bool
) -> tuple[int, float] | None:
    best: tuple[int, float] | None = None
    for idx, price in items:
        if idx <= after or idx >= before:
            continue
        if (
            best is None
            or (highest and price >= best[1])
            or (not highest and price <= best[1])
        ):
            best = (idx, price)
    return best


def channel_v1(pivots: list[tuple[int, bool, float]]) -> Channel | None:
    """Parallel-line channel from the two latest same-side pivots.

    This is a detection-only port of ``channel_v1`` in
    ``auto_trader/research/order_block/detect.py``.
    """
    highs = sorted({(i, p) for i, high, p in pivots if high})
    lows = sorted({(i, p) for i, high, p in pivots if not high})
    candidates: list[Channel] = []
    if len(highs) >= 2:
        (i1, p1), (i2, p2) = highs[-2], highs[-1]
        if p1 != p2:
            low = _extreme(lows, i1, i2, False)
            if low is not None:
                slope = (p2 - p1) / (i2 - i1)
                candidates.append(
                    Channel(Line(i1, p1, slope), Line(low[0], low[1], slope), i2)
                )
    if len(lows) >= 2:
        (i1, p1), (i2, p2) = lows[-2], lows[-1]
        if p2 > p1:
            high = _extreme(highs, i1, i2, True)
            if high is not None:
                slope = (p2 - p1) / (i2 - i1)
                candidates.append(
                    Channel(Line(high[0], high[1], slope), Line(i1, p1, slope), i2)
                )
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    upper_candidate, lower_candidate = candidates
    return (
        lower_candidate
        if lower_candidate.last > upper_candidate.last
        else upper_candidate
    )


def _engulf_sign(
    open_a: float,
    close_a: float,
    open_b: float,
    close_b: float,
    *,
    tick_size: float,
) -> int:
    tolerance = max(
        ORDER_BLOCK_TOLERANCE_TICKS * tick_size,
        ORDER_BLOCK_TOLERANCE_PCT * abs(close_a),
    )
    if close_a < open_a and close_b > open_b and close_b > open_a:
        if open_b <= close_a + tolerance:
            return 1
    if close_a > open_a and close_b < open_b and close_b < open_a:
        if open_b >= close_a - tolerance:
            return -1
    return 0


def _long_zone_to_real(
    sign: int, top: float, bottom: float, stop: float
) -> tuple[float, float, float]:
    if sign > 0:
        return bottom, top, stop
    return -top, -bottom, -stop


def _base_event(
    *,
    symbol: str,
    market: str,
    tf: str,
    evidence_type: str,
    direction: str,
    decision_at: datetime,
    zone_lo: float,
    zone_hi: float,
    invalidation: float,
    detector: str,
) -> dict[str, object]:
    return {
        "symbol": symbol,
        "market": market,
        "tf": tf,
        "evidence_type": evidence_type,
        "direction": direction,
        "decision_at": decision_at,
        "available_at": decision_at,
        "zone_lo": float(zone_lo),
        "zone_hi": float(zone_hi),
        "invalidation": float(invalidation),
        "detector": detector,
    }


def _zone(event: dict[str, object], zone_kind: str) -> dict[str, object]:
    return {
        "symbol": event["symbol"],
        "tf": event["tf"],
        "zone_kind": zone_kind,
        "direction": event["direction"],
        "available_at": event["available_at"],
        "zone_lo": event["zone_lo"],
        "zone_hi": event["zone_hi"],
        "invalidation": event["invalidation"],
    }


def detect_order_blocks(
    symbol: str,
    rows: list[Bar],
    *,
    market: str,
    tf: str,
    bar_width: timedelta,
    tick_size: float = DEFAULT_TICK_SIZE,
) -> StructureDetection:
    """Detect order-block bodies and their control translations."""
    events: list[dict[str, object]] = []
    zones: list[dict[str, object]] = []
    atr = wilder_atr(rows)
    pivots = strict_pivots(rows)

    def swing_is_block(pivot: Pivot, sign: int) -> bool:
        index = pivot.index
        if index + 1 >= len(rows):
            return False
        return (
            _engulf_sign(
                rows[index].open,
                rows[index].close,
                rows[index + 1].open,
                rows[index + 1].close,
                tick_size=tick_size,
            )
            == sign
        )

    for engulfed in range(len(rows) - 1):
        formed = engulfed + 1
        first = rows[engulfed]
        second = rows[formed]
        sign = _engulf_sign(
            first.open,
            first.close,
            second.open,
            second.close,
            tick_size=tick_size,
        )
        if not sign:
            continue
        target = latest_pivot(
            pivots,
            is_high=sign > 0,
            max_index=engulfed,
            confirmed_by=formed,
        )
        sweep = latest_pivot(
            pivots,
            is_high=sign < 0,
            max_index=engulfed,
            confirmed_by=formed,
        )
        if target is None or not math.isfinite(atr[formed]) or atr[formed] <= 0:
            continue
        if sign > 0:
            top, bottom, stop = first.open, first.close, first.low
        else:
            top, bottom, stop = -first.open, -first.close, -first.high
        target_long = sign * target.price
        if target_long <= top:
            continue
        mid = (top + bottom) / 2
        planned_average = 0.25 * top + 0.25 * mid + 0.5 * bottom
        risk = planned_average - stop
        if risk < ORDER_BLOCK_MIN_RISK_ATR * atr[formed]:
            continue
        decision_at = rows[formed].time + bar_width
        direction = "bull" if sign > 0 else "bear"
        zone_lo, zone_hi, invalidation = _long_zone_to_real(sign, top, bottom, stop)
        event = _base_event(
            symbol=symbol,
            market=market,
            tf=tf,
            evidence_type="order_block",
            direction=direction,
            decision_at=decision_at,
            zone_lo=zone_lo,
            zone_hi=zone_hi,
            invalidation=invalidation,
            detector="order_block",
        )
        events.append(event)
        zones.append(_zone(event, "order_block"))

        if sweep is None or swing_is_block(sweep, sign):
            continue
        sweep_long = sign * sweep.price
        delta = sweep_long - stop
        control_top = top + delta
        control_bottom = bottom + delta
        close_long = sign * second.close
        if control_top >= close_long:
            continue
        control_risk = planned_average + delta - sweep_long
        if control_risk < ORDER_BLOCK_MIN_RISK_ATR * atr[formed]:
            continue
        control_lo, control_hi, control_stop = _long_zone_to_real(
            sign, control_top, control_bottom, sweep_long
        )
        control = _base_event(
            symbol=symbol,
            market=market,
            tf=tf,
            evidence_type="order_block",
            direction=direction,
            decision_at=decision_at,
            zone_lo=control_lo,
            zone_hi=control_hi,
            invalidation=control_stop,
            detector="order_block_control",
        )
        events.append(control)
        zones.append(_zone(control, "order_block"))
    return StructureDetection(events, zones)


def detect_fvgs(
    symbol: str,
    rows: list[Bar],
    *,
    market: str,
    tf: str,
    bar_width: timedelta,
) -> StructureDetection:
    """Detect three-bar fair-value gaps and swing-translated control zones."""
    events: list[dict[str, object]] = []
    zones: list[dict[str, object]] = []
    pivots = strict_pivots(rows)
    seen_spans: set[tuple[float, float]] = set()
    for first_index in range(len(rows) - 2):
        third_index = first_index + 2
        first = rows[first_index]
        third = rows[third_index]
        for sign in (1, -1):
            if sign > 0:
                if not first.high < third.low:
                    continue
                zone_lo, zone_hi = first.high, third.low
                swing = latest_pivot(
                    pivots,
                    is_high=False,
                    max_index=third_index - PIVOT_ORDER,
                    confirmed_by=third_index,
                )
                anchor = (
                    swing.index
                    if swing is not None
                    and first_index - swing.index <= FVG_ANCHOR_BARS
                    else first_index
                )
                stop = min(row.low for row in rows[anchor : third_index + 1])
            else:
                if not third.high < first.low:
                    continue
                zone_lo, zone_hi = third.high, first.low
                swing = latest_pivot(
                    pivots,
                    is_high=True,
                    max_index=third_index - PIVOT_ORDER,
                    confirmed_by=third_index,
                )
                anchor = (
                    swing.index
                    if swing is not None
                    and first_index - swing.index <= FVG_ANCHOR_BARS
                    else first_index
                )
                stop = max(row.high for row in rows[anchor : third_index + 1])
            if zone_hi <= zone_lo:
                continue
            decision_at = rows[third_index].time + bar_width
            direction = "bull" if sign > 0 else "bear"
            event = _base_event(
                symbol=symbol,
                market=market,
                tf=tf,
                evidence_type="fvg",
                direction=direction,
                decision_at=decision_at,
                zone_lo=zone_lo,
                zone_hi=zone_hi,
                invalidation=stop,
                detector="fvg",
            )
            events.append(event)
            zones.append(_zone(event, "fvg"))
            seen_spans.add((zone_lo, zone_hi))

            if swing is None:
                continue
            shift = swing.price - stop
            control_lo = zone_lo + shift
            control_hi = zone_hi + shift
            if (control_lo, control_hi) in seen_spans:
                continue
            control = _base_event(
                symbol=symbol,
                market=market,
                tf=tf,
                evidence_type="fvg",
                direction=direction,
                decision_at=decision_at,
                zone_lo=control_lo,
                zone_hi=control_hi,
                invalidation=swing.price,
                detector="fvg_control",
            )
            events.append(control)
            zones.append(_zone(control, "fvg"))
            seen_spans.add((control_lo, control_hi))
    return StructureDetection(events, zones)


def _cluster_levels(
    rows: list[Bar],
    pivots: list[Pivot],
    atr: list[float],
    *,
    tolerance_atr: float,
    bar_width: timedelta,
) -> tuple[list[LevelZone], dict[int, list[LevelZone]]]:
    """Build frozen level snapshots in pivot-confirmation order."""
    clusters: dict[bool, list[_Cluster]] = {True: [], False: []}
    active: list[LevelZone] = []
    by_confirmation: dict[int, list[Pivot]] = {}
    for pivot in pivots:
        by_confirmation.setdefault(pivot.confirmed_index, []).append(pivot)
    activated_at: dict[int, list[LevelZone]] = {}
    activated_clusters: set[int] = set()
    for confirmation in sorted(by_confirmation):
        for pivot in sorted(by_confirmation[confirmation], key=lambda item: item.index):
            side = pivot.is_high
            tolerance = tolerance_atr * atr[confirmation]
            if not math.isfinite(tolerance) or tolerance <= 0:
                continue
            candidates = clusters[side]
            best_index = None
            best_distance = math.inf
            for index, cluster in enumerate(candidates):
                if id(cluster) in activated_clusters:
                    continue
                distance = abs(pivot.price - cluster.center)
                if distance <= tolerance and distance < best_distance:
                    best_index = index
                    best_distance = distance
            if best_index is None:
                candidates.append(
                    _Cluster(
                        "resistance" if side else "support",
                        [pivot.price],
                        [pivot.index],
                        tolerance,
                    )
                )
                best_index = len(candidates) - 1
            cluster = candidates[best_index]
            if pivot.index not in cluster.indices:
                cluster.prices.append(pivot.price)
                cluster.indices.append(pivot.index)
                cluster.tolerance = max(cluster.tolerance, tolerance)
            if len(cluster.prices) >= 2 and id(cluster) not in activated_clusters:
                activated_clusters.add(id(cluster))
                center = cluster.center
                half = cluster.tolerance / 2
                level = LevelZone(
                    len(active),
                    cluster.side,
                    confirmation,
                    center,
                    cluster.tolerance,
                    center - half,
                    center + half,
                    rows[confirmation].time + bar_width,
                )
                active.append(level)
                activated_at.setdefault(confirmation, []).append(level)
    return active, activated_at


def detect_level_events(
    symbol: str,
    rows: list[Bar],
    *,
    market: str,
    tf: str,
    bar_width: timedelta,
    tolerance_atr: float = LEVEL_TOLERANCE_ATR,
) -> StructureDetection:
    """Detect level touches, sweeps and failed breaks from confirmed pivots."""
    events: list[dict[str, object]] = []
    zones: list[dict[str, object]] = []
    atr = wilder_atr(rows)
    pivots = strict_pivots(rows)
    levels, activated_at = _cluster_levels(
        rows, pivots, atr, tolerance_atr=tolerance_atr, bar_width=bar_width
    )
    for level in levels:
        zones.append(
            {
                "symbol": symbol,
                "tf": tf,
                "zone_kind": "level",
                "direction": "bull" if level.side == "support" else "bear",
                "available_at": level.available_at,
                "zone_lo": level.zone_lo,
                "zone_hi": level.zone_hi,
                "invalidation": level.zone_lo
                if level.side == "support"
                else level.zone_hi,
            }
        )

    breakout_state: dict[int, dict[str, object]] = {}
    active: list[LevelZone] = []
    pivots_by_confirmation = iter(pivots)
    next_pivot = next(pivots_by_confirmation, None)
    latest_pivots: dict[bool, Pivot] = {}
    for index, row in enumerate(rows):
        decision_at = row.time + bar_width
        active.extend(activated_at.get(index, []))
        while next_pivot is not None and next_pivot.confirmed_index <= index:
            latest_pivots[next_pivot.is_high] = next_pivot
            next_pivot = next(pivots_by_confirmation, None)

        for is_high, pivot in latest_pivots.items():
            extreme = row.high if is_high else row.low
            swept = (
                extreme > pivot.price > row.close
                if is_high
                else extreme < pivot.price < row.close
            )
            if not swept:
                continue
            side = "resistance" if is_high else "support"
            if any(
                level.side == side and level.zone_lo <= pivot.price <= level.zone_hi
                for level in active
            ):
                continue
            events.append(
                _base_event(
                    symbol=symbol,
                    market=market,
                    tf=tf,
                    evidence_type="sweep",
                    direction="bear" if is_high else "bull",
                    decision_at=decision_at,
                    zone_lo=pivot.price,
                    zone_hi=pivot.price,
                    invalidation=extreme,
                    detector="pivot_sweep",
                )
            )
        for level in active:
            support = level.side == "support"
            direction = "bull" if support else "bear"
            zone_invalidation = level.zone_lo if support else level.zone_hi

            swept = (
                support and row.low < level.zone_lo and row.close > level.zone_hi
            ) or (
                not support and row.high > level.zone_hi and row.close < level.zone_lo
            )
            if swept:
                invalidation = row.low if support else row.high
                events.append(
                    _base_event(
                        symbol=symbol,
                        market=market,
                        tf=tf,
                        evidence_type="sweep",
                        direction=direction,
                        decision_at=decision_at,
                        zone_lo=level.zone_lo,
                        zone_hi=level.zone_hi,
                        invalidation=invalidation,
                        detector="horizontal_level_sweep",
                    )
                )

            enters = row.low <= level.zone_hi and row.high >= level.zone_lo
            closes_original_side = (
                row.close > level.zone_hi if support else row.close < level.zone_lo
            )
            if not swept and enters and closes_original_side:
                events.append(
                    _base_event(
                        symbol=symbol,
                        market=market,
                        tf=tf,
                        evidence_type="level_touch",
                        direction=direction,
                        decision_at=decision_at,
                        zone_lo=level.zone_lo,
                        zone_hi=level.zone_hi,
                        invalidation=zone_invalidation,
                        detector="horizontal_level",
                    )
                )

            state = breakout_state.get(level.level_id)
            breakout_side = None
            if support and row.close < level.zone_lo:
                breakout_side = "support_break"
                inside = row.close >= level.zone_lo
                extreme = row.low
            elif not support and row.close > level.zone_hi:
                breakout_side = "resistance_break"
                inside = row.close <= level.zone_hi
                extreme = row.high
            else:
                inside = (
                    row.close >= level.zone_lo
                    if support
                    else row.close <= level.zone_hi
                )
                extreme = row.low if support else row.high

            expected = "support_break" if support else "resistance_break"
            if state is None:
                if breakout_side == expected:
                    breakout_state[level.level_id] = {
                        "start": index,
                        "extreme": extreme,
                    }
                continue

            if index - int(state["start"]) > 2:
                breakout_state.pop(level.level_id, None)
                if breakout_side == expected:
                    breakout_state[level.level_id] = {
                        "start": index,
                        "extreme": extreme,
                    }
                continue
            if support:
                state["extreme"] = min(float(state["extreme"]), row.low)
            else:
                state["extreme"] = max(float(state["extreme"]), row.high)
            if inside:
                events.append(
                    _base_event(
                        symbol=symbol,
                        market=market,
                        tf=tf,
                        evidence_type="fakeout",
                        direction="bull" if support else "bear",
                        decision_at=decision_at,
                        zone_lo=level.zone_lo,
                        zone_hi=level.zone_hi,
                        invalidation=float(state["extreme"]),
                        detector="horizontal_level_fakeout",
                    )
                )
                breakout_state.pop(level.level_id, None)
    return StructureDetection(events, zones)


def detect_channel_touches(
    symbol: str,
    rows: list[Bar],
    *,
    market: str,
    tf: str,
    bar_width: timedelta,
) -> StructureDetection:
    """Detect touches of the active causal channel-v1 boundary."""
    events: list[dict[str, object]] = []
    atr = wilder_atr(rows)
    pivots = strict_pivots(rows)
    by_confirmation: dict[int, list[Pivot]] = {}
    for pivot in pivots:
        by_confirmation.setdefault(pivot.confirmed_index, []).append(pivot)
    confirmed: list[Pivot] = []
    for index, row in enumerate(rows):
        confirmed.extend(by_confirmation.get(index, []))
        window = [
            (pivot.index, pivot.is_high, pivot.price)
            for pivot in confirmed
            if pivot.index >= index - CHANNEL_WINDOW_BARS
        ]
        channel = channel_v1(window)
        if channel is None or not math.isfinite(atr[index]) or atr[index] <= 0:
            continue
        tolerance = CHANNEL_TOLERANCE_ATR * atr[index]
        decision_at = row.time + bar_width
        lower = channel.lower.at(index)
        upper = channel.upper.at(index)
        if row.low <= lower + tolerance and row.close > lower + tolerance:
            events.append(
                _base_event(
                    symbol=symbol,
                    market=market,
                    tf=tf,
                    evidence_type="channel_touch",
                    direction="bull",
                    decision_at=decision_at,
                    zone_lo=lower - tolerance,
                    zone_hi=lower + tolerance,
                    invalidation=lower - tolerance,
                    detector="channel_v1",
                )
            )
        if row.high >= upper - tolerance and row.close < upper - tolerance:
            events.append(
                _base_event(
                    symbol=symbol,
                    market=market,
                    tf=tf,
                    evidence_type="channel_touch",
                    direction="bear",
                    decision_at=decision_at,
                    zone_lo=upper - tolerance,
                    zone_hi=upper + tolerance,
                    invalidation=upper + tolerance,
                    detector="channel_v1",
                )
            )
    return StructureDetection(events, [])


def detect_structure_events(
    bars: pl.DataFrame,
    *,
    market: str,
    tf: str,
    bar_width: timedelta,
) -> StructureDetection:
    """Run every non-pattern evidence detector on canonical bars."""
    all_events: list[dict[str, object]] = []
    all_zones: list[dict[str, object]] = []
    for symbol, rows in rows_by_symbol(bars):
        for result in (
            detect_order_blocks(
                symbol, rows, market=market, tf=tf, bar_width=bar_width
            ),
            detect_fvgs(symbol, rows, market=market, tf=tf, bar_width=bar_width),
            detect_level_events(
                symbol, rows, market=market, tf=tf, bar_width=bar_width
            ),
            detect_channel_touches(
                symbol, rows, market=market, tf=tf, bar_width=bar_width
            ),
        ):
            all_events.extend(result.events)
            all_zones.extend(result.zones)
    return StructureDetection(all_events, all_zones)
