import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import Awaitable, Callable, Sequence, TypeVar
from .rate_limiter import get_global_rate_limiter

T = TypeVar("T")


async def gather_limited(
    coro_factories: Sequence[Callable[[], Awaitable[T]]],
    limit: int,
) -> list[T]:
    if limit is None or int(limit) <= 0:
        return list(await asyncio.gather(*[factory() for factory in coro_factories]))
    semaphore = asyncio.Semaphore(int(limit))

    async def run_one(factory: Callable[[], Awaitable[T]]) -> T:
        async with semaphore:
            return await factory()

    return list(await asyncio.gather(*[run_one(factory) for factory in coro_factories]))


class WorkerPool:
    def __init__(self, max_workers: int, rate_limit_delay: float = 0.0):
        self.max_workers = max_workers
        self.rate_limit_delay = rate_limit_delay
        self.executor = ThreadPoolExecutor(max_workers=max_workers)
        self.semaphore = asyncio.Semaphore(max_workers)

        global_limiter = get_global_rate_limiter()
        global_limiter.configure(rate_limit_delay)

    @asynccontextmanager
    async def throttle(self):
        async with self.semaphore:
            global_limiter = get_global_rate_limiter()
            await global_limiter.wait_if_needed()
            yield
