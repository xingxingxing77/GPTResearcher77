"""计划 106：四种事件订阅者（日志对象、任务日志文件、网页套接字、耗时时间线）。"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from .types import Event, EventKind

logger = logging.getLogger(__name__)

_NEW_KINDS = (
    EventKind.STEP_START,
    EventKind.STEP_END,
    EventKind.TOOL_CALL,
    EventKind.TOOL_RESULT,
    EventKind.MODEL_CALL,
    EventKind.MODEL_RESULT,
    EventKind.GAP,
    EventKind.GAP_ACTION,
)


def frontend_payload(event: Event) -> dict[str, Any] | None:
    """把事件拼成前端认的消息；不是前端消息的事件返回 None。"""
    if event.kind == EventKind.PROGRESS:
        return {
            "type": "logs",
            "content": event.step,
            "output": event.message,
            "metadata": event.data,
        }
    if event.kind == EventKind.WARNING:
        return {
            "type": "logs",
            "content": event.step,
            "output": event.message,
            "metadata": event.data,
        }
    if event.kind == EventKind.ERROR:
        return {"type": "logs", "content": "error", "output": event.message}
    if event.kind == EventKind.IMAGES:
        return {
            "type": event.frontend_type or "images",
            "content": event.step,
            "output": event.message,
            "metadata": event.data,
        }
    return None


class LoggingSink:
    name = "logging"

    def __init__(self, logger: logging.Logger, *, verbose: bool = True) -> None:
        self.logger = logger
        self.verbose = bool(verbose)

    def emit(self, event: Event) -> None:
        if event.kind == EventKind.PROGRESS:
            if event.verbose_only and not self.verbose:
                return
            self.logger.info(event.message)
        elif event.kind == EventKind.WARNING:
            self.logger.warning(event.message)
        elif event.kind == EventKind.ERROR:
            self.logger.error(event.message)
        elif (
            event.kind == EventKind.STEP_END
            and isinstance(event.data, dict)
            and event.data.get("ok") is False
        ):
            self.logger.warning(
                "%s 失败：%s", event.step, event.data.get("error", "")
            )

    def flush(self) -> None:
        pass


class TaskJsonLogSink:
    """兼容现有任务日志文件：CustomLogsHandler / JSONResearchHandler。"""

    name = "task_json"

    def __init__(self, handler: Any, *, progress_as_event: bool, verbose: bool = True) -> None:
        self.handler = handler
        self.progress_as_event = bool(progress_as_event)
        self.verbose = bool(verbose)

    def emit(self, event: Event) -> None:
        if event.kind == EventKind.LEGACY:
            self.handler.log_event(event.legacy_type, event.data)
            return
        if event.kind == EventKind.ERROR:
            if not self.progress_as_event:
                return
            payload = frontend_payload(event)
            if payload is not None:
                self.handler.record(payload)
            return
        if event.kind in (EventKind.PROGRESS, EventKind.WARNING, EventKind.IMAGES):
            if not self.progress_as_event:
                return
            if event.verbose_only and not self.verbose:
                return
            payload = frontend_payload(event)
            if payload is not None:
                self.handler.record(payload)
            return
        if event.kind in _NEW_KINDS:
            extra = event.data if isinstance(event.data, dict) else {"value": event.data}
            self.handler.log_event(
                event.kind.value,
                {**extra, "step": event.step, "message": event.message},
            )

    def flush(self) -> None:
        flush = getattr(self.handler, "flush", None)
        if callable(flush):
            flush()


class WebSocketSink:
    """前端消息订阅者：emit 同步入队，发送协程按序发出。"""

    name = "websocket"

    def __init__(
        self,
        send_json: Callable[[dict], Awaitable[None]],
        *,
        verbose: bool,
    ) -> None:
        if callable(send_json):
            self.send_json = send_json
        else:
            self.send_json = send_json.send_json
        self.verbose = bool(verbose)
        self._queue: asyncio.Queue | None = None
        self._task: asyncio.Task | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def _ensure_sender(self) -> bool:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False
        if self._queue is None or self._loop is not loop:
            self._queue = asyncio.Queue()
            self._loop = loop
            self._task = None
        if self._task is None or self._task.done():
            self._task = loop.create_task(self._sender())
        return True

    async def _sender(self) -> None:
        assert self._queue is not None
        while True:
            payload = await self._queue.get()
            try:
                await self.send_json(payload)
            except Exception as exc:  # noqa: BLE001
                logger.warning("WebSocketSink 发送失败（已忽略）：%s: %s", type(exc).__name__, exc)
            finally:
                self._queue.task_done()

    def emit(self, event: Event) -> None:
        if not event.to_frontend:
            return
        if event.kind != EventKind.ERROR and event.verbose_only and not self.verbose:
            return
        payload = frontend_payload(event)
        if payload is None:
            return
        if not self._ensure_sender():
            logger.warning("WebSocketSink 没有运行中的事件循环，丢弃事件：%s", event.step)
            return
        assert self._queue is not None
        self._queue.put_nowait(payload)

    async def drain(self) -> None:
        if self._queue is not None:
            await self._queue.join()

    def flush(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
        if self._queue is not None and not self._queue.empty():
            logger.warning(
                "WebSocketSink 队列尚有 %d 条未发送，丢弃", self._queue.qsize()
            )
            while not self._queue.empty():
                try:
                    self._queue.get_nowait()
                    self._queue.task_done()
                except asyncio.QueueEmpty:
                    break


class TimelineSink:
    """耗时时间线：起止标记、模型调用与工具调用的聚合。"""

    name = "timeline"

    def __init__(self, task_id: str = "") -> None:
        self.task_id = str(task_id or "")
        self._started_at = datetime.now().isoformat()
        self._first_mono: float | None = None
        self._last_mono: float | None = None
        self._steps: dict[str, dict[str, Any]] = {}
        self._model: dict[str, dict[str, Any]] = {}
        self._tools: dict[str, dict[str, Any]] = {}

    def _touch(self, event: Event) -> None:
        if self._first_mono is None or event.mono < self._first_mono:
            self._first_mono = event.mono
        if self._last_mono is None or event.mono > self._last_mono:
            self._last_mono = event.mono

    def emit(self, event: Event) -> None:
        self._touch(event)
        if event.kind == EventKind.STEP_END:
            data = event.data if isinstance(event.data, dict) else {}
            seconds = float(data.get("seconds") or 0.0)
            rec = self._steps.setdefault(
                event.step,
                {"step": event.step, "calls": 0, "total_seconds": 0.0, "max_seconds": 0.0},
            )
            rec["calls"] += 1
            rec["total_seconds"] = round(rec["total_seconds"] + seconds, 4)
            rec["max_seconds"] = max(rec["max_seconds"], seconds)
        elif event.kind == EventKind.MODEL_RESULT:
            data = event.data if isinstance(event.data, dict) else {}
            seconds = float(data.get("seconds") or 0.0)
            key = str(data.get("purpose") or event.step)
            rec = self._model.setdefault(
                key,
                {
                    "step": key,
                    "calls": 0,
                    "total_seconds": 0.0,
                    "failures": 0,
                    "cost_usd": 0.0,
                },
            )
            rec["calls"] += 1
            rec["total_seconds"] = round(rec["total_seconds"] + seconds, 4)
            if data.get("ok") is False:
                rec["failures"] += 1
            rec["cost_usd"] = round(rec["cost_usd"] + float(data.get("cost_usd") or 0.0), 6)
        elif event.kind == EventKind.TOOL_RESULT:
            data = event.data if isinstance(event.data, dict) else {}
            name = str(data.get("tool") or event.step or "")
            seconds = float(data.get("seconds") or 0.0)
            rec = self._tools.setdefault(
                name,
                {"tool": name, "calls": 0, "total_seconds": 0.0, "failures": 0},
            )
            rec["calls"] += 1
            rec["total_seconds"] = round(rec["total_seconds"] + seconds, 4)
            if data.get("ok") is False:
                rec["failures"] += 1

    def snapshot(self) -> dict[str, Any]:
        total = 0.0
        if self._first_mono is not None and self._last_mono is not None:
            total = round(max(0.0, self._last_mono - self._first_mono), 4)
        return {
            "task_id": self.task_id,
            "started_at": self._started_at,
            "ended_at": datetime.now().isoformat(),
            "total_seconds": total,
            "steps": list(self._steps.values()),
            "model": list(self._model.values()),
            "tools": list(self._tools.values()),
        }

    def cost_summary(self) -> dict[str, Any]:
        by_step = {step: rec["cost_usd"] for step, rec in self._model.items()}
        return {"total_usd": round(sum(by_step.values()), 6), "by_step": by_step}

    def write(self, path: str) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(self.snapshot(), ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def flush(self) -> None:
        pass
