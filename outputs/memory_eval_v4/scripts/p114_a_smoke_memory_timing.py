# -*- coding: utf-8 -*-
"""记忆耗时与成本调查：产品默认链路（记忆已默认开启）+ 记忆阶段打点。

- 包装 manager.recall / manager.write_run：记录每段耗时与研究成本的增量
  （manager 的 cost_callback 就是 researcher.add_costs，前后差值即记忆阶段成本）。
- 两个真实研究任务（写卡 → 读卡），一次性集合，结束清理。
输出：frozen/work/smoke_memory_timing.json
"""
import asyncio
import io
import json
import os
import re
import sys
import time
import tracemalloc
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

for var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
    os.environ.pop(var, None)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(
        r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY|TAVILY_API_KEY|RETRIEVER|OLLAMA_BASE_URL)=(.*)$",
        line.strip(),
    )
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

ARK_KEY = os.environ["ARK_API_KEY"]
os.environ.update({
    "MEMORY_COLLECTION": "gptr_episodic_smoke_timing_20261125",
    "MEMORY_SCOPE": "smoke",
    "FAST_LLM": "openai:glm-5.3-flash",
    "SMART_LLM": "openai:glm-5.3-flash",
    "STRATEGIC_LLM": "openai:glm-5.3-flash",
    "OPENAI_BASE_URL": "https://ark.cn-beijing.volces.com/api/coding/v3",
    "OPENAI_API_KEY": ARK_KEY,
    "LLM_KWARGS": "{}",
    "EMBEDDING": "ollama:bge-m3",
})
# MEMORY_ENABLED 不再显式设置——验证产品默认 True 生效

W = ROOT / "outputs/memory_eval_v4/frozen/work"
OUT = W / "smoke_memory_timing.json"
COLL = "gptr_episodic_smoke_timing_20261125"
TASK1 = "2025 年诺贝尔物理学奖的获奖成果和意义是什么？"
TASK2 = "宏观量子隧穿现象在量子计算领域的后续应用有哪些？"

from gpt_researcher.agent import GPTResearcher  # noqa: E402
from qdrant_client import QdrantClient  # noqa: E402


def qdrant():
    return QdrantClient(
        url=os.environ["MEMORY_QDRANT_URL"], api_key=os.environ.get("QDRANT_API_KEY"),
        timeout=15, check_compatibility=False,
    )


def count() -> int:
    try:
        return qdrant().count(COLL, exact=True).count
    except Exception:
        return -1


def cleanup() -> bool:
    try:
        c = qdrant()
        if c.collection_exists(COLL):
            c.delete_collection(COLL)
        return True
    except Exception:
        return False


async def run_task(query: str, label: str) -> dict:
    stats = {"recall_seconds": 0.0, "recall_tokens": 0.0, "write_seconds": 0.0, "write_tokens": 0.0,
             "recall_calls": 0, "write_calls": 0}
    row = {"task": label, "query": query, "enabled_default": None}
    t0 = time.perf_counter()
    c_start = 0.0
    try:
        researcher = GPTResearcher(query=query, report_type="research_report", verbose=False)
        row["enabled_default"] = researcher.episodic_memory is not None  # 未设 env，验证默认 True
        manager = researcher.episodic_memory
        if manager is not None:
            orig_recall, orig_write = manager.recall, manager.write_run

            async def timed_recall(q):
                a = time.perf_counter()
                b = getattr(researcher, "memory_cost_tokens", 0.0)
                try:
                    return await orig_recall(q)
                finally:
                    stats["recall_seconds"] += time.perf_counter() - a
                    stats["recall_tokens"] += getattr(researcher, "memory_cost_tokens", 0.0) - b
                    stats["recall_calls"] += 1

            async def timed_write(*args, **kwargs):
                a = time.perf_counter()
                b = getattr(researcher, "memory_cost_tokens", 0.0)
                try:
                    return await orig_write(*args, **kwargs)
                finally:
                    stats["write_seconds"] += time.perf_counter() - a
                    stats["write_tokens"] += getattr(researcher, "memory_cost_tokens", 0.0) - b
                    stats["write_calls"] += 1

            manager.recall = timed_recall
            manager.write_run = timed_write
        c_start = researcher.get_costs()
        await researcher.conduct_research()
        ctx = getattr(researcher, "research_context", None)
        sources = list(getattr(ctx, "sources", []) or []) if ctx is not None else []
        row["sources"] = len(sources)
        row["memory_docs"] = sum(
            1 for s in sources if "MEMORY" in str(getattr(s, "origin", "")).upper()
        )
        row["total_cost"] = round(float(researcher.get_costs()) - float(c_start), 4)
    except Exception as exc:
        row["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    row["total_seconds"] = round(time.perf_counter() - t0, 1)
    row.update({
        "recall_seconds": round(stats["recall_seconds"], 1),
        "recall_tokens": round(stats["recall_tokens"], 0),
        "recall_calls": stats["recall_calls"],
        "write_seconds": round(stats["write_seconds"], 1),
        "write_tokens": round(stats["write_tokens"], 0),
        "write_calls": stats["write_calls"],
    })
    memory_seconds = row["recall_seconds"] + row["write_seconds"]
    row["memory_tokens"] = int(row["recall_tokens"] + row["write_tokens"])
    row["memory_seconds"] = round(memory_seconds, 1)
    row["memory_seconds_pct"] = round(100 * memory_seconds / row["total_seconds"], 1) if row["total_seconds"] else None
    return row


async def main():
    tracemalloc.start()
    out = {"collection": COLL, "tasks": []}
    before = count()
    task1 = await run_task(TASK1, "task1_write")
    out["tasks"].append(task1)
    print("TASK1", json.dumps(task1, ensure_ascii=False), flush=True)
    out["memories_after_task1"] = count()
    task2 = await run_task(TASK2, "task2_recall")
    out["tasks"].append(task2)
    print("TASK2", json.dumps(task2, ensure_ascii=False), flush=True)
    out["memories_after_task2"] = count()
    out["peak_memory_mb"] = round(tracemalloc.get_traced_memory()[1] / 1024 / 1024, 1)
    out["cleanup"] = cleanup()
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("SUMMARY", json.dumps(out, ensure_ascii=False)[:800], flush=True)


asyncio.run(main())
