"""计划 113 任务 1：带并发上限的通用函数。"""

from __future__ import annotations

import asyncio

import pytest

from gpt_researcher.utils.workers import gather_limited


@pytest.mark.asyncio
async def test_gather_limited_keeps_order_and_limit():
    running = {"now": 0, "max": 0}

    async def job(i):
        running["now"] += 1
        running["max"] = max(running["max"], running["now"])
        await asyncio.sleep(0.02 * ((i * 7) % 5 + 1))
        running["now"] -= 1
        return i

    out = await gather_limited([lambda i=i: job(i) for i in range(10)], limit=3)
    assert out == list(range(10))
    assert running["max"] == 3


@pytest.mark.asyncio
async def test_gather_limited_zero_means_unlimited():
    running = {"now": 0, "max": 0}

    async def job(i):
        running["now"] += 1
        running["max"] = max(running["max"], running["now"])
        await asyncio.sleep(0.03)
        running["now"] -= 1
        return i

    out = await gather_limited([lambda i=i: job(i) for i in range(10)], limit=0)
    assert out == list(range(10))
    assert running["max"] == 10


@pytest.mark.asyncio
async def test_gather_limited_propagates_exception():
    async def boom():
        raise ValueError("x")

    with pytest.raises(ValueError):
        await gather_limited([boom, boom], limit=2)
