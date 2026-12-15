"""Definition v2 projections with Decimal storage and AT's Wilder arithmetic."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from hashlib import sha256
from math import fma, isfinite
from statistics import median

import pandas as pd
import polars as pl

from barlab.signals import rules
from barlab.signals.definitions import DEFINITIONS_V1, HIGH52, VOL

from .sessions import LOOKBACK, Market

INDICATOR_BARS = 250
SMA_PERIODS = (20, 60, 120, 200)
RETURN_PERIODS = {"1w": 5, "1m": 21, "3m": 63, "6m": 126, "1y": 252}
EXTREMES = ("high52", "low52", "days_since_high52", "days_since_low52")
NUMERIC_FIELDS = (
    "close",
    "rsi14",
    *(f"sma{n}" for n in SMA_PERIODS),
    "high52",
    "low52",
    "atr14",
    *(f"return_{label}" for label in RETURN_PERIODS),
    "median_turnover20",
    "volume_ratio20",
)
WINDOWS = {
    "close": (1, 1),
    "rsi14": (INDICATOR_BARS, 15),
    "atr14": (INDICATOR_BARS, 15),
    "median_turnover20": (20, 20),
    "volume_ratio20": (21, 21),
    **{f"sma{n}": (n, n) for n in SMA_PERIODS},
    **{f"return_{label}": (n + 1, n + 1) for label, n in RETURN_PERIODS.items()},
}
PRICE_FIELDS = ("open", "high", "low", "close", "volume", "value")


def _wilder(seed: float, values: Sequence[float]) -> float | None:
    # Match the fused multiply-add used by AT's pandas EWM kernel on every host.
    alpha = 1 / 14
    decay = 1 - alpha
    weight = 1.0
    average = seed if isfinite(seed) else None
    count = int(average is not None)
    for value in values:
        valid = isfinite(value)
        count += valid
        if average is None:
            if valid:
                average = value
        else:
            weight *= decay
            if valid:
                if average != value:
                    average = fma(weight, average, alpha * value) / (weight + alpha)
                weight = 1.0
    return average if count >= 14 else None


@dataclass
class History:
    days: list[date]
    prices: dict[str, list[Decimal]]
    invalid: set[date]
    inputs: rules.SymbolInput

    def __post_init__(self) -> None:
        # Compute changes and true ranges once across the ordered safe rows.
        # Each window below supplies its own first-row seed.
        floats = pl.DataFrame(
            {
                name: [float(v) for v in self.prices[name]]
                for name in ("high", "low", "close")
            },
            schema={"high": pl.Float64, "low": pl.Float64, "close": pl.Float64},
        )
        self.close_bytes = floats.select("close").to_numpy().astype(">f8").tobytes()
        self.atr_bytes = floats.to_numpy().astype(">f8").tobytes()

    def _float_metrics(self, left: int, right: int) -> dict:
        start = max(left, right - INDICATOR_BARS)
        result = {
            "rsi_input_fingerprint": sha256(
                self.close_bytes[start * 8 : right * 8]
            ).hexdigest(),
            "atr_input_fingerprint": sha256(
                self.atr_bytes[start * 24 : right * 24]
            ).hexdigest(),
            "rsi14": None,
            "atr14": None,
        }
        if right - start >= 15:
            # Match AT's pandas EWM input operations, then use an explicit
            # fused Wilder recurrence so results do not depend on the pandas
            # wheel's compiler or host architecture.
            frame = pd.DataFrame(
                {
                    "close": [
                        float(value) for value in self.prices["close"][start:right]
                    ],
                    "high": [
                        float(value) for value in self.prices["high"][start:right]
                    ],
                    "low": [float(value) for value in self.prices["low"][start:right]],
                },
                dtype=float,
            )
            delta = frame["close"].diff()
            gain = delta.where(delta > 0, 0.0)
            loss = (-delta).where(delta < 0, 0.0)
            average_gain = _wilder(0.0, gain.to_list()[1:])
            average_loss = _wilder(0.0, loss.to_list()[1:])
            if average_gain is not None and average_loss:
                result["rsi14"] = 100 - (100 / (1 + average_gain / average_loss))

            previous_close = frame["close"].shift(1)
            true_range = pd.concat(
                [
                    frame["high"] - frame["low"],
                    (frame["high"] - previous_close).abs(),
                    (frame["low"] - previous_close).abs(),
                ],
                axis=1,
            ).max(axis=1)
            ranges = true_range.to_list()
            atr = _wilder(ranges[0], ranges[1:])
            if atr is not None:
                result["atr14"] = float(atr)
        return result

    def project(
        self, market: Market, sessions: tuple[date, ...], observed: list[date]
    ) -> dict:
        left = bisect_left(self.days, sessions[0])
        right = bisect_right(self.days, sessions[-1])
        count = right - left
        close = self.prices["close"]
        values = self._float_metrics(left, right)
        values["bars_used"] = len(observed)
        missing: dict[str, str] = {}
        values["missing_reasons"] = missing

        # Validate calendar spans before computing metrics; AT's reason
        # precedence is invalid input row, short history, then signal checks.
        first = observed[0]
        spans = {
            **WINDOWS,
            **dict.fromkeys(EXTREMES, (LOOKBACK if market == "kr" else 252, 200)),
        }
        issues = {}
        for span, minimum in dict.fromkeys(spans.values()):
            window = sessions[max(len(sessions) - span, bisect_left(sessions, first)) :]
            if self.invalid.intersection(window):
                issue = "invalid_bar"
            elif len(window) < minimum:
                issue = "insufficient_history"
            else:
                issue = rules.window_problem(self.inputs.bars, window, first)
            issues[span, minimum] = issue

        def store(field: str, value: Decimal | float | int | None, reason: str) -> None:
            issue = issues[spans[field]]
            if isinstance(value, float):
                value = Decimal(str(value))
            if (
                issue
                or value is None
                or (isinstance(value, Decimal) and not value.is_finite())
            ):
                missing[field] = issue or reason
                value = None
            values[field] = value

        current = close[right - 1] if count else None
        store("close", current, "invalid_input")
        store(
            "rsi14",
            values["rsi14"],
            "insufficient_history" if count < 15 else "undefined",
        )
        store(
            "atr14",
            values["atr14"],
            "insufficient_history" if count < 15 else "invalid_input",
        )
        for period in SMA_PERIODS:
            field = f"sma{period}"
            value = (
                sum(close[right - period : right]) / period
                if not issues[spans[field]]
                else None
            )
            store(field, value, "invalid_input")

        for label, period in RETURN_PERIODS.items():
            field = f"return_{label}"
            value = None
            if not issues[spans[field]]:
                base = close[right - period - 1]
                if base > 0:
                    value = current / base - 1
            store(field, value, "invalid_input")

        field = "median_turnover20"
        turnover = self.prices["value"][right - 20 : right]
        store(
            field,
            median(turnover) if not issues[spans[field]] else None,
            "invalid_input",
        )

        # Signal functions need the per-window first bar when reasoning about
        # history. The underlying OHLC and settlement rules are shared.
        if market == "kr":
            inp = rules.SymbolInput(
                self.inputs.symbol,
                {day: self.inputs.bars[day] for day in self.days[left:right]},
            )
            self._kr_extremes(inp, sessions, issues[spans["high52"]], values, missing)
        else:
            for label, extreme in (("high", max), ("low", min)):
                field = f"{label}52"
                window = self.prices[label][max(left, right - 252) : right]
                price = extreme(window) if not issues[spans[field]] else None
                store(field, price, "invalid_input")
                store(
                    f"days_since_{field}",
                    window[::-1].index(price) if price is not None else None,
                    "invalid_input",
                )

        field = "volume_ratio20"
        ratio = None
        reason = "no_volume"
        if not issues[spans[field]]:
            if market == "kr":
                reason = rules.evaluate_vol(inp, sessions, DEFINITIONS_V1[VOL]).reason
            volume = self.prices["volume"]
            baseline = sum(volume[right - 21 : right - 1]) / 20
            if not reason or (
                market == "us" and baseline > 0 and volume[right - 1] > 0
            ):
                ratio = volume[right - 1] / baseline
        store(field, ratio, reason)
        return values

    @staticmethod
    def _kr_extremes(
        inp: rules.SymbolInput,
        sessions: tuple[date, ...],
        issue: str | None,
        values: dict,
        missing: dict,
    ) -> None:
        if issue is None:
            high = rules.evaluate_high52(inp, sessions, DEFINITIONS_V1[HIGH52])
            if high.values is not None:
                lows = [
                    inp.bars[day].low
                    for day in sessions[-high.values["window_sessions"] :]
                ]
                low = min(lows)
                values.update(
                    high52=Decimal(high.values["high_window"]),
                    low52=low,
                    days_since_high52=high.values["days_since_high"],
                    days_since_low52=lows[::-1].index(low),
                )
                return
            issue = high.reason
        for field in EXTREMES:
            values[field] = None
            missing[field] = issue
