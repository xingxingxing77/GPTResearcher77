import os
import asyncio
import datetime
import json
import logging
import os
import traceback
from typing import Dict, List

from fastapi import WebSocket

from backend.report_type import BasicReport, DetailedReport

from gpt_researcher.utils.enum import ReportType, Tone
from gpt_researcher.utils.logging_config import reset_task_json_handler, set_task_json_handler
from gpt_researcher.events import (
    LoggingSink,
    TaskJsonLogSink,
    TimelineSink,
    WebSocketSink,
    bind_event_bus,
    new_event_bus,
    reset_event_bus,
)
from gpt_researcher.actions import stream_output  # Import stream_output
from .multi_agent_runner import run_multi_agent_task
from .server_utils import CustomLogsHandler

logger = logging.getLogger(__name__)

class WebSocketManager:
    """管理 websocket"""

    def __init__(self):
        """初始化 WebSocketManager 类。"""
        self.active_connections: List[WebSocket] = []
        self.sender_tasks: Dict[WebSocket, asyncio.Task] = {}
        self.message_queues: Dict[WebSocket, asyncio.Queue] = {}

    async def start_sender(self, websocket: WebSocket):
        """启动发送任务。"""
        queue = self.message_queues.get(websocket)
        if not queue:
            return

        while True:
            try:
                message = await queue.get()
                if message is None:  # Shutdown signal
                    break
                    
                if websocket in self.active_connections:
                    if message == "ping":
                        await websocket.send_text("pong")
                    else:
                        await websocket.send_text(message)
                else:
                    break
            except Exception as e:
                print(f"发送任务出错：{e}")
                break

    async def connect(self, websocket: WebSocket):
        """连接一个 websocket。"""
        try:
            await websocket.accept()
            self.active_connections.append(websocket)
            self.message_queues[websocket] = asyncio.Queue()
            self.sender_tasks[websocket] = asyncio.create_task(
                self.start_sender(websocket))
        except Exception as e:
            print(f"连接 WebSocket 出错：{e}")
            if websocket in self.active_connections:
                await self.disconnect(websocket)

    async def disconnect(self, websocket: WebSocket):
        """断开一个 websocket。"""
        try:
            if websocket in self.active_connections:
                self.active_connections.remove(websocket)
                
                # 若存在发送任务则取消
                if websocket in self.sender_tasks:
                    try:
                        self.sender_tasks[websocket].cancel()
                        await self.message_queues[websocket].put(None)
                    except Exception as e:
                        logger.error(f"取消发送任务时出错：{e}")
                    finally:
                        # 无论是否有错误都尝试清理
                        if websocket in self.sender_tasks:
                            del self.sender_tasks[websocket]
                
                # 清理消息队列
                if websocket in self.message_queues:
                    del self.message_queues[websocket]
                
                # 最后关闭 WebSocket
                try:
                    await websocket.close()
                except Exception as e:
                    logger.info(f"WebSocket 已关闭：{e}")
        except Exception as e:
            logger.error(f"断开 WebSocket 时出错：{e}")
            # 仍尽量关闭连接
            try:
                await websocket.close()
            except Exception:
                pass  # 若这里也失败，则无计可施

    """
    WebSocket "start" 命令的入口：把前端传来的参数转成 Tone 枚举，读取 CONFIG_PATH，
    再交给 run_agent 跑完整研究；它本身不逐块推送，报告完成后整段返回。
    真正的前端流式输出由 CustomLogsHandler/stream_output 在 run_agent 内部完成。
    """
    async def start_streaming(self, task, report_type, report_source, source_urls, document_urls, tone, websocket, headers=None, query_domains=[], mcp_enabled=False, mcp_strategy="fast", mcp_configs=[], max_search_results=None, logs_handler=None, return_researcher=False, session_reuse=None, research_id=None, session_id=None, parent_research_id=None):
        """转发研究请求给 run_agent，返回完整报告（流式输出由日志处理器完成）。"""
        tone = Tone[tone]
        # 在此加入自定义 JSON 配置文件的路径
        config_path = os.environ.get("CONFIG_PATH", "default")

        # 将 MCP 参数传给 run_agent
        report = await run_agent(
            task,
            report_type,
            report_source,
            source_urls,
            document_urls,
            tone,
            websocket,
            headers=headers,
            query_domains=query_domains,
            config_path=config_path,
            return_researcher=return_researcher,
            mcp_enabled=mcp_enabled,
            mcp_strategy=mcp_strategy,
            mcp_configs=mcp_configs,
            max_search_results=max_search_results,
            logs_handler=logs_handler,
            session_reuse=session_reuse,
            research_id=research_id,
            session_id=session_id,
            parent_research_id=parent_research_id,
        )
        return report

