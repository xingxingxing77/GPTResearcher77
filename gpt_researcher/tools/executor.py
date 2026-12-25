"""计划 107：运行上下文、工具执行器与预算记录（只记录，不设上限）。"""

from __future__ import annotations

import asyncio
import dataclasses
import time
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Sequence

from ..events import EventBus, EventKind, get_event_bus
from ..utils.workers import gather_limited
from .contract import Tool, ToolCall, ToolResult, ToolStatus

if TYPE_CHECKING:
    from ..stages.recovery import WorkingMemorySettings


@dataclass
class SearchCache:
    """一次研究内的搜索缓存：只有预热搜索写入，后续同键查询直接复用结果。"""

    entries: dict[tuple, ToolResult] = field(default_factory=dict)

    def key(self, tool_name: str, args: dict) -> tuple:
        args = args or {}
        return (
            tool_name,
            args.get("query"),
            tuple(args.get("query_domains") or []),
            args.get("max_results"),
        )

    def get(self, key: tuple) -> ToolResult | None:
        result = self.entries.get(key)
        if result is None:
            return None
        raw = list(result.raw) if isinstance(result.raw, list) else result.raw
        items = list(result.items or [])
        meta = dict(result.meta or {})
        return replace(result, cached=True, raw=raw, items=items, meta=meta)

    def put(self, key: tuple, result: ToolResult) -> None:
        self.entries[key] = result


class BudgetRecorder:
    """按“种类 → 工具名”累计调用次数、耗时与成功次数；只记录，不限制。"""

    def __init__(self) -> None:
        self._data: dict[str, dict[str, dict[str, Any]]] = {}

    def record(self, kind: str, name: str, seconds: float, status: str) -> None:
        bucket = self._data.setdefault(str(kind), {}).setdefault(
            str(name), {"calls": 0, "seconds": 0.0, "ok": 0}
        )
        bucket["calls"] += 1
        bucket["seconds"] = round(bucket["seconds"] + float(seconds or 0.0), 4)
        if str(status) == ToolStatus.OK.value:
            bucket["ok"] += 1

    def snapshot(self) -> dict[str, dict[str, dict[str, Any]]]:
        return {
            kind: {name: dict(rec) for name, rec in tools.items()}
            for kind, tools in self._data.items()
        }


@dataclass
class RunContext:
    cfg: Any = None
    ledger: Any = None
    events: EventBus | None = None
    visited_urls: set[str] = field(default_factory=set)
    headers: dict[str, str] = field(default_factory=dict)
    query_domains: list[str] = field(default_factory=list)
    websocket: Any = None
    mcp_configs: list[dict] = field(default_factory=list)
    max_search_results_per_query: int = 5
    max_sub_query_concurrency: int = 8
    owner: Any = None          # 过渡字段：拥有它的研究者实例，仅 needs_run_context 的工具可用
    budget: BudgetRecorder = field(default_factory=BudgetRecorder)
    wm: "WorkingMemorySettings | None" = None
    fetch: Any = None  # 计划 111：抓取协调器（同一链接一次研究只抓一次）
    rendered_chunks: set[tuple[int | None, str]] = field(default_factory=set)
    search_cache: SearchCache = field(default_factory=SearchCache)

    @classmethod
    def from_researcher(cls, researcher) -> "RunContext":
        cfg = getattr(researcher, "cfg", None)
        run_ctx = getattr(researcher, "run_ctx", None)
        fetch = getattr(run_ctx, "fetch", None) or getattr(
            researcher, "fetch_coordinator", None
        )
        search_cache = getattr(run_ctx, "search_cache", None)
        if not isinstance(search_cache, SearchCache):
            search_cache = SearchCache()
        concurrency = getattr(cfg, "max_sub_query_concurrency", 8)
        if concurrency is None:
            concurrency = 8
        return cls(
            cfg=cfg,
            ledger=getattr(researcher, "research_context", None),
            events=getattr(researcher, "events", None),
            visited_urls=getattr(researcher, "visited_urls", set()),
            headers=dict(getattr(researcher, "headers", {}) or {}),
            query_domains=list(getattr(researcher, "query_domains", []) or []),
            websocket=getattr(researcher, "websocket", None),
            mcp_configs=list(getattr(researcher, "mcp_configs", []) or []),
            max_search_results_per_query=int(
                getattr(cfg, "max_search_results_per_query", 5) or 5
            ),
            max_sub_query_concurrency=int(concurrency),
            owner=researcher,
            fetch=fetch,
            search_cache=search_cache,
        )


