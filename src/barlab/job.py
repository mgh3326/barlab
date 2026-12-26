"""Exit codes shared by the ported job CLIs."""

import asyncio
import traceback
from collections.abc import Coroutine
from typing import Any

#: 0 is done and 1 is a ``--compare`` mismatch, so a failure must be neither.
FAILED = 2


def run_job(
    job: Coroutine[Any, Any, int], *, handled: tuple[type[Exception], ...] = ()
) -> int:
    """Run a job; print the traceback of an unexpected error and return 2.

    Exceptions in ``handled`` are raised for the caller to report.
    """
    try:
        return asyncio.run(job)
    except handled:
        raise
    except Exception:  # noqa: BLE001 - any failure must not look like a mismatch
        traceback.print_exc()
        return FAILED
