"""计划 107：抓取工具适配器（包研究者的网页抓取管理器）。"""

from __future__ import annotations

from ..contract import Caps, ToolCall, ToolKind, ToolResult, ToolStatus


class FetchTool:
    name = "fetch.page"
    kind = ToolKind.FETCH
    caps = Caps(rate_class="fetch")

    async def run(self, call: ToolCall, ctx) -> ToolResult:
        args = call.args or {}
        urls = list(args.get("urls") or [])
        owner = ctx.owner
        manager = getattr(owner, "scraper_manager", None)
        if manager is None:
            return ToolResult(
                status=ToolStatus.FAILED,
                error="缺少抓取管理器",
                error_type="RuntimeError",
            )
        items = await manager.browse_urls(urls)
        return ToolResult(
            status=ToolStatus.OK if items else ToolStatus.EMPTY,
            raw=items,
        )
