"""
MCP 流式输出工具模块

负责 MCP 操作的 websocket 流式输出与日志记录。
"""
import logging
from typing import Any, Optional

from ..events import EventKind, get_event_bus

logger = logging.getLogger(__name__)


class MCPStreamer:
    """
    处理 MCP 操作的流式输出。
    
    职责：
    - 将日志流式发送到 websocket
    - 同步/异步日志记录
    - 流式输出中的错误处理
    """

    def __init__(self, websocket=None, events=None):
        """
        初始化 MCP 流式输出器。
        
        Args:
            websocket: 用于流式输出的 WebSocket
            events: 所属研究者的事件总线（可选）
        """
        self.websocket = websocket
        self.events = events

    async def stream_log(self, message: str, data: Any = None):
        """把日志消息交给事件总线（没有任务总线时落到进程总线）。"""
        logger.info(message)
        (self.events or get_event_bus()).emit(
            EventKind.PROGRESS,
            "mcp_retriever",
            message,
            data=data,
            verbose_only=False,
        )

    def stream_log_sync(self, message: str, data: Any = None):
        """stream_log 的同步版本：只写日志对象，不再创建不等待的任务。"""
        logger.info(message)

    async def stream_stage_start(self, stage: str, description: str):
        """流式输出某个研究阶段的开始。"""
        await self.stream_log(f"🔧 {stage}：{description}")

    async def stream_stage_complete(self, stage: str, result_count: int = None):
        """流式输出某个研究阶段的完成。"""
        if result_count is not None:
            await self.stream_log(f"✅ {stage} 已完成：获得 {result_count} 条结果")
        else:
            await self.stream_log(f"✅ {stage} 已完成")

    async def stream_tool_selection(self, selected_count: int, total_count: int):
        """流式输出工具选择信息。"""
        await self.stream_log(f"🧠 正在使用大模型从 {total_count} 个可用工具中挑选 {selected_count} 个最相关的工具")

    async def stream_tool_execution(self, tool_name: str, step: int, total: int):
        """流式输出工具执行进度。"""
        await self.stream_log(f"🔍 正在执行工具 {step}/{total}：{tool_name}")

    async def stream_research_results(self, result_count: int, total_chars: int = None):
        """流式输出研究结果摘要。"""
        if total_chars:
            await self.stream_log(f"✅ MCP 研究完成：获得 {result_count} 条结果（{total_chars:,} 字符）")
        else:
            await self.stream_log(f"✅ MCP 研究完成：获得 {result_count} 条结果")

    async def stream_error(self, error_msg: str):
        """流式输出错误信息。"""
        await self.stream_log(f"❌ {error_msg}")

    async def stream_warning(self, warning_msg: str):
        """流式输出警告信息。"""
        await self.stream_log(f"⚠️ {warning_msg}")

    async def stream_info(self, info_msg: str):
        """流式输出提示信息。"""
        await self.stream_log(f"ℹ️ {info_msg}") 