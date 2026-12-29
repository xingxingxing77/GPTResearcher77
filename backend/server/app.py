import json
import os
from typing import Dict, List, Any
import time
import logging
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore", message="Valid config keys have changed in V2")
warnings.filterwarnings("ignore", category=UserWarning, module="pydantic")

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect, File, UploadFile, BackgroundTasks, HTTPException
from contextlib import asynccontextmanager
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse
from pydantic import BaseModel, ConfigDict

sys.path.insert(0, os.path.abspath(os.path.dirname(os.path.dirname(__file__))))

from server.websocket_manager import WebSocketManager
from server.server_utils import (
    get_config_dict, sanitize_filename,
    update_environment_variables, handle_file_upload, handle_file_deletion,
    execute_multi_agents, handle_websocket_communication
)
from server.agent_discovery import build_agent_discovery_document

from server.websocket_manager import run_agent
from utils import write_md_to_word, write_md_to_pdf
from gpt_researcher.utils.enum import ReportType, Tone
from chat.chat import ChatAgentWithMemory

from server.report_store import ReportStore
from server.task_memory_store import (
    load_task_memory,
    load_task_memory_for_session,
    load_task_memory_status,
    resolve_and_build_reuse,
    save_task_memory_from_researcher,
    save_task_memory_snapshot,
)
from server.error_messages import friendly_error


logger = logging.getLogger(__name__)

logger.propagate = True

logging.getLogger("uvicorn.supervisors.ChangeReload").setLevel(logging.WARNING)



class ResearchRequest(BaseModel):
    task: str
    report_type: str
    report_source: str
    tone: str
    headers: dict | None = None
    repo_name: str
    branch_name: str
    generate_in_background: bool = True
    session_id: str | None = None
    parent_research_id: str | None = None


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    
    report: str
    messages: List[Dict[str, Any]]
    research_id: str | None = None
    session_id: str | None = None
    conversation_id: str | None = None


class TaskMemorySnapshotRequest(BaseModel):
    research_id: str = ""
    session_id: str | None = None
    parent_research_id: str | None = None
    snapshot: Dict[str, Any] | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    from gpt_researcher.utils.logging_config import setup_research_logging
    setup_research_logging()
    os.makedirs("outputs", exist_ok=True)
    app.mount("/outputs", StaticFiles(directory="outputs"), name="outputs")
    
    frontend_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "frontend")
    if os.path.exists(frontend_path):
        app.mount("/site", StaticFiles(directory=frontend_path), name="frontend")
        logger.debug(f"前端已挂载：{frontend_path}")
        
        static_path = os.path.join(frontend_path, "static")
        if os.path.exists(static_path):
            app.mount("/static", StaticFiles(directory=static_path), name="static")
            logger.debug(f"静态资源已挂载：{static_path}")
    else:
        logger.warning(f"未找到前端目录：{frontend_path}")
    
    logger.info("GPT Researcher API 已就绪——本地模式（无数据库持久化）")
    yield
    logger.info("研究 API 正在关闭")

app = FastAPI(lifespan=lifespan)

allowed_origins_env = os.getenv("CORS_ALLOW_ORIGINS")
ALLOWED_ORIGINS = (
    [o.strip() for o in allowed_origins_env.split(",") if o.strip()]
    if allowed_origins_env
    else [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


frontend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "frontend"))

app.mount("/static", StaticFiles(directory=os.path.join(frontend_dir, "static")), name="static")
app.mount("/site", StaticFiles(directory=frontend_dir), name="site")

manager = WebSocketManager()

_report_store_path = Path(os.getenv('REPORT_STORE_PATH', os.path.join('data', 'reports.json')))
_report_store_path.parent.mkdir(parents=True, exist_ok=True)
report_store = ReportStore(_report_store_path)

DOC_PATH = os.getenv("DOC_PATH", "./my-docs")





@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
async def serve_frontend():
    frontend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "frontend"))
    index_path = os.path.join(frontend_dir, "index.html")
    
    if not os.path.exists(index_path):
        raise HTTPException(status_code=404, detail="前端 index.html 不存在")
    
    with open(index_path, "r", encoding="utf-8") as f:
        content = f.read()
    
    return HTMLResponse(content=content)


