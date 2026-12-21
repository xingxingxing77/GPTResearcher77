"""计划 111：一次研究内同一链接只抓一次，所有要它的子查询共用结果。"""

from __future__ import annotations

import asyncio
import os
from typing import Any, Awaitable, Callable

from ..events import EventBus


def fetch_sharing_enabled(cfg: Any = None) -> bool:
    """抓取共用开关：默认开启；环境变量 FETCH_SHARING=off 回滚到“谁先搜到归谁”。"""
    env_value = os.getenv("FETCH_SHARING")
    if env_value is not None and env_value.strip():
        return env_value.strip().lower() not in ("off", "false", "0", "no")
    value = getattr(cfg, "fetch_sharing", "on") if cfg is not None else "on"
    return str(value or "on").strip().lower() not in ("off", "false", "0", "no")


class FetchCoordinator:
    """一次研究内：同一个链接只抓一次，所有要它的子查询共用结果。"""

    def __init__(
        self,
        browse: Callable[[list[str]], Awaitable[list[dict]]],
        *,
        events: EventBus,
        enabled: bool = True,
    ) -> None:
        self._browse = browse
        self.events = events
        self._enabled = bool(enabled)
        self._results: dict[str, dict | None] = {}
        self._pending: dict[str, asyncio.Future] = {}
        self._lock = asyncio.Lock()
        self._fetched = 0
        self._shared = 0
        self._failed = 0

    async def fetch(self, url: str) -> dict | None:
        """取一个链接的抓取结果；首个调用者发起抓取，其余等同一次结果。"""
        if not self._enabled:
            self._fetched += 1
            item = await self._browse_one(url)
            if item is None:
                self._failed += 1
            return item

        waiter: asyncio.Future | None = None
        leader = False
        async with self._lock:
            if url in self._results:
                self._shared += 1
                return self._results[url]
            pending = self._pending.get(url)
            if pending is not None:
                self._shared += 1
                waiter = pending
            else:
                waiter = asyncio.get_running_loop().create_future()
                self._pending[url] = waiter
                leader = True
                self._fetched += 1

        if not leader:
            return await asyncio.shield(waiter)

        try:
            item = await self._browse_one(url)
        except BaseException:
            self._pending.pop(url, None)
            if waiter is not None and not waiter.done():
                waiter.cancel()
            raise
        self._results[url] = item
        if item is None:
            self._failed += 1
        self._pending.pop(url, None)
        if waiter is not None and not waiter.done():
            waiter.set_result(item)
        return item

    async def _browse_one(self, url: str) -> dict | None:
        try:
            items = await self._browse([url])
        except Exception:  # noqa: BLE001 —— 抓取失败记为没抓到，不传给等待者
            return None
        if not items:
            return None
        picked = None
        for item in items:
            if isinstance(item, dict) and str(item.get("url") or "") == url:
                picked = item
                break
        if picked is None:
            picked = items[0]
        if not isinstance(picked, dict):
            return None
        content = picked.get("raw_content")
        if content is None:
            content = picked.get("content")
        if not str(content or "").strip():
            return None
        return picked

    def stats(self) -> dict:
        return {
            "fetched": self._fetched,
            "shared": self._shared,
            "failed": self._failed,
        }