"""
WebSocket 与 `/report/` 两条主入口的总调度器：根据 report_type 选择多智能体、
详细报告或基础报告三条链路，统一包一层 CustomLogsHandler 负责日志与前端流式输出，
最后返回报告文本；普通报告在 return_researcher=True 时还会附带底层 researcher 实例。
注意它不是只跑 GPTResearcher：multi_agents 分支取的是图执行结果里的 report 字符串。
"""
async def run_agent(task, report_type, report_source, source_urls, document_urls, tone: Tone, websocket, stream_output=stream_output, headers=None, query_domains=[], config_path="", return_researcher=False, mcp_enabled=False, mcp_strategy="fast", mcp_configs=[], max_search_results=None, logs_handler=None, session_reuse=None, research_id=None, session_id=None, parent_research_id=None, verbose=True):
    """按 report_type 调度三条报告链路，返回报告文本（普通报告可附带 researcher 实例）。"""
    # 每个任务绑定自己的 JSON 汇，并发时不写混；未传入时新建
    logs_handler = logs_handler or CustomLogsHandler(websocket, task)
    trace_token = set_task_json_handler(logs_handler)
    bus = new_event_bus(task_id=str(research_id or task or ""))
    timeline = TimelineSink(task_id=bus.task_id)
    ws_sink = None
    bus.attach(TaskJsonLogSink(logs_handler, progress_as_event=True, verbose=verbose))
    bus.attach(LoggingSink(logger, verbose=verbose))
    bus.attach(timeline)
    if websocket is not None:
        # 旧调用方可能把 CustomLogsHandler 当 websocket 传进来：它自己会转发和落盘，
        # 再挂 WebSocketSink 会重复发两遍、重复记两遍。
        if isinstance(websocket, CustomLogsHandler):
            raw = websocket.websocket
            if raw is not None:
                ws_sink = WebSocketSink(raw.send_json, verbose=verbose)
                bus.attach(ws_sink)
        else:
            ws_sink = WebSocketSink(websocket.send_json, verbose=verbose)
            bus.attach(ws_sink)
    bus_token = bind_event_bus(bus)
    if ws_sink is not None and hasattr(logs_handler, "_pending_drain"):
        logs_handler._pending_drain = ws_sink.drain
    try:
        return await _dispatch_agent(
            task=task,
            report_type=report_type,
            report_source=report_source,
            source_urls=source_urls,
            document_urls=document_urls,
            tone=tone,
            websocket=websocket,
            stream_output=stream_output,
            headers=headers,
            query_domains=query_domains,
            config_path=config_path,
            return_researcher=return_researcher,
            mcp_enabled=mcp_enabled,
            mcp_strategy=mcp_strategy,
            mcp_configs=mcp_configs,
            max_search_results=max_search_results,
            logs_handler=logs_handler,
            session_reuse=session_reuse,
            research_id=research_id,
            session_id=session_id,
            parent_research_id=parent_research_id,
        )
    finally:
        try:
            if ws_sink is not None:
                try:
                    await ws_sink.drain()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("等待前端消息发完失败（已忽略）：%s", exc)
            log_file = getattr(logs_handler, "log_file", None)
            try:
                timeline.write(timeline_path_for(log_file))
            except Exception as exc:  # noqa: BLE001 —— 写时间线失败不影响报告
                logger.warning("写时间线失败（已忽略）：%s", exc)
            bus.flush()
        finally:
            if hasattr(logs_handler, "_pending_drain"):
                logs_handler._pending_drain = None
            reset_event_bus(bus_token)
            reset_task_json_handler(trace_token)


