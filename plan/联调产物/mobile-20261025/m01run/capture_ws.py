"""L2 地面真值抓取：直连真实后端 WS，跑一次英文任务研究，逐事件落盘 events.jsonl。"""
import asyncio
import json
import time
import urllib.request

from websockets.asyncio.client import connect

START = {
    "task": "Key challenges and recent advances in retrieval-augmented generation (RAG)",
    "report_type": "research_report",
    "report_source": "web",
    "tone": "Objective",
    "query_domains": [],
    "mcp_configs": [],
    "mcp_enabled": False,
    "mcp_strategy": "fast",
}


async def main() -> None:
    with open("events.jsonl", "w", encoding="utf-8") as handle:
        async with connect("ws://127.0.0.1:8100/ws", max_size=64 * 1024 * 1024) as ws:
            await ws.send("start " + json.dumps(START, ensure_ascii=False))
            while True:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=1800)
                except asyncio.TimeoutError:
                    handle.write(json.dumps({"_timeout": True}) + "\n")
                    break
                except Exception as exc:
                    handle.write(json.dumps({"_closed": type(exc).__name__, "reason": str(exc)[:120]}) + "\n")
                    break
                try:
                    data = json.loads(raw)
                except Exception:
                    handle.write(json.dumps({"_text": str(raw)[:100]}) + "\n")
                    continue
                if isinstance(data, dict) and "type" not in data and "query" in data:
                    data["_note"] = "initial query payload"
                output = data.get("output") if isinstance(data, dict) else None
                size = len(str(output)) if output is not None else 0
                summary = {
                    "type": data.get("type") if isinstance(data, dict) else "?",
                    "content": data.get("content") if isinstance(data, dict) else None,
                    "output_size": size,
                    "ts": round(time.time() - t0, 1),
                }
                handle.write(json.dumps(summary, ensure_ascii=False) + "\n")
                handle.flush()
                if isinstance(data, dict) and data.get("type") == "path":
                    break
    print("capture done")


t0 = time.time()
asyncio.run(main())
