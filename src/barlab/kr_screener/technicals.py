"""KR settled daily bars, with session gaps excluded from lookback windows."""

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from statistics import mean, stdev

import pandas as pd
import polars as pl

from barlab.signals.pipeline import KST_ZONE

from .catalog import Value
from .financials import ratio

BAR_METRICS = frozenset(
    {
        "price",
        "ret_1d",
        "ret_5d",
        "up_streak_days",
        "week_high_age",
        "turnover",
        "w52_pos",
        "rs_rank",
        "rsi",
        "disparity",
        "boll_pctb",
        "vol_ratio",
        "vol",
        "vol_60",
        "sig_ma_aligned",
        "sig_high52",
        "rs_5",
        "rs_20",
        "rs_50",
        "rs_100",
        "rs_200",
    }
)


type Bar = tuple[Decimal, Decimal | None, Decimal | None, Decimal | None]


def settled_trails(
    bars: pl.DataFrame,
    sessions: Sequence[date],
    cutoff: datetime,
) -> tuple[datetime | None, dict[str, list[Bar]]]:
    """Select strictly PIT, next-day-written bars and their contiguous suffixes."""
    known_at = pl.max_horizontal("first_received_at", "ingested_at")
    settled = bars.filter(
        known_at < cutoff,
        pl.col("ingested_at").dt.convert_time_zone(KST_ZONE).dt.date()
        > pl.col("session"),
    )
    latest = settled.select(known_at.max()).item()
    calendar = pl.DataFrame({"session": sessions}).with_row_index("session_index")
    trail = (
        settled.join(calendar, on="session")
        .sort("symbol", "session", "time")
        .unique(subset=["symbol", "session"], keep="last", maintain_order=True)
    )
    # Keep exact NUMERICs in the Object columns. The index arithmetic runs on
    # integer session keys, and a skipped session breaks the entire suffix.
    valid_close = pl.Series(
        "valid_close",
        [close is not None and close > 0 for close in trail["close"]],
        dtype=pl.Boolean,
    )
    trail = (
        trail.filter(valid_close)
        .sort("symbol", "session_index", descending=[False, True])
        .filter(
            pl.col("session_index") + pl.col("session_index").cum_count().over("symbol")
            == len(sessions)
        )
        .sort("symbol", "session_index")
        .select("symbol", "close", "high", "low", "volume")
    )
    return latest, {
        symbol: frame.drop("symbol").rows()
        for (symbol,), frame in trail.partition_by("symbol", as_dict=True).items()
    }


def technical_metrics(
    trail: Sequence[Bar],
    metrics: set[str],
    *,
    market_cap: Decimal | None = None,
) -> dict[str, Value]:
    if not trail:
        return {}
    closes = [row[0] for row in trail]
    price = closes[-1]
    out: dict[str, Value] = {"price": price}
    for periods in (1, 5, 20, 50, 100, 200):
        if len(closes) > periods:
            change = price / closes[-1 - periods] - Decimal("1.00000")
            out["ret_1d" if periods == 1 else f"rs_{periods}"] = (
                change * 100 if periods == 1 else change
            )

    for periods in (63, 126, 252):
        key = f"rs_{periods}"
        if key in metrics and len(closes) > periods:
            out[key] = price / closes[-1 - periods] - Decimal("1.00000")
    if len(closes) > 5:
        out["ret_5d"] = (price / closes[-6] - 1) * 100
        streak = 0
        for prior, current in zip(
            reversed(closes[:-1]), reversed(closes[1:]), strict=True
        ):
            if current <= prior:
                break
            streak += 1
        out["up_streak_days"] = Decimal(streak)
    if len(closes) >= 252:
        window = closes[-252:]
        low, high = min(window), max(window)
        if high > low:
            out["w52_pos"] = (price - low) / (high - low) * 100
        highs = [row[1] for row in reversed(trail[-252:])]
        if None not in highs:
            out["week_high_age"] = Decimal(highs.index(max(highs)))
    if len(closes) >= 253:
        highs = [row[1] for row in trail[-253:]]
        if None not in highs:
            out["sig_high52"] = highs[-1] > max(highs[:-1])
    if len(closes) >= 120:
        sma = [mean(closes[-window:]) for window in (5, 20, 60, 120)]
        out["sig_ma_aligned"] = price > sma[0] > sma[1] > sma[2] > sma[3]
    if len(closes) >= 20:
        out["disparity"] = price / mean(closes[-20:]) * 100
    if len(closes) >= 21:
        volumes = [row[3] for row in trail[-21:]]
        if None not in volumes:
            volume_ratio = ratio(Decimal(volumes[-1]), mean(map(Decimal, volumes[:-1])))
            if volume_ratio is not None:
                out["vol_ratio"] = volume_ratio

    if "turnover" in metrics and len(closes) >= 20:
        recent = trail[-20:]
        if all(row[3] is not None for row in recent):
            turnover = ratio(
                mean(close * volume for close, _, _, volume in recent), market_cap
            )
            if turnover is not None:
                out["turnover"] = turnover * 100

    for name, periods in (("vol", 252), ("vol_60", 60)):
        if (name in metrics or (periods == 252 and "sharpe_252" in metrics)) and len(
            closes
        ) > periods:
            recent = closes[-periods - 1 :]
            returns = [
                next_close / close - 1
                for close, next_close in zip(recent[:-1], recent[1:], strict=True)
            ]
            sigma = stdev(returns)
            if name in metrics:
                out[name] = sigma * 100
            if periods == 252 and "sharpe_252" in metrics and sigma > 0:
                out["sharpe_252"] = mean(returns) / sigma

    if metrics & {"rsi", "boll_pctb"}:
        close_series = pd.Series(closes, dtype=float)
        # AT serializes the float result to exact text. Preserve its pandas
        # kernels on each bounded suffix, including rolling std's operation order.
        if "rsi" in metrics and len(closes) >= 15:
            delta = close_series.diff()
            gain = delta.where(delta > 0, 0.0)
            loss = (-delta).where(delta < 0, 0.0)
            avg_gain = (
                gain.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean().iloc[-1]
            )
            avg_loss = (
                loss.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean().iloc[-1]
            )
            if avg_loss:
                rsi = 100 - (100 / (1 + avg_gain / avg_loss))
                if pd.notna(rsi):
                    out["rsi"] = Decimal(str(round(float(rsi), 2)))
        if "boll_pctb" in metrics and len(closes) >= 20:
            rolling = close_series.rolling(window=20)
            average, spread = rolling.mean().iloc[-1], rolling.std().iloc[-1] * 2.0
            upper, lower = float(average + spread), float(average - spread)
            if upper > lower:
                out["boll_pctb"] = Decimal(
                    str((float(price) - lower) / (upper - lower))
                )
    return out


def add_rs_rank(universe: dict[str, dict[str, Value]]) -> None:
    scores = sorted(
        values["rs_200"] for values in universe.values() if "rs_200" in values
    )
    if len(scores) < 2:
        return
    for values in universe.values():
        if "rs_200" in values:
            score = values["rs_200"]
            midpoint = (
                Decimal(bisect_left(scores, score) + bisect_right(scores, score) - 1)
                / 2
            )
            values["rs_rank"] = midpoint * 100 / (len(scores) - 1)