@app.get("/.well-known/agent-discovery.json")
async def agent_discovery(request: Request):
    origin = str(request.base_url).rstrip("/")
    domain = request.url.hostname or request.headers.get("host", "")
    contact = os.getenv("AGENT_DISCOVERY_CONTACT")

    document = build_agent_discovery_document(origin=origin, domain=domain, contact=contact)
    response = JSONResponse(content=document)
    response.headers["Access-Control-Allow-Origin"] = "*"
    return response

@app.get("/report/{research_id}")
async def read_report(request: Request, research_id: str):
    docx_path = os.path.join('outputs', f"{research_id}.docx")
    if not os.path.exists(docx_path):
        return {"message": "报告不存在。"}
    return FileResponse(docx_path)


@app.get("/api/reports")
async def get_all_reports(report_ids: str = None):
    report_ids_list = report_ids.split(",") if report_ids else None
    reports = await report_store.list_reports(report_ids_list)
    return {"reports": reports}


@app.get("/api/reports/{research_id}")
async def get_report_by_id(research_id: str):
    report = await report_store.get_report(research_id)
    if report is None:
        raise HTTPException(status_code=404, detail="报告不存在")
    return {"report": report}


@app.post("/api/reports")
async def create_or_update_report(request: Request):
    try:
        data = await request.json()
        research_id = data.get("id", "temp_id")

        now_ms = int(time.time() * 1000)
        existing = await report_store.get_report(research_id)
        incoming_timestamp = data.get("timestamp")
        timestamp = incoming_timestamp if isinstance(incoming_timestamp, int) else now_ms
        if existing and isinstance(existing.get("timestamp"), int):
            timestamp = max(timestamp, existing["timestamp"])

        report = {
            "id": research_id,
            "question": data.get("question"),
            "answer": data.get("answer"),
            "orderedData": data.get("orderedData") or [],
            "chatMessages": data.get("chatMessages") or [],
            "timestamp": timestamp,
        }
        if data.get("report_type") is not None:
            report["report_type"] = data["report_type"]
        if isinstance(data.get("session_id"), str) and data["session_id"]:
            report["session_id"] = data["session_id"]
        if isinstance(data.get("parent_research_id"), str) and data["parent_research_id"]:
            report["parent_research_id"] = data["parent_research_id"]

        await report_store.upsert_report(research_id, report)
        return {"success": True, "id": research_id}
    except Exception as e:
        logger.error(f"处理报告创建时出错：{e}")
        raise HTTPException(status_code=500, detail=friendly_error(e))


@app.put("/api/reports/{research_id}")
async def update_report(research_id: str, request: Request):
    existing = await report_store.get_report(research_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="报告不存在")

    data = await request.json()
    now_ms = int(time.time() * 1000)

    updated = {
        **existing,
        **{k: v for k, v in data.items() if v is not None},
        "id": research_id,
        "timestamp": now_ms,
    }
    for field in ("session_id", "parent_research_id"):
        if isinstance(updated.get(field), str) and not updated[field]:
            updated.pop(field, None)

    await report_store.upsert_report(research_id, updated)
    return {"success": True, "id": research_id}


@app.delete("/api/reports/{research_id}")
async def delete_report(research_id: str):
    existed = await report_store.delete_report(research_id)
    if not existed:
        raise HTTPException(status_code=404, detail="报告不存在")
    return {"success": True}


@app.get("/api/reports/{research_id}/chat")
async def get_report_chat(research_id: str):
    report = await report_store.get_report(research_id)
    if report is None:
        raise HTTPException(status_code=404, detail="报告不存在")
    return {"chatMessages": report.get("chatMessages") or []}


@app.post("/api/reports/{research_id}/chat")
async def add_report_chat_message(research_id: str, request: Request):
    report = await report_store.get_report(research_id)
    if report is None:
        raise HTTPException(status_code=404, detail="报告不存在")

    message = await request.json()
    chat_messages = report.get("chatMessages") or []
    if isinstance(chat_messages, list):
        chat_messages = [*chat_messages, message]
    else:
        chat_messages = [message]

    now_ms = int(time.time() * 1000)
    updated = {
        **report,
        "chatMessages": chat_messages,
        "timestamp": now_ms,
    }

    await report_store.upsert_report(research_id, updated)
    return {"success": True, "id": research_id}


