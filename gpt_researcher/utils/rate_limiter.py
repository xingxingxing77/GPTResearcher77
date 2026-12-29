import asyncio
import time
from typing import ClassVar


class GlobalRateLimiter:

    _instance: ClassVar['GlobalRateLimiter'] = None
    _lock: ClassVar[asyncio.Lock] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return

        self.last_request_time = 0.0
        self.rate_limit_delay = 0.0
        self._initialized = True

        if GlobalRateLimiter._lock is None:
            GlobalRateLimiter._lock = None

    @classmethod
    def get_lock(cls):
        if cls._lock is None:
            cls._lock = asyncio.Lock()
        return cls._lock

    def configure(self, rate_limit_delay: float):
        self.rate_limit_delay = rate_limit_delay

    async def wait_if_needed(self):
        if self.rate_limit_delay <= 0:
            return

        lock = self.get_lock()
        async with lock:
            current_time = time.time()
            time_since_last = current_time - self.last_request_time

            if time_since_last < self.rate_limit_delay:
                sleep_time = self.rate_limit_delay - time_since_last
                await asyncio.sleep(sleep_time)

            self.last_request_time = time.time()

    def reset(self):
        self.last_request_time = 0.0


_global_rate_limiter = GlobalRateLimiter()


def get_global_rate_limiter() -> GlobalRateLimiter:
    return _global_rate_limiter
