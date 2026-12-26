"""A failed job must not exit like a compare mismatch."""

import pytest

from barlab.job import run_job
from barlab.kr_screener import cli as kr_screener
from barlab.kr_swing import cli as kr_swing
from barlab.screener_snapshots import cli as screener_snapshots
from barlab.signals import cli as signals
from barlab.technical_rating import cli as technical_rating
from barlab.temperature import cli as temperature


async def _done(code: int) -> int:
    return code


async def _fail(error: Exception) -> int:
    raise error


@pytest.mark.parametrize("code", [0, 1, 2])
def test_the_jobs_own_code_is_kept(code):
    assert run_job(_done(code)) == code


def test_an_unexpected_error_prints_its_traceback_and_exits_2(capsys):
    assert run_job(_fail(KeyError("missing"))) == 2
    assert "KeyError: 'missing'" in capsys.readouterr().err


def test_a_handled_error_reaches_the_caller():
    with pytest.raises(ValueError, match="bad date"):
        run_job(_fail(ValueError("bad date")), handled=(ValueError,))


@pytest.mark.parametrize(
    ("module", "argv"),
    [
        (signals, []),
        (temperature, []),
        (technical_rating, ["--market", "kr"]),
        (kr_swing, ["record"]),
        (kr_swing, ["label"]),
        (kr_screener, ["grades"]),
        (screener_snapshots, ["--market", "us"]),
    ],
    ids=lambda value: getattr(value, "__name__", None) or "-".join(value),
)
def test_compare_without_a_reachable_database_exits_2(
    module, argv, monkeypatch, capsys
):
    monkeypatch.delenv("AT_PI_READ_DSN", raising=False)
    day = [] if argv == ["label"] else ["--date", "2026-12-07"]
    assert module.main([*argv, *day, "--compare"]) == 2
    assert "AT_PI_READ_DSN is not set" in capsys.readouterr().err