@app.get("/api/task-memory/reuse")
async def get_task_memory_reuse(
    session_id: str | None = None,
    parent_research_id: str | None = None,
    exclude_research_id: str | None = None,
):
    try:
        resolved = await resolve_and_build_reuse(
            session_id=session_id,
            parent_research_id=parent_research_id,
            exclude_research_id=exclude_research_id,
        )
        return {
            "session_id": str(resolved.get("session_id") or ""),
            "parent_research_id": str(resolved.get("parent_research_id") or ""),
            "reuse": resolved.get("reuse_payload"),
        }
    except Exception as exc:
        logger.warning("读取任务记忆复用载荷失败（按无复用处理）：%s", exc)
        return {
            "session_id": str(session_id or ""),
            "parent_research_id": str(parent_research_id or ""),
            "reuse": None,
        }


@app.post("/api/task-memory/snapshot")
async def submit_task_memory_snapshot(payload: TaskMemorySnapshotRequest):
    try:
        saved = await save_task_memory_snapshot(
            payload.snapshot,
            payload.research_id,
            session_id=payload.session_id,
            parent_research_id=payload.parent_research_id,
        )
        return {"success": bool(saved), "saved": bool(saved)}
    except Exception as exc:
        logger.warning("接收前端任务记忆快照失败（不影响报告）：%s", exc)
        return {"success": False, "saved": False}


"""
`/report/` 的落盘任务：调用 run_agent 生成报告文本，再同时写出 docx 与 pdf，
普通报告还会返回来源 URL、成本、已访问 URL 与图片等元数据。
它不是 GPTResearcher.write_report——后者只产出 markdown 文本，
这里负责后端文件产物与 API 响应结构；后台模式下由 BackgroundTasks 调度。
"""
async def write_report(research_request: ResearchRequest, research_id: str = None):
    session_ctx = await resolve_and_build_reuse(
        session_id=getattr(research_request, "session_id", None),
        parent_research_id=getattr(research_request, "parent_research_id", None),
        exclude_research_id=research_id,
    )
    from server.server_utils import CustomLogsHandler
    logs_handler = CustomLogsHandler(None, research_request.task)
    try:
        report_information = await run_agent(
            task=research_request.task,
            report_type=research_request.report_type,
            report_source=research_request.report_source,
            source_urls=[],
            document_urls=[],
            tone=Tone[research_request.tone],
            websocket=None,
            stream_output=None,
            headers=research_request.headers,
            query_domains=[],
            config_path="",
            return_researcher=True,
            session_reuse=session_ctx.get("reuse_payload"),
            research_id=research_id,
            session_id=session_ctx.get("session_id"),
            parent_research_id=session_ctx.get("parent_research_id"),
            logs_handler=logs_handler,
        )
    finally:
        logs_handler.flush()

    if isinstance(report_information, tuple):
        report, researcher = report_information
    else:
        report, researcher = report_information, None
    docx_path = await write_md_to_word(report, research_id)
    pdf_path = await write_md_to_pdf(report, research_id)
    if research_request.report_type != ReportType.MultiAgents.value:
        try:
            await save_task_memory_from_researcher(
                researcher,
                research_id,
                session_id=session_ctx.get("session_id"),
                parent_research_id=session_ctx.get("parent_research_id"),
            )
        except Exception as exc:
            logger.warning("保存任务记忆快照 %s 失败（不影响报告）：%s", research_id, exc)
        response = {
            "research_id": research_id,
            "research_information": {
                "source_urls": researcher.get_source_urls(),
                "research_costs": researcher.get_costs(),
                "visited_urls": list(researcher.visited_urls),
                "research_images": researcher.get_research_images(),
            },
            "report": report,
            "docx_path": docx_path,
            "pdf_path": pdf_path
        }
    else:
        if isinstance(researcher, dict):
            try:
                await save_task_memory_snapshot(
                    researcher,
                    research_id,
                    session_id=session_ctx.get("session_id"),
                    parent_research_id=session_ctx.get("parent_research_id"),
                )
            except Exception as exc:
                logger.warning("保存多智能体任务记忆快照 %s 失败（不影响报告）：%s", research_id, exc)
        response = { "research_id": research_id, "report": "", "docx_path": docx_path, "pdf_path": pdf_path }

    return response

