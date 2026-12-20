import asyncio
import json
import os
import re
import time
import shutil
import traceback
from typing import Awaitable, Dict, List, Any
from fastapi.responses import JSONResponse, FileResponse
from gpt_researcher.document.document import DocumentLoader
from gpt_researcher import GPTResearcher
try:
    # 从仓库根目录导入时（如 pytest）走 backend 包路径
    from backend.utils import write_md_to_pdf, write_md_to_word, write_text_to_md
except ImportError:
    # 以 backend/ 为工作目录启动 uvicorn 时走顶层路径
    from utils import write_md_to_pdf, write_md_to_word, write_text_to_md
from pathlib import Path
from datetime import datetime
from fastapi import HTTPException
import logging
import hashlib

from .multi_agent_runner import run_multi_agent_task
from .error_messages import friendly_error
from .task_memory_store import (
    load_task_memory,
    load_task_memory_for_session,
    load_task_memory_status,
    resolve_and_build_reuse,
    save_task_memory_from_researcher,
    save_task_memory_snapshot,
)

# 导入聊天智能体
try:
    import sys
    backend_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if backend_path not in sys.path:
        sys.path.insert(0, backend_path)
    from chat.chat import ChatAgentWithMemory
except ImportError:
    ChatAgentWithMemory = None

logger = logging.getLogger(__name__)

_LOG_WRITE_INTERVAL_S = 0.5


class CustomLogsHandler:
    """自定义处理器，用于捕获研究过程中的流式日志。

    日志状态常驻内存，写盘按 0.5 秒节流；flush() 强制写出完整文件。
    """
    def __init__(self, websocket, task: str):
        self.logs = []
        self.websocket = websocket
        sanitized_filename = sanitize_filename(f"task_{int(time.time())}_{task}")
        self.log_file = os.path.join("outputs", f"{sanitized_filename}.json")
        self.timestamp = datetime.now().isoformat()
        self._data = {
            "timestamp": self.timestamp,
            "events": [],
            "content": {
                "query": "",
                "sources": [],
                "context": [],
                "report": "",
                "costs": 0.0
            }
        }
        self._dirty = False
        self._last_write = 0.0
        self._pending_drain = None
        os.makedirs("outputs", exist_ok=True)
        self._write()
        # 第一条事件立即落盘（兼容旧行为），之后在窗口内合并
        self._last_write = 0.0

    def _write(self) -> None:
        with open(self.log_file, 'w') as f:
            json.dump(self._data, f, indent=2)
        self._dirty = False
        self._last_write = time.monotonic()

    def _maybe_write(self) -> None:
        if not self._dirty:
            return
        if time.monotonic() - self._last_write >= _LOG_WRITE_INTERVAL_S:
            self._write()

    def flush(self) -> None:
        if self._dirty:
            self._write()

    """
    这是一个鸭子类型 WebSocket：下游代码只认 `.send_json()`，而它同时承担
    「把事件落盘到 outputs 下的 JSON 日志」和「转发给真实前端 WebSocket」两件事。
    type == "logs" 的事件追加到 events；其他类型（如 report/path/images）更新到 content。
    它不是普通连接对象，人类反馈等需要收消息的路径不能直接拿它当 socket 用。
    """
    async def send_json(self, data: Dict[str, Any]) -> None:
        """把流式事件写入 JSON 日志文件，并在有真实连接时转发给前端。"""
        # 报告正文分块直发时，先把事件总线队列里待发的进度发完，保证顺序与旧行为一致。
        pending = getattr(self, "_pending_drain", None)
        if pending is not None and data.get("type") == "report":
            try:
                await pending()
            except Exception:  # noqa: BLE001
                pass
        if self.websocket:
            await self.websocket.send_json(data)
        self.record(data)

    def record(self, data: Dict[str, Any]) -> None:
        """只落盘、不转发（供事件总线订阅者调用）。"""
        if data.get('type') == 'logs':
            self._data['events'].append({
                "timestamp": datetime.now().isoformat(),
                "type": "event",
                "data": data
            })
        else:
            self._data['content'].update(data)
        self._dirty = True
        self._maybe_write()

    def log_event(self, event_type: str, data: Dict[str, Any]) -> None:
        """把结构化 trace 事件写入本任务 JSON（同步，供任务级 ContextVar 使用）。"""
        self._data['events'].append({
            "timestamp": datetime.now().isoformat(),
            "type": event_type,
            "data": data
        })
        self._dirty = True
        self._maybe_write()

    def update_content(self, key: str, value: Any) -> None:
        """更新本任务 JSON 的 content 区（同步，立即写盘）。"""
        self._data['content'][key] = value
        self._dirty = True
        self._write()


