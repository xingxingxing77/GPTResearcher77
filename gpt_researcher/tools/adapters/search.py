"""计划 107：搜索工具适配器（把旧检索器包成统一工具）。"""

from __future__ import annotations

import asyncio
import os
import socket

import requests

from ..contract import Caps, ToolCall, ToolKind, ToolResult, ToolStatus, is_full_content_hit
from ..registry import RetrieverSpec, retriever_class


class RetrieverNotConfigured(Exception):
    """检索器构造时缺少必填配置（API key、端点等）。"""

    def __init__(self, retriever: str, hint: str = "") -> None:
        self.retriever = retriever
        self.hint = hint
        message = f"检索器 {retriever} 未配置"
        if hint:
            message += f"（缺 {hint}）"
        super().__init__(message)


def _status_code(error: BaseException) -> int | None:
    """尽量从异常里取出 HTTP 状态码（requests/urllib/自定义异常都兼容）。"""
    for candidate in (
        getattr(getattr(error, "response", None), "status_code", None),
        getattr(error, "status_code", None),
        getattr(error, "code", None),
    ):
        if isinstance(candidate, int):
            return candidate
    return None


def classify(error: BaseException) -> tuple[ToolStatus, int | None]:
    """按 HTTP 状态与异常类型把错误归成结局状态。"""
    status = _status_code(error)
    if status == 429:
        return ToolStatus.RATE_LIMITED, status
    if status in (401, 403):
        return ToolStatus.NOT_CONFIGURED, status
    timeout_types: tuple[type[BaseException], ...] = (TimeoutError, socket.timeout)
    request_timeout = getattr(requests, "Timeout", None)
    if isinstance(request_timeout, type) and issubclass(request_timeout, BaseException):
        timeout_types = timeout_types + (request_timeout,)
    if isinstance(error, timeout_types):
        return ToolStatus.TIMEOUT, None
    return ToolStatus.FAILED, status


def outcome_signal_mode(cfg=None) -> str:
    """结局信号开关：默认 outcome；环境变量 SEARCH_OUTCOME_SIGNAL=legacy 回滚。"""
    env_value = os.getenv("SEARCH_OUTCOME_SIGNAL")
    if env_value:
        return env_value.strip().lower()
    value = getattr(cfg, "search_outcome_signal", "outcome") if cfg is not None else "outcome"
    return str(value or "outcome").strip().lower()


class ErrorSignalMixin:
    """检索器统一结局上报：ok / empty / failed / not_configured / rate_limited / timeout。"""

    error_signal = True
    legacy_error_signal = False
    last_error: dict | None = None
    last_outcome: ToolStatus = ToolStatus.OK

    def _reset_outcome(self) -> None:
        self.last_error = None
        self.last_outcome = ToolStatus.OK

    def _empty(self) -> list[dict]:
        """记“确实没有结果”，返回空列表。"""
        self.last_error = None
        self.last_outcome = ToolStatus.EMPTY
        return []

    def _fail(
        self, error: BaseException | str, *, outcome: ToolStatus | None = None
    ) -> list[dict]:
        """记录失败信号并返回空列表；outcome 不传时按 classify() 归类。"""
        if isinstance(error, BaseException):
            if outcome is None:
                outcome, _ = classify(error)
            error_type = type(error).__name__
            status = _status_code(error)
        else:
            if outcome is None:
                outcome = ToolStatus.FAILED
            error_type = "Error"
            status = None
        self.last_error = {
            "type": error_type,
            "message": str(error)[:200],
            "status": status,
        }
        self.last_outcome = outcome
        return []


class SearchTool:
    def __init__(self, spec: RetrieverSpec) -> None:
        self.spec = spec
        self.name = f"search.{spec.name}"
        self.kind = ToolKind.SEARCH
        self.caps: Caps = spec.caps

    def _make(self, cls, query: str, call: ToolCall, ctx):
        args = call.args or {}
        query_domains = args.get("query_domains")
        if query_domains is None:
            query_domains = list(ctx.query_domains or [])
        if self.caps.needs_run_context:
            return cls(
                query=query,
                headers=ctx.headers,
                query_domains=query_domains,
                websocket=ctx.websocket,
                researcher=ctx.owner,
            )
        return cls(query, query_domains=query_domains)

    async def run(self, call: ToolCall, ctx, *, store_in_cache: bool = False) -> ToolResult:
        args = call.args or {}
        query = str(args.get("query") or "")
        max_results = args.get("max_results", ctx.max_search_results_per_query)
        cache = getattr(ctx, "search_cache", None)
        cache_key = None
        if cache is not None and hasattr(cache, "key"):
            cache_key = cache.key(self.name, args)
            cached = cache.get(cache_key)
            if cached is not None:
                return cached

        def _finish(result: ToolResult) -> ToolResult:
            if store_in_cache and cache is not None and cache_key is not None:
                cache.put(cache_key, result)
            return result

        cls = retriever_class(self.spec)
        if cls is None:
            return _finish(
                ToolResult(
                    status=ToolStatus.FAILED,
                    error=f"检索器不可用：{self.spec.name}",
                    error_type="ImportError",
                )
            )

        def _search():
            retriever = self._make(cls, query, call, ctx)
            kwargs = {}
            if max_results is not None:
                kwargs["max_results"] = max_results
            hits = retriever.search(**kwargs)
            return (
                hits,
                getattr(retriever, "last_error", None),
                getattr(retriever, "last_outcome", None),
            )

        try:
            hits, last_error, last_outcome = await asyncio.to_thread(_search)
        except RetrieverNotConfigured as exc:
            return _finish(
                ToolResult(
                    status=ToolStatus.NOT_CONFIGURED,
                    error=str(exc),
                    error_type="RetrieverNotConfigured",
                    meta={
                        "urls": [],
                        "prefetched": [],
                        "last_error": None,
                        "config_hint": exc.hint,
                    },
                )
            )
        except Exception as exc:  # noqa: BLE001 —— 适配器自身把异常转成失败结果
            return _finish(
                ToolResult(
                    status=ToolStatus.FAILED,
                    error=str(exc),
                    error_type=type(exc).__name__,
                    http_status=getattr(getattr(exc, "response", None), "status_code", None),
                )
            )

        hits_list = list(hits or [])
        urls: list[str] = []
        prefetched: list[dict] = []
        for hit in hits_list:
            if not isinstance(hit, dict):
                continue
            url = hit.get("href") or hit.get("url")
            if is_full_content_hit(hit):
                prefetched.append({"url": url, "raw_content": hit.get("raw_content")})
                if ctx.owner is not None and hasattr(ctx.owner, "add_research_sources"):
                    ctx.owner.add_research_sources([{"url": url}])
            elif url:
                urls.append(url)
        meta = {"urls": urls, "prefetched": prefetched, "last_error": last_error}
        if outcome_signal_mode(ctx.cfg) == "legacy":
            status = ToolStatus.OK if hits_list else ToolStatus.EMPTY
        else:
            status = _resolve_status(last_outcome, hits_list)
        return _finish(ToolResult(status=status, raw=hits_list, meta=meta))


def _resolve_status(last_outcome, hits: list) -> ToolStatus:
    if isinstance(last_outcome, ToolStatus):
        return last_outcome
    if isinstance(last_outcome, str):
        try:
            return ToolStatus(last_outcome)
        except ValueError:
            pass
    return ToolStatus.OK if hits else ToolStatus.EMPTY
