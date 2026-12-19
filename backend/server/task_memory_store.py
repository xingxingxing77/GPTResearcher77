"""plan/93：按研究编号保存任务记忆快照的 JSON 存储。

与 ReportStore 一样：异步锁 + 原子写；读写失败一律失败放行（读返回 None，
写记日志返回 False），不让快照故障影响报告生成或追问聊天。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

from gpt_researcher.context.research_context import TASK_MEMORY_VERSION
from gpt_researcher.context.session_reuse import (
    SESSION_REUSE_MAX_AGE_DAYS,
    is_session_reuse_expired,
)

logger = logging.getLogger(__name__)

_FALSE_VALUES = {"0", "false", "no", "off", "disable", "disabled"}


def task_memory_enabled() -> bool:
    """回滚开关：WORKING_MEMORY_TASK_MEMORY 默认开启（true）。"""
    raw = os.getenv("WORKING_MEMORY_TASK_MEMORY")
    if raw is None:
        return True
    return raw.strip().lower() not in _FALSE_VALUES


def session_reuse_enabled() -> bool:
    """plan/94 回滚开关：WORKING_MEMORY_SESSION_REUSE 默认开启（true）。"""
    raw = os.getenv("WORKING_MEMORY_SESSION_REUSE")
    if raw is None:
        return True
    return raw.strip().lower() not in _FALSE_VALUES


def default_task_memory_store_path() -> Path:
    return Path(os.getenv("TASK_MEMORY_STORE_PATH", os.path.join("data", "task_memory.json")))


class TaskMemoryStore:
    def __init__(self, path: Path):
        self._path = Path(path)
        self._lock = asyncio.Lock()
        self._corrupt = False

    @property
    def path(self) -> Path:
        return self._path

    async def _ensure_parent_dir(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)

    async def _backup_corrupt_unlocked(self) -> str:
        """plan/103：损坏的存储文件先改名备份，避免下一次保存覆盖其他研究的快照。"""
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        candidate = self._path.with_name(f"{self._path.stem}.corrupt-{stamp}{self._path.suffix}")
        index = 1
        while candidate.exists():
            candidate = self._path.with_name(
                f"{self._path.stem}.corrupt-{stamp}-{index}{self._path.suffix}"
            )
            index += 1
        try:
            self._path.rename(candidate)
            return candidate.name
        except Exception as exc:  # noqa: BLE001
            logger.warning("任务记忆存储损坏文件改名备份失败：%s", exc)
            return ""

    async def _read_all_unlocked(self) -> Dict[str, Dict[str, Any]]:
        if not self._path.exists():
            self._corrupt = False
            return {}
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._corrupt = False
                return data  # type: ignore[return-value]
            self._corrupt = True
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            logger.warning("任务记忆存储读取失败（按空处理）：%s", exc)
            self._corrupt = True
            return {}
        except Exception as exc:
            logger.warning("任务记忆存储读取失败（按空处理）：%s", exc)
            self._corrupt = False
            return {}
        return {}

    async def _write_all_unlocked(self, data: Dict[str, Dict[str, Any]]) -> None:
        await self._ensure_parent_dir()
        if self._corrupt:
            backup = await self._backup_corrupt_unlocked()
            if backup:
                logger.warning("任务记忆存储文件损坏，已改名备份为 %s 后重建", backup)
            self._corrupt = False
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

    async def get_with_status(self, research_id: str) -> Tuple[Dict[str, Any] | None, str]:
        """plan/103：返回 (快照, 状态)；状态为 used / not_found / store_corrupt。"""
        if not research_id:
            return None, "no_id"
        try:
            async with self._lock:
                data = await self._read_all_unlocked()
                if self._corrupt:
                    return None, "store_corrupt"
                snapshot = data.get(research_id)
                if isinstance(snapshot, dict):
                    return snapshot, "used"
                return None, "not_found"
        except Exception as exc:
            logger.warning("任务记忆存储读取 %s 失败：%s", research_id, exc)
            return None, "not_found"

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

    async def find_latest_by_session(
        self,
        session_id: str | None,
        exclude_research_id: str | None = None,
    ) -> Dict[str, Any] | None:
        """plan/94：同一会话里最近保存的上一轮快照（可按研究编号排除自己）。"""
        key = str(session_id or "").strip()
        if not key:
            return None
        try:
            async with self._lock:
                data = await self._read_all_unlocked()
            candidates = [
                snapshot
                for research_id, snapshot in data.items()
                if research_id != exclude_research_id
                and isinstance(snapshot, dict)
                and str(snapshot.get("session_id") or research_id) == key
            ]
            if not candidates:
                return None
            candidates.sort(key=lambda item: str(item.get("saved_at") or ""))
            return candidates[-1]
        except Exception as exc:
            logger.warning("按会话查找任务记忆失败：%s", exc)
            return None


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


async def save_task_memory_from_researcher(
    researcher: Any,
    research_id: str,
    session_id: str | None = None,
    parent_research_id: str | None = None,
) -> bool:
    """plan/93/94：从 researcher 导出快照并保存；任何失败都不外抛。"""
    if not task_memory_enabled() or not research_id:
        return False
    resolved_session = str(session_id or research_id)
    resolved_parent = str(parent_research_id or "")
    try:
        exporter = getattr(researcher, "export_task_memory", None)
        if callable(exporter):
            try:
                snapshot = exporter(
                    research_id=research_id,
                    session_id=resolved_session,
                    parent_research_id=resolved_parent,
                )
            except TypeError:
                snapshot = exporter(research_id=research_id)
        else:
            research_context = getattr(researcher, "research_context", None)
            if research_context is None:
                return False
            try:
                snapshot = research_context.export_task_memory(
                    research_id=research_id,
                    session_id=resolved_session,
                    parent_research_id=resolved_parent,
                )
            except TypeError:
                snapshot = research_context.export_task_memory(research_id=research_id)
        if isinstance(snapshot, dict):
            snapshot.setdefault("session_id", resolved_session)
            snapshot.setdefault("parent_research_id", resolved_parent)
            snapshot.setdefault("reuse", None)
            snapshot.setdefault("reuse_evidence", [])
    except Exception as exc:
        logger.warning("导出任务记忆快照 %s 失败：%s", research_id, exc)
        return False
    return await get_task_memory_store().put(research_id, snapshot)


async def save_task_memory_snapshot(
    snapshot: Dict[str, Any] | None,
    research_id: str,
    session_id: str | None = None,
    parent_research_id: str | None = None,
) -> bool:
    """plan/99：保存多智能体汇总快照（或前端提交的最终快照）；失败不外抛。"""
    if not task_memory_enabled() or not research_id or not isinstance(snapshot, dict):
        return False
    resolved_session = str(session_id or snapshot.get("session_id") or research_id)
    resolved_parent = str(parent_research_id or snapshot.get("parent_research_id") or "")
    try:
        stored = dict(snapshot)
        stored["research_id"] = str(research_id)
        stored["session_id"] = resolved_session
        stored["parent_research_id"] = resolved_parent
        stored.setdefault("version", TASK_MEMORY_VERSION)
        stored.setdefault("saved_at", datetime.now().isoformat(timespec="seconds"))
        stored.setdefault("query", "")
        stored.setdefault("role", "")
        stored.setdefault("facets", [])
        stored.setdefault("evidence", [])
        stored.setdefault("reuse_evidence", [])
        stored.setdefault("reuse", None)
        stored.setdefault("sub_queries", [])
        stored.setdefault("learnings", [])
        stored.setdefault("open_questions", [])
        stored.setdefault("truncated", False)
        json.dumps(stored, ensure_ascii=False)
    except Exception as exc:
        logger.warning("整理任务记忆快照 %s 失败：%s", research_id, exc)
        return False
    return await get_task_memory_store().put(research_id, stored)


async def load_task_memory(research_id: str | None) -> Dict[str, Any] | None:
    """plan/93：按研究编号读快照；开关关闭或读不到时返回 None。"""
    if not research_id or not task_memory_enabled():
        return None
    return await get_task_memory_store().get(research_id)


async def load_task_memory_for_session(session_id: str | None) -> Dict[str, Any] | None:
    """plan/94：聊天没有研究编号时，按会话读最近一份快照。"""
    if not session_id or not task_memory_enabled():
        return None
    return await get_task_memory_store().find_latest_by_session(session_id)


async def load_task_memory_status(
    research_id: str | None,
    session_id: str | None = None,
) -> str:
    """plan/103：返回任务记忆状态字符串。

    判定顺序：开关关闭 -> disabled；无研究编号也无会话编号 -> no_id；
    存储损坏 -> store_corrupt；找到快照 -> used；其余 -> not_found。
    """
    if not task_memory_enabled():
        return "disabled"
    if not research_id and not session_id:
        return "no_id"
    store = get_task_memory_store()
    if research_id:
        snapshot, status = await store.get_with_status(research_id)
        if status == "store_corrupt":
            return "store_corrupt"
        if snapshot is not None:
            return "used"
    if session_id:
        try:
            latest = await store.find_latest_by_session(session_id)
        except Exception:  # noqa: BLE001
            latest = None
        if latest is not None:
            return "used"
    _, probe_status = await store.get_with_status(research_id or session_id or "")
    if probe_status == "store_corrupt":
        return "store_corrupt"
    return "not_found"


def build_session_reuse_payload(
    parent_snapshot: Dict[str, Any] | None,
    *,
    max_age_days: int | None = None,
    now: datetime | None = None,
) -> Dict[str, Any] | None:
    """plan/94：把上一轮快照整理成传给新一轮研究的复用载荷。"""
    if not isinstance(parent_snapshot, dict):
        return None
    source_research_id = str(parent_snapshot.get("research_id") or "")
    payload: Dict[str, Any] = {
        "enabled": False,
        "source_research_id": source_research_id,
        "source_saved_at": str(parent_snapshot.get("saved_at") or ""),
        "previous_session_id": str(parent_snapshot.get("session_id") or ""),
        "skipped_reason": "",
        "evidence": [],
        "sub_queries": parent_snapshot.get("sub_queries") or [],
    }
    if not session_reuse_enabled():
        payload["skipped_reason"] = "disabled"
        return payload
    if max_age_days is None:
        raw_days = os.getenv("WORKING_MEMORY_REUSE_MAX_AGE_DAYS")
        try:
            max_age_days = int(raw_days) if raw_days else SESSION_REUSE_MAX_AGE_DAYS
        except ValueError:
            max_age_days = SESSION_REUSE_MAX_AGE_DAYS
    if is_session_reuse_expired(parent_snapshot.get("saved_at"), max_age_days, now=now):
        payload["skipped_reason"] = "expired"
        return payload
    raw_evidence = parent_snapshot.get("reuse_evidence") or []
    evidence = [
        dict(item)
        for item in raw_evidence
        if isinstance(item, dict) and str(item.get("text") or "").strip()
    ]
    if not evidence:
        evidence = [
            {
                "citation_id": item.get("citation_id"),
                "url": item.get("url") or "",
                "title": item.get("title") or "",
                "text": item.get("excerpt") or "",
                "fetched_at": item.get("fetched_at") or "",
                "source_research_id": source_research_id,
            }
            for item in (parent_snapshot.get("evidence") or [])
            if isinstance(item, dict) and str(item.get("excerpt") or "").strip()
        ]
    if not evidence:
        payload["skipped_reason"] = "no_evidence"
        return payload
    payload["enabled"] = True
    payload["evidence"] = evidence
    return payload


async def resolve_session_parent(
    session_id: str | None = None,
    parent_research_id: str | None = None,
    exclude_research_id: str | None = None,
) -> Dict[str, Any]:
    """plan/94：解析会话编号与上一轮快照（父编号优先，其次同会话最近一份）。"""
    resolved_session = str(session_id or "").strip() or None
    parent_id = str(parent_research_id or "").strip() or None
    parent_snapshot: Dict[str, Any] | None = None
    missing_parent = False
    if parent_id:
        parent_snapshot = await load_task_memory(parent_id)
        if parent_snapshot is not None:
            resolved_session = str(
                parent_snapshot.get("session_id") or resolved_session or parent_id
            )
        else:
            missing_parent = True
            if not resolved_session:
                resolved_session = parent_id
    elif resolved_session and task_memory_enabled():
        parent_snapshot = await get_task_memory_store().find_latest_by_session(
            resolved_session, exclude_research_id=exclude_research_id
        )
    if not resolved_session:
        resolved_session = str(exclude_research_id or "")
    parent_used = ""
    if isinstance(parent_snapshot, dict):
        parent_used = str(parent_snapshot.get("research_id") or parent_id or "")
    elif missing_parent:
        parent_used = parent_id or ""
    return {
        "session_id": resolved_session,
        "parent_research_id": parent_used,
        "parent_snapshot": parent_snapshot,
        "missing_parent": missing_parent,
    }


async def resolve_and_build_reuse(
    session_id: str | None = None,
    parent_research_id: str | None = None,
    exclude_research_id: str | None = None,
) -> Dict[str, Any]:
    """一次解析会话/父研究，并生成复用载荷；找不到父快照时记 skipped_reason。"""
    resolved = await resolve_session_parent(
        session_id=session_id,
        parent_research_id=parent_research_id,
        exclude_research_id=exclude_research_id,
    )
    parent_snapshot = resolved.get("parent_snapshot")
    if isinstance(parent_snapshot, dict):
        reuse_payload = build_session_reuse_payload(parent_snapshot)
    elif resolved.get("missing_parent"):
        reuse_payload = {
            "enabled": False,
            "source_research_id": resolved.get("parent_research_id") or "",
            "source_saved_at": "",
            "skipped_reason": "parent_not_found",
            "evidence": [],
            "sub_queries": [],
        }
    else:
        reuse_payload = None
    resolved["reuse_payload"] = reuse_payload
    return resolved
