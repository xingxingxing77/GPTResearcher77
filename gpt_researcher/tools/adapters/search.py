"""计划 107：搜索工具适配器（把旧检索器包成统一工具）。"""

from __future__ import annotations

import asyncio

from ..contract import Caps, ToolCall, ToolKind, ToolResult, ToolStatus, is_full_content_hit
from ..registry import RetrieverSpec, retriever_class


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

    async def run(self, call: ToolCall, ctx) -> ToolResult:
        args = call.args or {}
        query = str(args.get("query") or "")
        max_results = args.get("max_results", ctx.max_search_results_per_query)
        cls = retriever_class(self.spec)
        if cls is None:
            return ToolResult(
                status=ToolStatus.FAILED,
                error=f"检索器不可用：{self.spec.name}",
                error_type="ImportError",
            )

        def _search():
            retriever = self._make(cls, query, call, ctx)
            kwargs = {}
            if max_results is not None:
                kwargs["max_results"] = max_results
            return retriever.search(**kwargs), getattr(retriever, "last_error", None)

        try:
            hits, last_error = await asyncio.to_thread(_search)
        except Exception as exc:  # noqa: BLE001 —— 适配器自身把异常转成失败结果
            return ToolResult(
                status=ToolStatus.FAILED,
                error=str(exc),
                error_type=type(exc).__name__,
                http_status=getattr(getattr(exc, "response", None), "status_code", None),
            )

        urls: list[str] = []
        prefetched: list[dict] = []
        for hit in hits or []:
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
        status = ToolStatus.OK if (hits or []) else ToolStatus.EMPTY
        return ToolResult(status=status, raw=list(hits or []), meta=meta)
