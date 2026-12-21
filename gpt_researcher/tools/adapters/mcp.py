"""计划 112：把 MCP 服务器返回的工具包成循环工具。"""

from __future__ import annotations

import inspect
from typing import Any

from ..contract import Caps, ToolCall, ToolKind, ToolResult, ToolStatus


class McpLoopTool:
    def __init__(self, tool: Any) -> None:
        self.tool = tool
        self.name = str(getattr(tool, "name", "") or "")
        self.description = str(getattr(tool, "description", "") or "")
        self.args_schema = getattr(tool, "args_schema", None) or {
            "type": "object",
            "properties": {},
        }
        self.kind = ToolKind.MCP
        self.caps = Caps(returns_full_content=True, rate_class="mcp")

    async def run(self, call: ToolCall, ctx) -> ToolResult:
        args = dict(call.args or {})
        try:
            ainvoke = getattr(self.tool, "ainvoke", None)
            if callable(ainvoke):
                value = await ainvoke(args)
            else:
                invoke = getattr(self.tool, "invoke", None)
                if callable(invoke):
                    value = invoke(args)
                elif callable(self.tool):
                    value = self.tool(**args)
                else:
                    raise TypeError(f"MCP 工具 {self.name} 不可调用")
                if inspect.isawaitable(value):
                    value = await value
        except Exception as exc:  # noqa: BLE001
            return ToolResult(
                status=ToolStatus.FAILED,
                error=str(exc),
                error_type=type(exc).__name__,
            )
        return ToolResult(status=ToolStatus.OK, raw=value)
