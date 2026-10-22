"""
抓取请求的全局限流器。

确保 SCRAPER_RATE_LIMIT_DELAY 在所有 WorkerPool 之间全局生效，
而不仅是单个池内。这样多个并发研究者不会压垮 Firecrawl 等
有限流的 API。
"""
import asyncio
import time
from typing import ClassVar


class GlobalRateLimiter:
    """
    单例全局限流器。

    保证整个应用中任意两次抓取请求之间都有最小间隔，
    不论有多少 WorkerPool 或 GPTResearcher 实例在运行。
    """

    _instance: ClassVar['GlobalRateLimiter'] = None
    _lock: ClassVar[asyncio.Lock] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        """初始化全局限流器（仅执行一次）。"""
        if self._initialized:
            return

        self.last_request_time = 0.0
        self.rate_limit_delay = 0.0
        self._initialized = True

        # 在类级别创建锁，确保所有实例共享
        if GlobalRateLimiter._lock is None:
            # 注意：首次在异步上下文中访问时才会真正初始化
            GlobalRateLimiter._lock = None

    @classmethod
    def get_lock(cls):
        """获取或创建异步锁（必须在异步上下文中调用）。"""
        if cls._lock is None:
            cls._lock = asyncio.Lock()
        return cls._lock

    def configure(self, rate_limit_delay: float):
        """
        配置全局限流间隔。

        Args:
            rate_limit_delay: 请求之间的最小间隔秒数（0 = 不限流）
        """
        self.rate_limit_delay = rate_limit_delay

    async def wait_if_needed(self):
        """
        按需等待，以执行全局限流。

        该方法确保无论有多少 WorkerPool 在运行，
        SCRAPER_RATE_LIMIT_DELAY 都在全局范围内被遵守。
        """
        if self.rate_limit_delay <= 0:
            return  # 不限流

        lock = self.get_lock()
        async with lock:
            current_time = time.time()
            time_since_last = current_time - self.last_request_time

            if time_since_last < self.rate_limit_delay:
                sleep_time = self.rate_limit_delay - time_since_last
                await asyncio.sleep(sleep_time)

            self.last_request_time = time.time()

    def reset(self):
        """重置限流器状态（便于测试）。"""
        self.last_request_time = 0.0


# 单例实例
_global_rate_limiter = GlobalRateLimiter()


def get_global_rate_limiter() -> GlobalRateLimiter:
    """获取全局限流器单例实例。"""
    return _global_rate_limiter
