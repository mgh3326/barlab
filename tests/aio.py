"""Run an ``async def`` test with ``asyncio.run`` (no pytest-asyncio here)."""

import asyncio
import functools


def aio(test):
    @functools.wraps(test)
    def wrapper(*args, **kwargs):
        return asyncio.run(test(*args, **kwargs))

    return wrapper
