"""Trading-halt *suspicion* detector for daily OHLCV series.

Ported from auto_trader ``app.services.halt_detection`` (ROB-1236): the exact
frozen-bar rule the KR signal rules use. Only the ``classify_bars`` path the
signals pipeline needs is carried; the verdict is suspicion, never confirmation.

A daily bar is **frozen** when either:

* its volume is known and is exactly ``0``; or
* it has no intraday range at all (``high == low == close``, and ``open ==
  close`` when open is known) **and** its close equals the prior bar's close.

The second clause deliberately requires the unchanged-vs-prior-close check: a
limit-up / limit-down lock also prints ``open == high == low == close``, but at
a price that by construction differs from the prior close. Without that check
every 상한가 잠김 day would be misread as a halt.

A symbol is ``halted_suspect`` when the run of frozen bars ending at the most
recent bar reaches :data:`MIN_FROZEN_SESSIONS` (= 3: small enough to catch the
bulk of real KRX halts mid-run, large enough to ignore one- or two-session
ingestion gaps and ordinary zero-volume prints).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import NamedTuple

#: Number of consecutive frozen sessions (ending at the newest bar) required
#: before a symbol is flagged.
MIN_FROZEN_SESSIONS = 3

#: Reason codes attached to a suspicion. Both may be present in one run.
REASON_ZERO_VOLUME = "zero_volume"
REASON_ZERO_VARIATION = "zero_variation"


class HaltBar(NamedTuple):
    """One daily bar. ``open``/``volume`` are optional evidence."""

    close: Decimal
    high: Decimal | None = None
    low: Decimal | None = None
    volume: Decimal | None = None
    open: Decimal | None = None


@dataclass(frozen=True)
class HaltSuspicion:
    """Verdict for one symbol's daily series."""

    suspected: bool
    frozen_sessions: int
    reasons: tuple[str, ...]
    bars_examined: int
    min_sessions: int = MIN_FROZEN_SESSIONS


_NOT_SUSPECT_EMPTY = HaltSuspicion(
    suspected=False, frozen_sessions=0, reasons=(), bars_examined=0
)


def _bar_frozen_reason(bar: HaltBar, prev_close: Decimal | None) -> str | None:
    """Return why ``bar`` looks inert, or ``None`` if it looks alive."""
    if bar.volume is not None and bar.volume == 0:
        return REASON_ZERO_VOLUME

    if bar.high is None or bar.low is None:
        return None
    if not (bar.high == bar.low == bar.close):
        return None
    if bar.open is not None and bar.open != bar.close:
        return None
    # A limit-up/limit-down lock is also range-less, but never at the prior
    # close. Requiring the unchanged close is what separates the two.
    if prev_close is None or bar.close != prev_close:
        return None
    return REASON_ZERO_VARIATION


def classify_bars(bars: Sequence[HaltBar]) -> HaltSuspicion:
    """Classify an **ascending** (oldest → newest) sequence of daily bars."""
    if not bars:
        return _NOT_SUSPECT_EMPTY

    frozen_sessions = 0
    reasons: list[str] = []
    for index in range(len(bars) - 1, -1, -1):
        prev_close = bars[index - 1].close if index > 0 else None
        reason = _bar_frozen_reason(bars[index], prev_close)
        if reason is None:
            break
        frozen_sessions += 1
        if reason not in reasons:
            reasons.append(reason)

    return HaltSuspicion(
        suspected=frozen_sessions >= MIN_FROZEN_SESSIONS,
        frozen_sessions=frozen_sessions,
        reasons=tuple(sorted(reasons)),
        bars_examined=len(bars),
    )
