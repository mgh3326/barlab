"""Shared ``--source`` / ``--compare-source`` handling for reader CLIs."""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import sys
import tempfile
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

from .reader import resolve_source, source_context

VOLATILE_KEYS = frozenset({"computed_at", "input_basis_at", "peak_rss_mb"})


def add_source_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--source",
        choices=("mirror", "pi"),
        default=None,
        help="bar source (default: mirror once synced, else pi)",
    )
    parser.add_argument(
        "--compare-source",
        action="store_true",
        help="run both mirror and pi and report whether their output matches",
    )


def _normalize(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _normalize(item)
            for key, item in value.items()
            if key not in VOLATILE_KEYS
        }
    if isinstance(value, list):
        return [_normalize(item) for item in value]
    return value


def _canonical(text: str) -> Any:
    stripped = text.strip()
    try:
        parsed = json.loads(stripped)
    except (ValueError, TypeError):
        return stripped
    return _normalize(parsed)


def _differences(name: str, left: Any, right: Any) -> list[dict[str, Any]]:
    if left == right:
        return []
    if isinstance(left, dict) and isinstance(right, dict):
        keys = sorted(set(left) | set(right))
        changed = [key for key in keys if left.get(key) != right.get(key)]
        return [{"field": name, "keys": changed}]
    return [{"field": name}]


def run_comparing(
    factory: Callable[[], Any], args: argparse.Namespace | None = None
) -> int:
    """Run one CLI computation, or both sources when ``--compare-source`` is set."""
    compare = bool(getattr(args, "compare_source", False))
    if compare and getattr(args, "commit", False):
        print(
            "error: --compare-source is read-only and cannot be combined with --commit",
            file=sys.stderr,
        )
        return 2
    if not compare:
        chosen = resolve_source(getattr(args, "source", None))
        with source_context(chosen):
            return asyncio.run(factory())

    out_path = getattr(args, "out", None)
    runs: dict[str, dict[str, Any]] = {}
    for source in ("mirror", "pi"):
        temporary: str | None = None
        if out_path is not None and args is not None:
            handle = tempfile.NamedTemporaryFile(
                suffix=Path(out_path).suffix, delete=False
            )
            handle.close()
            temporary = handle.name
            args.out = Path(temporary)
        stdout = io.StringIO()
        stderr = io.StringIO()
        code = 0
        error = None
        with source_context(source):
            try:
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    code = asyncio.run(factory())
            except Exception as exc:  # report both sources instead of aborting
                code = 2
                error = f"{type(exc).__name__}: {exc}"
        payload = {
            "code": code,
            "stdout": stdout.getvalue(),
            "stderr": stderr.getvalue(),
            "error": error,
            "out": Path(temporary).read_text()
            if temporary and Path(temporary).exists()
            else None,
        }
        if temporary:
            Path(temporary).unlink(missing_ok=True)
        if out_path is not None and args is not None:
            args.out = out_path
        runs[source] = payload

    left, right = runs["mirror"], runs["pi"]
    diffs: list[dict[str, Any]] = []
    diffs.extend(_differences("exit_code", left["code"], right["code"]))
    diffs.extend(_differences("error", left["error"], right["error"]))
    diffs.extend(
        _differences("stdout", _canonical(left["stdout"]), _canonical(right["stdout"]))
    )
    diffs.extend(
        _differences("stderr", _canonical(left["stderr"]), _canonical(right["stderr"]))
    )
    if left["out"] is not None or right["out"] is not None:
        diffs.extend(
            _differences(
                "out", _canonical(left["out"] or ""), _canonical(right["out"] or "")
            )
        )
    match = not diffs
    print(
        json.dumps(
            {
                "match": match,
                "exit_codes": {"mirror": left["code"], "pi": right["code"]},
                "differences": diffs,
            },
            sort_keys=True,
            default=str,
        )
    )
    return 0 if match else 1
