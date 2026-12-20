"""计划 106：事件总线与任务级绑定。"""

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Any, AsyncIterator, Protocol

from .types import Event, EventKind

logger = logging.getLogger(__name__)


class EventSink(Protocol):
    name: str

    def emit(self, event: Event) -> None: ...

    def flush(self) -> None: ...


class EventBus:
    def __init__(self, *, task_id: str = "") -> None:
        self._task_id = str(task_id or "")
        self._sinks: list[EventSink] = []

    @property
    def task_id(self) -> str:
        return self._task_id

    def attach(self, sink: EventSink) -> None:
        if sink not in self._sinks:
            self._sinks.append(sink)

    def detach(self, sink: EventSink) -> None:
        if sink in self._sinks:
            self._sinks.remove(sink)

    def emit(
        self,
        kind: EventKind | str,
        step: str,
        message: str = "",
        *,
        data: Any = None,
        legacy_type: str = "",
        verbose_only: bool = True,
        to_frontend: bool = True,
        frontend_type: str = "",
    ) -> Event:
        if not isinstance(kind, EventKind):
            try:
                kind = EventKind(kind)
            except ValueError:
                pass
        if data is None:
            payload: Any = None
        elif isinstance(data, dict):
            payload = dict(data)
        else:
            # 旧 stream_output 的 metadata 可能是列表或字符串，前端原样收下。
            payload = data
        event = Event(
            kind=kind,
            step=str(step or ""),
            message=str(message or ""),
            data=payload,
            legacy_type=str(legacy_type or ""),
            frontend_type=str(frontend_type or ""),
            verbose_only=bool(verbose_only),
            to_frontend=bool(to_frontend),
        )
        for sink in list(self._sinks):
            try:
                sink.emit(event)
            except Exception as exc:  # noqa: BLE001 —— 订阅者失败不能打断研究
                logger.warning(
                    "事件订阅者 %s 出错（已忽略）：%s: %s",
                    getattr(sink, "name", type(sink).__name__),
                    type(exc).__name__,
                    exc,
                )
        return event

    @asynccontextmanager
    async def span(self, step: str, **data: Any) -> AsyncIterator[Event]:
        base = dict(data or {})
        started = time.monotonic()
        self.emit(EventKind.STEP_START, step, data=dict(base))
        try:
            yield Event(EventKind.STEP_START, step, data=dict(base))
        except BaseException as exc:
            self.emit(
                EventKind.STEP_END,
                step,
                data={**base, "seconds": round(time.monotonic() - started, 4), "ok": False, "error": type(exc).__name__},
            )
            raise
        else:
            self.emit(
                EventKind.STEP_END,
                step,
                data={**base, "seconds": round(time.monotonic() - started, 4), "ok": True},
            )

    def progress(self, step: str, message: str, data: Any = None) -> None:
        self.emit(EventKind.PROGRESS, step, message, data=data)

    def flush(self) -> None:
        for sink in list(self._sinks):
            try:
                sink.flush()
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "事件订阅者 %s 刷新失败（已忽略）：%s: %s",
                    getattr(sink, "name", type(sink).__name__),
                    type(exc).__name__,
                    exc,
                )


_PROCESS_BUS = EventBus(task_id="")
_CURRENT_BUS: ContextVar[EventBus | None] = ContextVar("gpt_researcher_event_bus", default=None)


def new_event_bus(*, task_id: str = "") -> EventBus:
    return EventBus(task_id=task_id)


def set_process_bus(bus: EventBus) -> EventBus:
    """替换进程级总线（setup_research_logging 用）；返回新的进程级总线。"""
    global _PROCESS_BUS
    _PROCESS_BUS = bus
    return _PROCESS_BUS


def bind_event_bus(bus: EventBus):
    return _CURRENT_BUS.set(bus)


def reset_event_bus(token) -> None:
    _CURRENT_BUS.reset(token)


def get_event_bus() -> EventBus:
    bus = _CURRENT_BUS.get()
    if bus is not None:
        return bus
    return _PROCESS_BUS


def get_event_bus_for(owner: Any = None) -> EventBus:
    """取 owner.events；没有就取当前任务总线（兼容测试里的轻量替身）。"""
    bus = getattr(owner, "events", None)
    return bus if isinstance(bus, EventBus) else get_event_bus()


def has_task_bus() -> bool:
    return _CURRENT_BUS.get() is not None