def timeline_path_for(log_file: str | None) -> str:
    """时间线文件与任务日志文件同目录：<日志文件名去掉 .json>_timeline.json。"""
    if log_file:
        base = log_file[:-5] if log_file.endswith(".json") else log_file
        return f"{base}_timeline.json"
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return os.path.join("logs", f"research_{timestamp}_timeline.json")


async def _dispatch_agent(task, report_type, report_source, source_urls, document_urls, tone: Tone, websocket, logs_handler, stream_output=stream_output, headers=None, query_domains=[], config_path="", return_researcher=False, mcp_enabled=False, mcp_strategy="fast", mcp_configs=[], max_search_results=None, session_reuse=None, research_id=None, session_id=None, parent_research_id=None):
    """按 report_type 分发三条链路；由 run_agent 在任务级 JSON 汇绑定后调用。"""

    # 记录 MCP 初始化。检索器与策略是按请求在 GPTResearcher 内部
    # 通过 mcp_configs/mcp_strategy 参数配置的——这里无需修改 os.environ
    # （修改 os.environ 会跨请求残留并影响无关会话，见 issue #1676）。
    if mcp_enabled and mcp_configs:
        print(f"🔧 已启用 MCP，策略为“{mcp_strategy}”，共 {len(mcp_configs)} 个服务器")
        await logs_handler.send_json({
            "type": "logs",
            "content": "mcp_init",
            "output": f"🔧 已启用 MCP，策略为“{mcp_strategy}”，共 {len(mcp_configs)} 个服务器"
        })

    # 根据报告类型初始化研究者
    # report_type 全程只做字符串比较，未知值会静默落入摘要报告分支，这里留一行日志便于排查
    if report_type not in {t.value for t in ReportType}:
        logger.warning("未知的 report_type=%r，按摘要报告处理", report_type)

    task_memory = None
    if report_type == ReportType.MultiAgents.value:
        state = await run_multi_agent_task(
            query=task, 
            websocket=logs_handler,  # Use logs_handler instead of raw websocket
            stream_output=stream_output, 
            tone=tone, 
            headers=headers,
            session_reuse=session_reuse,
            research_id=research_id,
            session_id=session_id,
            parent_research_id=parent_research_id,
        )
        if isinstance(state, dict):
            report = state.get("report", "")
            task_memory = state.get("task_memory")
        else:
            report = str(state or "")

    elif report_type == ReportType.DetailedReport.value:
        researcher = DetailedReport(
            query=task,
            query_domains=query_domains,
            report_type=report_type,
            report_source=report_source,
            source_urls=source_urls,
            document_urls=document_urls,
            tone=tone,
            config_path=config_path,
            websocket=logs_handler,  # Use logs_handler instead of raw websocket
            headers=headers,
            mcp_configs=mcp_configs if mcp_enabled else None,
            mcp_strategy=mcp_strategy if mcp_enabled else None,
            max_search_results=max_search_results,
            session_reuse=session_reuse,
        )
        report = await researcher.run()
        
    else:
        researcher = BasicReport(
            query=task,
            query_domains=query_domains,
            report_type=report_type,
            report_source=report_source,
            source_urls=source_urls,
            document_urls=document_urls,
            tone=tone,
            config_path=config_path,
            websocket=logs_handler,  # Use logs_handler instead of raw websocket
            headers=headers,
            mcp_configs=mcp_configs if mcp_enabled else None,
            mcp_strategy=mcp_strategy if mcp_enabled else None,
            max_search_results=max_search_results,
            session_reuse=session_reuse,
        )
        report = await researcher.run()

    if report_type == ReportType.MultiAgents.value and return_researcher:
        return report, task_memory
    if report_type != ReportType.MultiAgents.value and return_researcher:
        return report, researcher.gpt_researcher
    else:
        return report