def _json_safe(value: Any, *, max_str: int = 200, depth: int = 4) -> Any:
    """把工具调用参数转成可 JSON 序列化的小摘要，供事件与任务日志落盘。

    memory.write 等工具的参数是 RunSnapshot 等对象；直接放进事件会让日志
    json.dump 抛 TypeError，中断整次研究。只保留可读摘要，长文本截断。
    """
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        if len(value) <= max_str:
            return value
        return value[:max_str] + f"…(+{len(value) - max_str})"
    if depth <= 0:
        return f"<{type(value).__name__}>"
    if isinstance(value, dict):
        items = list(value.items())[:50]
        return {
            str(key): _json_safe(item, max_str=max_str, depth=depth - 1)
            for key, item in items
        }
    if isinstance(value, (list, tuple, set)):
        return [
            _json_safe(item, max_str=max_str, depth=depth - 1)
            for item in list(value)[:50]
        ]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        try:
            return _json_safe(
                dataclasses.asdict(value), max_str=max_str, depth=depth - 1
            )
        except Exception:  # noqa: BLE001
            return f"<{type(value).__name__}>"
    return f"<{type(value).__name__}>"


class ToolExecutor:
    """所有工具调用的统一出口：发 tool.call / tool.result 事件，永不抛出。"""

    def __init__(self, events: EventBus | None = None) -> None:
        self.events = events

    def _bus(self, ctx: RunContext) -> EventBus:
        return self.events or ctx.events or get_event_bus()

    async def run(self, tool: Tool, call: ToolCall, ctx: RunContext) -> ToolResult:
        bus = self._bus(ctx)
        name = call.tool or getattr(tool, "name", "")
        call.tool = name
        bus.emit(
            EventKind.TOOL_CALL,
            name,
            data={
                "tool": name,
                "kind": getattr(tool.kind, "value", str(tool.kind)),
                "args": _json_safe(dict(call.args or {})),
            },
        )
        started = time.monotonic()
        try:
            result = await tool.run(call, ctx)
            if not isinstance(result, ToolResult):
                result = ToolResult(status=ToolStatus.OK, raw=result)
        except Exception as exc:  # noqa: BLE001 —— 执行器永不抛出
            result = ToolResult(
                status=ToolStatus.FAILED,
                error=str(exc),
                error_type=type(exc).__name__,
                http_status=_http_status(exc),
            )
        result.seconds = round(time.monotonic() - started, 4)
        ctx.budget.record(
            getattr(tool.kind, "value", str(tool.kind)),
            name,
            result.seconds,
            result.status.value,
        )
        bus.emit(
            EventKind.TOOL_RESULT,
            name,
            data={
                "tool": name,
                "status": result.status.value,
                "seconds": result.seconds,
                "error_type": result.error_type,
                "cached": bool(result.cached),
            },
        )
        return result

    async def run_many(
        self,
        jobs: Sequence[tuple[Tool, ToolCall]],
        ctx: RunContext,
        *,
        concurrency: int | None = None,
    ) -> list[ToolResult]:
        """同时执行，返回顺序与输入一致；concurrency 给了就用信号量限制。"""
        if not jobs:
            return []

        async def _run_one(tool: Tool, call: ToolCall) -> ToolResult:
            return await self.run(tool, call, ctx)

        factories = [
            (lambda tool=tool, call=call: _run_one(tool, call))
            for tool, call in jobs
        ]
        if concurrency is not None:
            return list(await gather_limited(factories, int(concurrency)))
        return list(await asyncio.gather(*[factory() for factory in factories]))


def _http_status(exc: Exception) -> int | None:
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    return status if isinstance(status, int) else None
