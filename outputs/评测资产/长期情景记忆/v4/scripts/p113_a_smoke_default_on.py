# -*- coding: utf-8 -*-
"""plan/48 冒烟：产品默认链路开启长期记忆，跑两个真实研究任务（写卡→读卡）。

- 一次性集合 gptr_episodic_smoke_20261125，不碰主库/试点库；结束后删除。
- 三个 LLM 覆盖为 ARK 云端；嵌入 ollama:bge-m3；重排 8081。
- 记录：每任务耗时、写卡数、读侧命中（Origin.MEMORY）、异常、token 成本、Python 内存峰值。
输出：frozen/work/smoke_memory_on.json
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

# 先清代理，再读 .env 注入 ARK key
for var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
    os.environ.pop(var, None)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY|TAVILY_API_KEY|RETRIEVER|OLLAMA_BASE_URL)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

ARK_KEY = os.environ["ARK_API_KEY"]
os.environ.update({
    "MEMORY_ENABLED": "True",
    "MEMORY_COLLECTION": "gptr_episodic_smoke_20261125",
    "MEMORY_SCOPE": "smoke",
    "MEMORY_YEAR_GATE": "True",
    "MEMORY_LLM_GATE": "True",
    "MEMORY_LLM_GATE_PROVIDER": "ark-anthropic",
    "MEMORY_LLM_GATE_MODEL": "glm-5.3-flash",
    "MEMORY_RERANK_URL": "http://127.0.0.1:8081",
    "MEMORY_RERANK_MIN_SCORE": "2.8",
    "MEMORY_MULTIFACT_COVERAGE": "True",
    "MEMORY_COMBINATION_CHECK": "True",
    "MEMORY_JUDGE_FAIL_CLOSED": "True",
    "FAST_LLM": "openai:glm-5.3-flash",
    "SMART_LLM": "openai:glm-5.3-flash",
    "STRATEGIC_LLM": "openai:glm-5.3-flash",
    "OPENAI_BASE_URL": "https://ark.cn-beijing.volces.com/api/coding/v3",
    "OPENAI_API_KEY": ARK_KEY,
    "LLM_KWARGS": "{}",
    "EMBEDDING": "ollama:bge-m3",
})

W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
OUT = W / "smoke_memory_on.json"
COLL = "gptr_episodic_smoke_20261125"
TASK1 = "2025 年诺贝尔物理学奖的获奖成果和意义是什么？"
TASK2 = "宏观量子隧穿现象在量子计算领域的后续应用有哪些？"

from gpt_researcher.agent import GPTResearcher  # noqa: E402
from qdrant_client import QdrantClient  # noqa: E402


def collection_count() -> int:
    try:
        c = QdrantClient(url=os.environ["MEMORY_QDRANT_URL"], api_key=os.environ.get("QDRANT_API_KEY"),
                         timeout=15, check_compatibility=False)
        return c.count(COLL, exact=True).count
    except Exception:
        return -1


def cleanup():
    try:
        c = QdrantClient(url=os.environ["MEMORY_QDRANT_URL"], api_key=os.environ.get("QDRANT_API_KEY"),
                         timeout=15, check_compatibility=False)
        if c.collection_exists(COLL):
            c.delete_collection(COLL)
        return True
    except Exception as exc:
        print("cleanup failed:", exc)
        return False


async def run_task(query: str) -> dict:
    row = {"query": query, "seconds": None, "error": "", "memory_docs": 0, "sources": 0, "cost": None}
    t0 = time.perf_counter()
    try:
        researcher = GPTResearcher(query=query, report_type="research_report", verbose=False)
        await researcher.conduct_research()
        ctx = getattr(researcher, "research_context", None)
        if ctx is not None:
            sources = list(getattr(ctx, "sources", []) or [])
            row["sources"] = len(sources)
            row["memory_docs"] = sum(
                1 for s in sources if str(getattr(s, "origin", "")) in ("Origin.MEMORY", "memory")
            )
        row["cost"] = round(float(researcher.get_costs()), 4) if hasattr(researcher, "get_costs") else None
    except Exception as exc:
        row["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    row["seconds"] = round(time.perf_counter() - t0, 1)
    return row


async def main():
    tracemalloc.start()
    out = {"collection": COLL, "tasks": []}
    before = collection_count()
    task1 = await run_task(TASK1)
    out["tasks"].append(task1)
    print("TASK1", json.dumps(task1, ensure_ascii=False), flush=True)
    after1 = collection_count()
    out["memories_after_task1"] = after1
    print("memories_after_task1:", after1, flush=True)

    task2 = await run_task(TASK2)
    out["tasks"].append(task2)
    print("TASK2", json.dumps(task2, ensure_ascii=False), flush=True)
    out["memories_after_task2"] = collection_count()
    out["peak_memory_mb"] = round(tracemalloc.get_traced_memory()[1] / 1024 / 1024, 1)
    out["cleanup"] = cleanup()
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("SUMMARY", json.dumps(out, ensure_ascii=False)[:600], flush=True)


asyncio.run(main())