@app.post("/report/")
async def generate_report(research_request: ResearchRequest, background_tasks: BackgroundTasks):
    research_id = sanitize_filename(f"task_{int(time.time())}_{research_request.task}")

    if research_request.generate_in_background:
        background_tasks.add_task(write_report, research_request=research_request, research_id=research_id)
        return {"message": "报告正在后台生成，请稍后查看。",
                "research_id": research_id}
    else:
        response = await write_report(research_request, research_id)
        return response


@app.get("/files/")
async def list_files():
    if not os.path.exists(DOC_PATH):
        os.makedirs(DOC_PATH, exist_ok=True)
    files = os.listdir(DOC_PATH)
    logger.info("目录 %s 中的文件：%s", DOC_PATH, files)
    return {"files": files}


@app.post("/api/multi_agents")
async def run_multi_agents():
    return await execute_multi_agents(manager)


@app.post("/upload/")
async def upload_file(file: UploadFile = File(...)):
    return await handle_file_upload(file, DOC_PATH)


@app.delete("/files/{filename}")
async def delete_file(filename: str):
    return await handle_file_deletion(filename, DOC_PATH)


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        await handle_websocket_communication(websocket, manager)
    except WebSocketDisconnect as e:
        logger.info(f"WebSocket 已断开，代码 {e.code}，原因：“{e.reason}”")
        await manager.disconnect(websocket)
    except Exception as e:
        logger.error(f"WebSocket 发生未预期错误：{str(e)}")
        await manager.disconnect(websocket)

@app.post("/api/chat")
async def chat(chat_request: ChatRequest):
    try:
        logger.info(f"收到聊天请求，共 {len(chat_request.messages)} 条消息")

        task_memory = await load_task_memory(chat_request.research_id)
        if task_memory is None and chat_request.session_id:
            task_memory = await load_task_memory_for_session(chat_request.session_id)
        task_memory_used = task_memory is not None
        task_memory_status = "used" if task_memory_used else await load_task_memory_status(
            chat_request.research_id, chat_request.session_id
        )
        if chat_request.research_id or chat_request.session_id:
            logger.info(
                "聊天请求 research_id=%s session_id=%s，任务记忆%s",
                chat_request.research_id,
                chat_request.session_id,
                "已载入" if task_memory_used else "未找到",
            )

        chat_agent = ChatAgentWithMemory(
            report=chat_request.report,
            config_path="default",
            headers=None,
            task_memory=task_memory,
        )
        chat_agent.conversation_id = chat_request.conversation_id

        response_content, tool_calls_metadata = await chat_agent.chat(chat_request.messages, None)
        logger.info(f"响应内容：{response_content}")
        logger.info(f"已获得聊天响应，长度：{len(response_content) if response_content else 0}")
        
        if tool_calls_metadata:
            logger.info(f"使用的工具调用：{json.dumps(tool_calls_metadata)}")

        metadata = {}
        if tool_calls_metadata:
            metadata["tool_calls"] = tool_calls_metadata
        metadata["task_memory_used"] = task_memory_used
        metadata["task_memory_status"] = task_memory_status
        short_term_status = getattr(chat_agent, "short_term_memory_status", None)
        if short_term_status:
            metadata["short_term_memory_status"] = short_term_status

        response_message = {
            "role": "assistant",
            "content": response_content,
            "timestamp": int(time.time() * 1000),
            "metadata": metadata if metadata else None
        }

        logger.info(f"返回格式化响应：{json.dumps(response_message)[:100]}……")
        return {"response": response_message}
    except Exception as e:
        logger.error(f"处理聊天请求时出错：{str(e)}", exc_info=True)
        return {"error": friendly_error(e)}