class Researcher:
    def __init__(self, query: str, report_type: str = "research_report"):
        self.query = query
        self.report_type = report_type
        # 为本次研究任务生成唯一 ID
        self.research_id = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{hash(query)}"
        # 使用研究 ID 初始化日志处理器
        self.logs_handler = CustomLogsHandler(None, self.research_id)
        self.researcher = GPTResearcher(
            query=query,
            report_type=report_type,
            websocket=self.logs_handler
        )

    async def research(self) -> dict:
        """执行研究并返回生成文件的路径"""
        await self.researcher.conduct_research()
        report = await self.researcher.write_report()
        
        # 生成文件
        sanitized_filename = sanitize_filename(f"task_{int(time.time())}_{self.query}")
        file_paths = await generate_report_files(report, sanitized_filename)
        
        # 获取 CustomLogsHandler 创建的 JSON 日志路径
        json_relative_path = os.path.relpath(self.logs_handler.log_file)
        
        return {
            "output": {
                **file_paths,  # Include PDF, DOCX, and MD paths
                "json": json_relative_path
            }
        }

def sanitize_filename(filename: str) -> str:
    # 拆分为各部分
    prefix, timestamp, *task_parts = filename.split('_')
    task = '_'.join(task_parts)
    task_hash = hashlib.md5(task.encode('utf-8', errors='ignore')).hexdigest()[:10]
            
    # 重新拼接并清理文件名
    sanitized = f"{prefix}_{timestamp}_{task_hash}"
    return re.sub(r"[^\w\s-]", "", sanitized).strip()


async def handle_start_command(websocket, data: str, manager):
    json_data = json.loads(data[6:])
    (
        task,
        report_type,
        source_urls,
        document_urls,
        tone,
        headers,
        report_source,
        query_domains,
        mcp_enabled,
        mcp_strategy,
        mcp_configs,
        max_search_results,
    ) = extract_command_data(json_data)

    if not task or not report_type:
        print("错误：缺少 task 或 report_type")
        return

    # 创建带 websocket 与 task 的日志处理器
    logs_handler = CustomLogsHandler(websocket, task)
    try:
        # 用查询初始化日志内容
        await logs_handler.send_json({
            "query": task,
            "sources": [],
            "context": [],
            "report": ""
        })

        sanitized_filename = sanitize_filename(f"task_{int(time.time())}_{task}")
        memory_id = str(json_data.get("research_id") or sanitized_filename)
        session_ctx = await resolve_and_build_reuse(
            session_id=json_data.get("session_id"),
            parent_research_id=json_data.get("parent_research_id"),
            exclude_research_id=memory_id,
        )

        result = await manager.start_streaming(
            task,
            report_type,
            report_source,
            source_urls,
            document_urls,
            tone,
            websocket,
            headers,
            query_domains,
            mcp_enabled,
            mcp_strategy,
            mcp_configs,
            max_search_results,
            logs_handler=logs_handler,
            return_researcher=True,
            session_reuse=session_ctx.get("reuse_payload"),
            research_id=memory_id,
            session_id=session_ctx.get("session_id"),
            parent_research_id=session_ctx.get("parent_research_id"),
        )
        if isinstance(result, tuple):
            report, researcher = result
        else:
            report, researcher = result, None
        if isinstance(researcher, dict):
            try:
                await save_task_memory_snapshot(
                    researcher,
                    memory_id,
                    session_id=session_ctx.get("session_id"),
                    parent_research_id=session_ctx.get("parent_research_id"),
                )
            except Exception as exc:
                logger.warning("保存多智能体任务记忆快照 %s 失败（不影响报告）：%s", memory_id, exc)
        elif researcher is not None:
            try:
                await save_task_memory_from_researcher(
                    researcher,
                    memory_id,
                    session_id=session_ctx.get("session_id"),
                    parent_research_id=session_ctx.get("parent_research_id"),
                )
            except Exception as exc:
                logger.warning("保存任务记忆快照 %s 失败（不影响报告）：%s", memory_id, exc)
        report = str(report)
        file_paths = await generate_report_files(report, sanitized_filename)
        # 将 JSON 日志路径加入 file_paths
        file_paths["json"] = os.path.relpath(logs_handler.log_file)
        await send_file_paths(websocket, file_paths)
    finally:
        logs_handler.flush()


async def handle_human_feedback(data: str):
    feedback_data = json.loads(data[14:])  # Remove "human_feedback" prefix
    print(f"收到人工反馈：{feedback_data}")
    # TODO: 增加将反馈转发给相应智能体或更新研究状态的逻辑


