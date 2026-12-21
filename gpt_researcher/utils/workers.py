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
    """带并发上限地同时执行任务，返回顺序与输入一致。

    limit <= 0 表示不限制并发；任一任务抛异常时原样抛出（与 asyncio.gather 默认行为一致）。
    """
    if limit is None or int(limit) <= 0:
        return list(await asyncio.gather(*[factory() for factory in coro_factories]))
    semaphore = asyncio.Semaphore(int(limit))

    async def run_one(factory: Callable[[], Awaitable[T]]) -> T:
        async with semaphore:
            return await factory()

    return list(await asyncio.gather(*[run_one(factory) for factory in coro_factories]))


class WorkerPool:
    def __init__(self, max_workers: int, rate_limit_delay: float = 0.0):
        """
        初始化 WorkerPool，并设置并发与限流。

        Args:
            max_workers: 最大并发 worker 数量
            rate_limit_delay: 全局请求之间的最小间隔秒数（0 = 不限流）
                             该间隔对所有 WorkerPool 生效，避免压垮有限流的 API。
                             例如：10 次/分钟（Firecrawl 免费额度）对应 6.0

        Note:
            rate_limit_delay 通过单例限流器全局生效。
            也就是说，即使存在多个 GPTResearcher 实例（例如深度研究中），
            它们也共享同一限流设置，从而避免 API 过载。
        """
        self.max_workers = max_workers
        self.rate_limit_delay = rate_limit_delay
        self.executor = ThreadPoolExecutor(max_workers=max_workers)
        self.semaphore = asyncio.Semaphore(max_workers)

        # 配置全局限流器
        # 所有 WorkerPool 共用同一个限流器实例
        global_limiter = get_global_rate_limiter()
        global_limiter.configure(rate_limit_delay)

    @asynccontextmanager
    async def throttle(self):
        """
        同时使用并发限制和全局限流来限制请求。

        - 信号量控制本池内的并发数（同时执行多少）
        - 全局限流器控制所有池的请求频率（全局节奏）

        这样即使有多个并发的 GPTResearcher 实例（例如深度研究中），
        整体请求速率也依然在限额之内。
        """
        async with self.semaphore:
            # 使用全局限流器（所有 WorkerPool 共享）
            global_limiter = get_global_rate_limiter()
            await global_limiter.wait_if_needed()
            yield
