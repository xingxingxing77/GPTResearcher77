import logging
from typing import Any, Optional

from ..events import EventKind, get_event_bus

logger = logging.getLogger(__name__)


class MCPStreamer:

    def __init__(self, websocket=None, events=None):
        self.websocket = websocket
        self.events = events

    async def stream_log(self, message: str, data: Any = None):
        logger.info(message)
        (self.events or get_event_bus()).emit(
            EventKind.PROGRESS,
            "mcp_retriever",
            message,
            data=data,
            verbose_only=False,
        )

    def stream_log_sync(self, message: str, data: Any = None):
        logger.info(message)

    async def stream_stage_start(self, stage: str, description: str):
        await self.stream_log(f"🔧 {stage}：{description}")

    async def stream_stage_complete(self, stage: str, result_count: int = None):
        if result_count is not None:
            await self.stream_log(f"✅ {stage} 已完成：获得 {result_count} 条结果")
        else:
            await self.stream_log(f"✅ {stage} 已完成")

    async def stream_tool_selection(self, selected_count: int, total_count: int):
        await self.stream_log(f"🧠 正在使用大模型从 {total_count} 个可用工具中挑选 {selected_count} 个最相关的工具")

    async def stream_tool_execution(self, tool_name: str, step: int, total: int):
        await self.stream_log(f"🔍 正在执行工具 {step}/{total}：{tool_name}")

    async def stream_research_results(self, result_count: int, total_chars: int = None):
        if total_chars:
            await self.stream_log(f"✅ MCP 研究完成：获得 {result_count} 条结果（{total_chars:,} 字符）")
        else:
            await self.stream_log(f"✅ MCP 研究完成：获得 {result_count} 条结果")

    async def stream_error(self, error_msg: str):
        await self.stream_log(f"❌ {error_msg}")

    async def stream_warning(self, warning_msg: str):
        await self.stream_log(f"⚠️ {warning_msg}")

    async def stream_info(self, info_msg: str):
        await self.stream_log(f"ℹ️ {info_msg}") 