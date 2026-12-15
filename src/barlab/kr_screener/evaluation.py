"""Pure preset decisions and stable ranking over a loaded KR session."""

from collections import Counter
from dataclasses import dataclass, field
from operator import eq, ge, gt, le, lt
from typing import Literal

from .catalog import METRICS, Filter, Preset, Value

_COMPARATORS = {">": gt, ">=": ge, "<": lt, "<=": le, "eq": eq}


@dataclass(frozen=True)
class FilterEvidence:
    metric: str
    op: str
    threshold: Value
    value: Value


@dataclass(frozen=True)
class Decision:
    symbol: str
    status: Literal["passed", "filtered_out", "not_computable"]
    values: dict[str, Value]
    failed: tuple[FilterEvidence, ...] = ()
    missing: tuple[str, ...] = ()
    rank: int | None = None


@dataclass(frozen=True)
class Evaluation:
    preset: Preset
    status: Literal["computed", "not_computable"]
    checked: int
    ranked: tuple[Decision, ...] = ()
    decisions: dict[str, Decision] = field(default_factory=dict)
    missing_metrics: tuple[str, ...] = ()
    undeterminable: dict[str, int] = field(default_factory=dict)
    unavailable_reason: str | None = None

    def summary(self) -> dict:
        return {
            "preset_id": self.preset.id,
            "version": self.preset.version,
            "family": self.preset.family,
            "status": self.status,
            "checked": self.checked,
            "passed": len(self.ranked),
            "missing_metrics": self.missing_metrics,
            **(
                {"unavailable_reason": self.unavailable_reason}
                if self.unavailable_reason
                else {}
            ),
            "undeterminable": self.undeterminable,
            "undeterminable_symbols": (
                self.checked
                if self.status == "not_computable"
                else sum(
                    row.status == "not_computable" for row in self.decisions.values()
                )
            ),
            "caveats": {
                key: METRICS[key].definition
                for key in self.preset.metrics
                if METRICS[key].status == "partial"
            },
        }


def _matches(rule: Filter, value: Value) -> bool:
    if isinstance(rule.value, bool):
        return value is rule.value
    return _COMPARATORS[rule.op](value, rule.value)


def evaluate(
    preset: Preset,
    universe: dict[str, dict[str, Value]],
    *,
    unavailable_reason: str | None = None,
) -> Evaluation:
    missing = tuple(
        key for key in preset.metrics if METRICS[key].status == "unavailable"
    )
    if missing or unavailable_reason:
        return Evaluation(
            preset,
            "not_computable",
            len(universe),
            missing_metrics=missing,
            undeterminable={unavailable_reason or "unavailable_metric": len(universe)},
            unavailable_reason=unavailable_reason,
        )

    decisions: dict[str, Decision] = {}
    passing: list[str] = []
    undeterminable: Counter[str] = Counter()
    for symbol, observed in sorted(universe.items()):
        values = {key: observed[key] for key in preset.metrics if key in observed}
        failed = tuple(
            FilterEvidence(rule.metric, rule.op, rule.value, values[rule.metric])
            for rule in preset.filters
            if rule.metric in values and not _matches(rule, values[rule.metric])
        )
        absent = tuple(key for key in preset.metrics if key not in values)
        if failed:
            decisions[symbol] = Decision(symbol, "filtered_out", values, failed=failed)
        elif absent:
            decisions[symbol] = Decision(
                symbol, "not_computable", values, missing=absent
            )
            undeterminable.update(f"missing:{key}" for key in absent)
        else:
            passing.append(symbol)

    # A stable sort preserves the initial symbol order at tied metric values,
    # including descending sorts.
    passing.sort(
        key=lambda symbol: universe[symbol][preset.sort_metric],
        reverse=preset.descending,
    )
    ranked = []
    for rank, symbol in enumerate(passing, start=1):
        row = Decision(
            symbol,
            "passed",
            {key: universe[symbol][key] for key in preset.metrics},
            rank=rank,
        )
        decisions[symbol] = row
        ranked.append(row)
    return Evaluation(
        preset,
        "computed",
        len(universe),
        tuple(ranked),
        decisions,
        undeterminable=dict(undeterminable),
    )
