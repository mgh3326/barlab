"""CLI surface for the KR signals runner (hk 8969). No database."""

from __future__ import annotations

import pytest

from barlab.signals import cli


def test_compare_and_commit_are_mutually_exclusive() -> None:
    with pytest.raises(SystemExit):
        cli._parse(["--compare", "--commit", "--date", "2026-12-07"])


def test_compare_defaults_to_dry_read() -> None:
    args = cli._parse(["--compare", "--date", "2026-12-07"])
    assert args.compare and not args.commit


def test_refusal_prints_the_closed_reason_and_exit_code(capsys) -> None:
    assert cli._refusal("not_a_session", None) == 2
    out = capsys.readouterr().out
    assert '"reason": "not_a_session"' in out
    assert '"status": "refused"' in out