async def handle_chat_command(websocket, data: str):
    """处理来自 WebSocket 的聊天指令。"""
    try:
        # 解析聊天数据——格式为 "chat {json_data}"
        json_str = data[5:].strip()  # Remove "chat " prefix
        chat_data = json.loads(json_str)
        
        message = chat_data.get("message", "")
        report = chat_data.get("report", "")
        messages = chat_data.get("messages", [])
        research_id = chat_data.get("research_id")
        session_id = chat_data.get("session_id")
        conversation_id = chat_data.get("conversation_id")
        
        # 若只提供了 message，则转换为 messages 格式
        if message and not messages:
            messages = [{"role": "user", "content": message}]
        
        if not messages:
            await websocket.send_json({
                "type": "chat",
                "content": "未提供消息内容。",
                "role": "assistant"
            })
            return
        
        # 检查 ChatAgentWithMemory 是否可用
        if ChatAgentWithMemory is None:
            await websocket.send_json({
                "type": "chat",
                "content": "聊天功能不可用，请检查服务器配置。",
                "role": "assistant"
            })
            return
        
        task_memory = await load_task_memory(research_id)
        if task_memory is None and session_id:
            task_memory = await load_task_memory_for_session(session_id)
        task_memory_used = task_memory is not None
        task_memory_status = "used" if task_memory_used else await load_task_memory_status(
            research_id, session_id
        )

        # 基于报告上下文（以及本次研究的任务记忆）创建聊天智能体
        chat_agent = ChatAgentWithMemory(
            report=report,
            config_path="default",
            headers=None,
            task_memory=task_memory,
        )
        chat_agent.conversation_id = conversation_id
        
        # 处理聊天
        response_content, tool_calls_metadata = await chat_agent.chat(messages, websocket)
        
        metadata = {}
        if tool_calls_metadata:
            metadata["tool_calls"] = tool_calls_metadata
        metadata["task_memory_used"] = task_memory_used
        metadata["task_memory_status"] = task_memory_status
        short_term_status = getattr(chat_agent, "short_term_memory_status", None)
        if short_term_status:
            metadata["short_term_memory_status"] = short_term_status

        # 通过 WebSocket 回传响应
        await websocket.send_json({
            "type": "chat",
            "content": response_content,
            "role": "assistant",
            "metadata": metadata if metadata else None
        })
        
        logger.info(f"聊天响应已发送")
        
    except json.JSONDecodeError as e:
        logger.error(f"解析聊天数据失败：{e}")
        await websocket.send_json({
            "type": "chat",
            "content": friendly_error(e),
            "role": "assistant"
        })
    except Exception as e:
        logger.error(f"处理聊天命令时出错：{e}\n{traceback.format_exc()}")
        await websocket.send_json({
            "type": "chat",
            "content": friendly_error(e),
            "role": "assistant"
        })

async def generate_report_files(report: str, filename: str) -> Dict[str, str]:
    pdf_path = await write_md_to_pdf(report, filename)
    docx_path = await write_md_to_word(report, filename)
    md_path = await write_text_to_md(report, filename)
    return {"pdf": pdf_path, "docx": docx_path, "md": md_path}


async def send_file_paths(websocket, file_paths: Dict[str, str]):
    await websocket.send_json({"type": "path", "output": file_paths})


def get_config_dict(
    langchain_api_key: str, openai_api_key: str, tavily_api_key: str,
    google_api_key: str, google_cx_key: str, bing_api_key: str,
    searchapi_api_key: str, serpapi_api_key: str, serper_api_key: str, searx_url: str
) -> Dict[str, str]:
    return {
        "LANGCHAIN_API_KEY": langchain_api_key or os.getenv("LANGCHAIN_API_KEY", ""),
        "OPENAI_API_KEY": openai_api_key or os.getenv("OPENAI_API_KEY", ""),
        "TAVILY_API_KEY": tavily_api_key or os.getenv("TAVILY_API_KEY", ""),
        "GOOGLE_API_KEY": google_api_key or os.getenv("GOOGLE_API_KEY", ""),
        "GOOGLE_CX_KEY": google_cx_key or os.getenv("GOOGLE_CX_KEY", ""),
        "BING_API_KEY": bing_api_key or os.getenv("BING_API_KEY", ""),
        "SEARCHAPI_API_KEY": searchapi_api_key or os.getenv("SEARCHAPI_API_KEY", ""),
        "SERPAPI_API_KEY": serpapi_api_key or os.getenv("SERPAPI_API_KEY", ""),
        "SERPER_API_KEY": serper_api_key or os.getenv("SERPER_API_KEY", ""),
        "SEARX_URL": searx_url or os.getenv("SEARX_URL", ""),
        "LANGCHAIN_TRACING_V2": os.getenv("LANGCHAIN_TRACING_V2", "true"),
        "DOC_PATH": os.getenv("DOC_PATH", "./my-docs"),
        "RETRIEVER": os.getenv("RETRIEVER", ""),
        "EMBEDDING_MODEL": os.getenv("OPENAI_EMBEDDING_MODEL", "")
    }


def update_environment_variables(config: Dict[str, str]):
    for key, value in config.items():
        os.environ[key] = value


