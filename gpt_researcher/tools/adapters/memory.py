"""计划 107：记忆召回与写入工具适配器。"""

from __future__ import annotations

from ..contract import Caps, ToolCall, ToolKind, ToolResult, ToolStatus


class MemoryRecallTool:
    name = "memory.recall"
    kind = ToolKind.MEMORY
    caps = Caps(rate_class="memory")

    async def run(self, call: ToolCall, ctx) -> ToolResult:
        args = call.args or {}
        manager = getattr(ctx.owner, "episodic_memory", None)
        if manager is None:
            return ToolResult(
                status=ToolStatus.NOT_CONFIGURED,
                error="未启用情景记忆",
                error_type="NotConfigured",
            )
        result = await manager.recall(args.get("query", ""))
        documents = list(getattr(result, "documents", []) or [])
        return ToolResult(
            status=ToolStatus.OK if documents else ToolStatus.EMPTY,
            items=documents,
            raw=result,
        )


class MemoryWriteTool:
    name = "memory.write"
    kind = ToolKind.MEMORY
    caps = Caps(rate_class="memory")

    async def run(self, call: ToolCall, ctx) -> ToolResult:
        args = call.args or {}
        manager = getattr(ctx.owner, "episodic_memory", None)
        if manager is None:
            return ToolResult(
                status=ToolStatus.NOT_CONFIGURED,
                error="未启用情景记忆",
                error_type="NotConfigured",
            )
        written = await manager.write_run(args.get("snapshot"))
        return ToolResult(status=ToolStatus.OK, raw=written)
