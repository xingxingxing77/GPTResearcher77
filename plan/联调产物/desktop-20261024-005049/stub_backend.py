"""P1 联调替身：脚本化 WS 研究事件 + 把 /api/* 代理到真实隔离 FastAPI(8100)。

仅用于本地验收，不属于生产代码。
"""

import asyncio
import json
import os
import time
from pathlib import Path

import requests
import uvicorn
from fastapi import FastAPI, Request, Response, WebSocket
from fastapi.middleware.cors import CORSMiddleware

UPSTREAM = "http://127.0.0.1:8100"
STUB_PORT = int(os.getenv("STUB_PORT", "8101"))
FAIL_SAVE = os.getenv("FAIL_SAVE", "0") == "1"

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


async def send_research(sock: WebSocket, task: str) -> None:
    if "FAIL" in task:
        await sock.send_json({"type": "logs", "content": "subqueries", "output": ["stub query"]})
        await sock.send_json({"type": "report", "output": "partial failure content"})
        await sock.send_json({"type": "error", "output": "stub failure"})
        await sock.close(1000, "error")
        return

    if "CLOSE" in task:
        await sock.send_json({"type": "report", "output": "partial close content"})
        await sock.close(1011, "abrupt close")
        return

    if "MALFORMED" in task:
        await sock.send_text("this is not json")
        await sock.send_json({"type": "mystery", "output": "unknown event"})
        await sock.send_json({"type": "report", "output": "after malformed "})
        await sock.send_json({"type": "path", "output": {"md": "outputs/malformed.md"}})
        await sock.close(1000, "done")
        return

    if "SLOW" in task:
        for index in range(80):
            await asyncio.sleep(0.25)
            await sock.send_json({"type": "report", "output": f"slow-{index} "})
        await sock.send_json({"type": "path", "output": {"md": "outputs/slow.md"}})
        await sock.close(1000, "done")
        return

    await sock.send_json({"type": "logs", "content": "subqueries", "output": "stub subqueries", "metadata": ["stub query 1", "stub query 2"]})
    await sock.send_json({"type": "report", "output": "# Stub Report\n\npart-1 "})
    await asyncio.sleep(0.2)
    await sock.send_json({"type": "report", "output": "part-2\n\n![img](/outputs/images/stub.png)"})
    await sock.send_json(
        {
            "type": "report_complete",
            "output": "# Stub Report\n\nfinal body\n\n![img](/outputs/images/stub.png)",
        }
    )
    await sock.send_json(
        {
            "type": "path",
            "output": {"pdf": "outputs/stub.pdf", "docx": "", "md": "outputs/stub.md"},
        }
    )
    await sock.close(1000, "done")


@app.websocket("/ws")
async def websocket_endpoint(sock: WebSocket) -> None:
    await sock.accept()
    try:
        while True:
            message = await sock.receive_text()
            if message == "ping":
                await sock.send_text("pong")
                continue
            if not message.startswith("start "):
                continue
            payload = json.loads(message[len("start "):])
            Path(__file__).with_name("start-payload.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            await send_research(sock, str(payload.get("task", "")))
            return
    except Exception as exc:  # noqa: BLE001 - 联调替身需要保留断开原因
        print("stub websocket closed:", type(exc).__name__, exc)


@app.post("/api/chat")
async def stub_chat(request: Request) -> Response:
    await request.json()
    return Response(
        content=json.dumps(
            {
                "response": {
                    "role": "assistant",
                    "content": "stub chat answer",
                    "timestamp": int(time.time() * 1000),
                    "metadata": {
                        "tool_calls": [
                            {
                                "tool": "quick_search",
                                "query": "stub query",
                                "search_metadata": {
                                    "sources": [
                                        {"title": "Stub source", "url": "https://example.com/stub"}
                                    ]
                                },
                            }
                        ]
                    },
                }
            },
            ensure_ascii=False,
        ),
        media_type="application/json",
    )


@app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"])
async def proxy_api(path: str, request: Request) -> Response:
    if FAIL_SAVE and request.method == "POST" and path == "reports":
        return Response(
            content=json.dumps({"error": "simulated save failure"}, ensure_ascii=False),
            status_code=500,
            media_type="application/json",
        )
    url = f"{UPSTREAM}/api/{path}"
    headers = {}
    if request.headers.get("content-type"):
        headers["Content-Type"] = request.headers["content-type"]

    body = await request.body()

    def forward_with_body():
        return requests.request(
            request.method,
            url,
            params=dict(request.query_params),
            data=body or None,
            headers=headers,
            timeout=30,
        )

    upstream = await asyncio.to_thread(forward_with_body)
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "application/json"),
    )


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=STUB_PORT, log_level="info")