def normalize_upload_filename(filename: str) -> str:
    """将 multipart 头里按 latin-1 解码的 UTF-8 文件名还原。"""
    try:
        return filename.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return filename


async def handle_file_upload(file, DOC_PATH: str) -> Dict[str, str]:
    filename = normalize_upload_filename(os.path.basename(file.filename))
    file_path = os.path.join(DOC_PATH, filename)
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    logger.info("文件已上传到 %s", file_path)

    document_loader = DocumentLoader(DOC_PATH)
    parsed = await document_loader.load_file(file_path)

    return {
        "filename": filename,
        "path": file_path,
        "parsed": bool(parsed),
        "message": "" if parsed else "文件已保存，但未能解析出文本",
    }


async def handle_file_deletion(filename: str, DOC_PATH: str) -> JSONResponse:
    file_path = os.path.join(DOC_PATH, os.path.basename(filename))
    if os.path.exists(file_path):
        os.remove(file_path)
        logger.info("文件已删除：%s", file_path)
        return JSONResponse(content={"message": "文件已删除"})
    else:
        logger.warning("文件不存在：%s", file_path)
        return JSONResponse(status_code=404, content={"message": "文件不存在"})


async def execute_multi_agents(manager) -> Any:
    websocket = manager.active_connections[0] if manager.active_connections else None
    if websocket:
        report = await run_multi_agent_task("Is AI in a hype cycle?", websocket, stream_output)
        return {"report": report}
    else:
        return JSONResponse(status_code=400, content={"message": "当前没有活动的 WebSocket 连接"})


"""
单条 WebSocket 连接的主循环：解析 start / human_feedback / chat 三类命令，
并保证同一连接同时只跑一个长任务——任务未结束时新请求会被直接拒绝。
连接断开或循环异常时会取消仍在运行的任务；`ping` 在这里就地回 `pong`。
它不是无状态转发器，前端看到的「已有任务正在运行」提示就来自这里。
"""
async def handle_websocket_communication(websocket, manager):
    running_task: asyncio.Task | None = None

    def run_long_running_task(awaitable: Awaitable) -> asyncio.Task:
        async def safe_run():
            try:
                await awaitable
            except asyncio.CancelledError:
                logger.info("任务已取消。")
                raise
            except Exception as e:
                logger.error(f"运行任务时出错：{e}\n{traceback.format_exc()}")
                await websocket.send_json(
                    {
                        "type": "logs",
                        "content": "error",
                        "output": friendly_error(e),
                    }
                )

        return asyncio.create_task(safe_run())

    try:
        while True:
            try:
                data = await websocket.receive_text()
                logger.info(f"收到 WebSocket 消息：{data[:50]}……" if len(data) > 50 else data)
                
                if data == "ping":
                    await websocket.send_text("pong")
                elif running_task and not running_task.done():
                    # 若已有任务在运行，则丢弃新请求
                    logger.warning(
                        f"任务运行期间收到新请求。请求预览：{data[: min(20, len(data))]}……"
                    )
                    await websocket.send_json(
                        {
                            "type": "logs",
                            "content": "warning",
                            "output": "已有任务正在运行，请稍候。",
                        }
                    )
                # 先去空白再判断前缀，使指令识别更统一
                elif data.strip().startswith("start"):
                    logger.info(f"正在处理 start 命令")
                    running_task = run_long_running_task(
                        handle_start_command(websocket, data, manager)
                    )
                elif data.strip().startswith("human_feedback"):
                    logger.info(f"正在处理 human_feedback 命令")
                    running_task = run_long_running_task(handle_human_feedback(data))
                elif data.strip().startswith("chat"):
                    logger.info(f"正在处理 chat 命令")
                    running_task = run_long_running_task(handle_chat_command(websocket, data))
                else:
                    error_msg = f"错误：未知命令或参数不足。收到：“{data[:100]}……”" if len(data) > 100 else f"错误：未知命令或参数不足。收到：“{data}”"
                    logger.error(error_msg)
                    print(error_msg)
                    await websocket.send_json({
                        "type": "error",
                        "content": "error",
                        "output": "服务器收到未知命令"
                    })
            except Exception as e:
                logger.error(f"WebSocket 出错：{str(e)}\n{traceback.format_exc()}")
                print(f"WebSocket 出错：{e}")
                break
    finally:
        if running_task and not running_task.done():
            running_task.cancel()

def extract_command_data(json_data: Dict) -> tuple:
    return (
        json_data.get("task"),
        json_data.get("report_type"),
        json_data.get("source_urls"),
        json_data.get("document_urls"),
        json_data.get("tone"),
        json_data.get("headers", {}),
        json_data.get("report_source"),
        json_data.get("query_domains", []),
        json_data.get("mcp_enabled", False),
        json_data.get("mcp_strategy", "fast"),
        json_data.get("mcp_configs", []),
        json_data.get("max_search_results"),
    )
