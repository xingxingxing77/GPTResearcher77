# -*- coding: utf-8 -*-
"""plan/32：写侧真实写读闭环。A 阶段 3 条任务写入记忆，B 阶段 2 条追问 + 1 条对照召回。"""
import asyncio
import io
import json
import os
import sys
import time
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))
import httpx

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())
os.environ["FAST_LLM"] = "openai:glm-5.3-flash"
os.environ["SMART_LLM"] = "openai:glm-5.3-flash"
os.environ["OPENAI_BASE_URL"] = "https://ark.cn-beijing.volces.com/api/coding/v3"
if os.environ.get("ARK_API_KEY"):
    os.environ["OPENAI_API_KEY"] = os.environ["ARK_API_KEY"]
os.environ["LLM_KWARGS"] = "{}"
os.environ["MEMORY_ENABLED"] = "true"
os.environ["MEMORY_COLLECTION"] = "gptr_prod_shadow_20261119"
os.environ["MEMORY_SCOPE"] = "prod-shadow"
os.environ["EMBEDDING"] = "ollama:bge-m3"

from gpt_researcher.agent import GPTResearcher  # noqa: E402
from gpt_researcher.context.context_model import Origin  # noqa: E402

COLL = "gptr_prod_shadow_20261119"
OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/prod_shadow_2026-11-19"
OUT.mkdir(parents=True, exist_ok=True)
WRITE_QUERIES = [
    "2025 年国际海事组织（IMO）航运脱碳规则有哪些新进展？",
    "日本福岛核污染水排海 2025 年的监测与周边国家反应如何？",
    "2025 年全球咖啡价格为什么上涨？主要产区天气和库存情况如何？",
]
READ_QUERIES = [
    ("followup_imo", "IMO 2025 航运脱碳新规对船东的燃料成本有什么影响？"),
    ("followup_fukushima", "日本核污染水排海监测 2025 年有哪些争议？"),
    ("control", "2025 年全球铂金价格走势如何？"),
]


def qcount():
    with httpx.Client(trust_env=False, timeout=10) as c:
        r = c.get(f"http://127.0.0.1:6333/collections/{COLL}")
        if r.status_code == 404:
            return 0
        return r.json()["result"]["points_count"]


def ensure_collection():
    with httpx.Client(trust_env=False, timeout=10) as c:
        r = c.get(f"http://127.0.0.1:6333/collections/{COLL}")
        if r.status_code == 404:
            r = c.put(f"http://127.0.0.1:6333/collections/{COLL}",
                      json={"vectors": {"size": 1024, "distance": "Cosine"}})
            r.raise_for_status()
        else:
            assert r.json()["result"]["points_count"] == 0, "集合非空，先换名或清空"


async def run_research(query: str, tag: str, wrap_recall: bool = False, calls: list | None = None):
    started = time.perf_counter()
    researcher = GPTResearcher(query=query, report_type="research_report")
    if wrap_recall and researcher.episodic_memory is not None:
        orig = researcher.episodic_memory.recall
        async def timed(q, _orig=orig):
            t0 = time.perf_counter()
            res = await _orig(q)
            if calls is not None:
                calls.append({"query": q, "seconds": round(time.perf_counter() - t0, 1),
                              "delivered": len(res.documents),
                              "memory_ids": [m[:8] for m in (res.memory_ids or [])]})
            return res
        researcher.episodic_memory.recall = timed
    before = qcount()
    await researcher.conduct_research()
    research_done = time.perf_counter()
    report = await researcher.write_report()
    after = qcount()
    mem_docs = getattr(researcher.research_conductor, "_memory_docs", []) or []
    try:
        ctx_mem = sum(1 for s in researcher.research_context.sources if s.origin == Origin.MEMORY)
    except Exception:
        ctx_mem = -1
    rec = {"tag": tag, "query": query, "q_before": before, "q_after": after,
           "writes": after - before, "memory_docs": len(mem_docs),
           "context_memory_entries": ctx_mem, "recall_calls": calls or [],
           "research_seconds": round(research_done - started, 1),
           "total_seconds": round(time.perf_counter() - started, 1),
           "report_chars": len(report)}
    (OUT / f"{tag}.md").write_text(report, encoding="utf-8")
    print(json.dumps({k: rec[k] for k in ("tag", "writes", "memory_docs", "context_memory_entries", "total_seconds")}, ensure_ascii=False), flush=True)
    return rec


async def main():
    ensure_collection()
    results = {"write": [], "read": []}
    for i, q in enumerate(WRITE_QUERIES, 1):
        results["write"].append(await run_research(q, f"write_{i}"))
    for tag, q in READ_QUERIES:
        calls = []
        results["read"].append(await run_research(q, tag, wrap_recall=True, calls=calls))
    (OUT / "prod_shadow_result.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print("saved", OUT / "prod_shadow_result.json", flush=True)


asyncio.run(main())
