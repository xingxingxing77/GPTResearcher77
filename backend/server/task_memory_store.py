"""plan/93：按研究编号保存任务记忆快照的 JSON 存储。

与 ReportStore 一样：异步锁 + 原子写；读写失败一律失败放行（读返回 None，
写记日志返回 False），不让快照故障影响报告生成或追问聊天。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

_FALSE_VALUES = {"0", "false", "no", "off", "disable", "disabled"}


def task_memory_enabled() -> bool:
    """回滚开关：WORKING_MEMORY_TASK_MEMORY 默认开启（true）。"""
    raw = os.getenv("WORKING_MEMORY_TASK_MEMORY")
    if raw is None:
        return True
    return raw.strip().lower() not in _FALSE_VALUES


def default_task_memory_store_path() -> Path:
    return Path(os.getenv("TASK_MEMORY_STORE_PATH", os.path.join("data", "task_memory.json")))


class TaskMemoryStore:
    def __init__(self, path: Path):
        self._path = Path(path)
        self._lock = asyncio.Lock()

    @property
    def path(self) -> Path:
        return self._path

    async def _ensure_parent_dir(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)

    async def _read_all_unlocked(self) -> Dict[str, Dict[str, Any]]:
        if not self._path.exists():
            return {}
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data  # type: ignore[return-value]
        except Exception as exc:
            logger.warning("任务记忆存储读取失败（按空处理）：%s", exc)
        return {}

    async def _write_all_unlocked(self, data: Dict[str, Dict[str, Any]]) -> None:
        await self._ensure_parent_dir()
        tmp_path = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp_path.replace(self._path)

    async def get(self, research_id: str) -> Dict[str, Any] | None:
        if not research_id:
            return None
        try:
            async with self._lock:
                data = await self._read_all_unlocked()
                snapshot = data.get(research_id)
                return snapshot if isinstance(snapshot, dict) else None
        except Exception as exc:
            logger.warning("任务记忆存储读取 %s 失败：%s", research_id, exc)
            return None

    async def put(self, research_id: str, snapshot: Dict[str, Any]) -> bool:
        if not research_id or not isinstance(snapshot, dict):
            return False
        try:
            async with self._lock:
                data = await self._read_all_unlocked()
                data[research_id] = snapshot
                await self._write_all_unlocked(data)
            return True
        except Exception as exc:
            logger.warning("任务记忆存储写入 %s 失败：%s", research_id, exc)
            return False

    async def delete(self, research_id: str) -> bool:
        if not research_id:
            return False
        try:
            async with self._lock:
                data = await self._read_all_unlocked()
                existed = research_id in data
                if existed:
                    del data[research_id]
                    await self._write_all_unlocked(data)
                return existed
        except Exception as exc:
            logger.warning("任务记忆存储删除 %s 失败：%s", research_id, exc)
            return False

    async def list_ids(self) -> List[str]:
        try:
            async with self._lock:
                data = await self._read_all_unlocked()
                return list(data.keys())
        except Exception as exc:
            logger.warning("任务记忆存储列出编号失败：%s", exc)
            return []


_default_store: TaskMemoryStore | None = None
_default_store_path: str | None = None


def get_task_memory_store() -> TaskMemoryStore:
    """进程内共享实例；按当前环境变量路径复用。"""
    global _default_store, _default_store_path
    path = str(default_task_memory_store_path())
    if _default_store is None or _default_store_path != path:
        _default_store = TaskMemoryStore(default_task_memory_store_path())
        _default_store_path = path
    return _default_store


async def save_task_memory_from_researcher(researcher: Any, research_id: str) -> bool:
    """plan/93：从 researcher 导出快照并保存；任何失败都不外抛。"""
    if not task_memory_enabled() or not research_id:
        return False
    try:
        exporter = getattr(researcher, "export_task_memory", None)
        if callable(exporter):
            snapshot = exporter(research_id=research_id)
        else:
            research_context = getattr(researcher, "research_context", None)
            if research_context is None:
                return False
            snapshot = research_context.export_task_memory(research_id=research_id)
    except Exception as exc:
        logger.warning("导出任务记忆快照 %s 失败：%s", research_id, exc)
        return False
    return await get_task_memory_store().put(research_id, snapshot)


async def load_task_memory(research_id: str | None) -> Dict[str, Any] | None:
    """plan/93：按研究编号读快照；开关关闭或读不到时返回 None。"""
    if not research_id or not task_memory_enabled():
        return None
    return await get_task_memory_store().get(research_id)
