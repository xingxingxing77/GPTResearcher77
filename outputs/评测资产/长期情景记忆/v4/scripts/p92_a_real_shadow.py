# -*- coding: utf-8 -*-
"""plan/25：端到端真实任务冒烟——真实 GPTResearcher（网络检索 + 记忆召回并行 + 报告写作）。

环境覆盖：MEMORY_ENABLED=true、评测集合与 scope、EMBEDDING=ollama:bge-m3-cpu；
其余配置走 .env 现状（本地 qwen2.5-7B、Tavily 检索、多记忆返回默认开）。
输出：outputs/评测资产/长期情景记忆/v4/smoke_expanded3/smoke_result.json + 两份报告文本。
"""
import asyncio
import io
import json
import os
import sys
import time
from pathlib import Path

os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

# 环境覆盖（在导入 gpt_researcher 之前注入）
for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())
# 真实冒烟固定走云端 LLM（用户指令，plan/25 修订 1）：规划与报告写作用 ARK coding 网关的
# OpenAI 协议端点上的 glm-5.3-flash（与评测验证的判定模型同源）
os.environ["FAST_LLM"] = "openai:glm-5.3-flash"
os.environ["SMART_LLM"] = "openai:glm-5.3-flash"
os.environ["OPENAI_BASE_URL"] = "https://ark.cn-beijing.volces.com/api/coding/v3"
if os.environ.get("ARK_API_KEY"):
    os.environ["OPENAI_API_KEY"] = os.environ["ARK_API_KEY"]
# LLM_KWARGS 的 num_ctx 是 Ollama 专用参数，OpenAI 协议端点不认（会 10 次重试全失败）；
# 云端冒烟置空
os.environ["LLM_KWARGS"] = "{}"
os.environ["MEMORY_ENABLED"] = "true"
os.environ["MEMORY_COLLECTION"] = "gptr_memory_eval_v4_expanded3"
os.environ["MEMORY_SCOPE"] = "mem-v3"
# 嵌入口径与库元数据一致（库内记录 embedding_model=ollama:bge-m3；
# bge-m3 与 bge-m3-cpu 权重相同、向量余弦 1.000000，实测等价）
os.environ["EMBEDDING"] = "ollama:bge-m3"

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from gpt_researcher.agent import GPTResearcher  # noqa: E402
from gpt_researcher.memory import episodic_memory as _episodic  # noqa: E402
_episodic.LLM_GATE_TIMEOUT_SECONDS = 90
from gpt_researcher.context.context_model import Origin  # noqa: E402

QUERIES = [
    "香港稳定币监管框架和首批牌照进展如何？对发行人资本和储备有什么要求？",
    "欧盟电池法规的碳足迹要求和 CBAM 碳价，对出口欧洲的电池企业成本怎么叠加？绿电采购能抵消哪部分？",
    "2024 年中国粮食产量和转基因玉米大豆商业化试点范围如何？2025 年实际推广面积有官方数据吗？",
]
OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/real_shadow_2026-11-19"
OUT.mkdir(parents=True, exist_ok=True)


async def run_one(idx: int, query: str) -> dict:
    started = time.perf_counter()
    researcher = GPTResearcher(query=query, report_type="research_report")
    calls = []
    if researcher.episodic_memory is not None:
        _orig_recall = researcher.episodic_memory.recall
        async def _timed_recall(q, _orig=_orig_recall):
            t0 = time.perf_counter()
            res = await _orig(q)
            calls.append({"query": q, "seconds": round(time.perf_counter() - t0, 1),
                          "delivered": len(res.documents),
                          "memory_ids": [m[:8] for m in (res.memory_ids or [])]})
            return res
        researcher.episodic_memory.recall = _timed_recall
    await researcher.conduct_research()
    research_done = time.perf_counter()
    report = await researcher.write_report()
    total_done = time.perf_counter()

    # 记忆文档进入上下文的直接证据：
    # - research_conductor._memory_docs：召回实际交付并 observe 进上下文的记忆（真实交付记录）
    # - research_context.sources 里 Origin.MEMORY 的条目（上下文账本侧）
    mem_docs = []
    try:
        conductor_docs = getattr(researcher.research_conductor, "_memory_docs", []) or []
        for doc in conductor_docs:
            mem_docs.append({"memory_hint": doc.title, "url": doc.url,
                             "content_head": doc.content[:80]})
    except Exception as exc:
        mem_docs = [{"error": f"conductor 遍历失败: {exc}"}]
    try:
        ctx_mem = sum(1 for s in researcher.research_context.sources if s.origin == Origin.MEMORY)
    except Exception:
        ctx_mem = -1

    rec = {
        "query": query,
        "research_seconds": round(research_done - started, 1),
        "total_seconds": round(total_done - started, 1),
        "memory_docs_in_context": len(mem_docs),
        "context_memory_entries": ctx_mem,
        "memory_docs": mem_docs,
        "recall_calls": calls,
        "report_chars": len(report),
        "report_head": report[:400],
    }
    (OUT / f"report_{idx}.md").write_text(report, encoding="utf-8")
    print(f"[smoke {idx}] research={rec['research_seconds']}s total={rec['total_seconds']}s "
          f"记忆进上下文={len(mem_docs)} 报告={len(report)}字 召回={calls}")
    return rec


async def main():
    # 支持按条运行：命令行参数 = 查询序号（1 或 2），不传 = 两条都跑
    only = None
    if len(sys.argv) > 1 and sys.argv[1].strip().isdigit():
        only = int(sys.argv[1])
    out_path = OUT / "smoke_result.json"
    results = json.loads(out_path.read_text(encoding="utf-8"))["queries"] if out_path.exists() else []
    for idx, q in enumerate(QUERIES, 1):
        if only is not None and idx != only:
            continue
        try:
            rec = await run_one(idx, q)
        except Exception as exc:
            rec = {"query": q, "crash": f"{type(exc).__name__}: {str(exc)[:300]}"}
            print(f"[smoke {idx}] CRASH: {type(exc).__name__}: {str(exc)[:200]}")
        results = [r for r in results if r.get("query") != q]
        results.append(rec)
        out_path.write_text(
            json.dumps({"queries": results}, ensure_ascii=False, indent=1), encoding="utf-8")
        # 冒烟收尾清理（用户指令：容器/组件用完即关；同理冒烟写入的运行摘要记忆用完即清）：
        # 产品研究结束会往库写一条情景记忆，多次冒烟会累积、且会挤占召回——
        # 按 payload.memory_id 清理"Qdrant 有而精选 SQLite 无"的残留
        try:
            import sqlite3
            from qdrant_client import QdrantClient
            _c = QdrantClient(url="http://127.0.0.1:6333")
            _db_uri = "file:" + str(
                ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded3/mem_v3_expanded3.sqlite3"
            ).replace("\\", "/") + "?mode=ro"
            _sqlite_ids = {
                r[0]
                for r in sqlite3.connect(_db_uri, uri=True).execute(
                    "SELECT id FROM episodic_memories"
                )
            }
            _orphans, _offset = [], None
            while True:
                _pts, _offset = _c.scroll(collection_name="gptr_memory_eval_v4_expanded3",
                                          limit=128, offset=_offset, with_payload=True, with_vectors=False)
                for _p in _pts:
                    if _p.payload.get("memory_id") not in _sqlite_ids:
                        _orphans.append(_p.id)
                if _offset is None:
                    break
            if _orphans:
                _c.delete(collection_name="gptr_memory_eval_v4_expanded3", points_selector=_orphans)
                print(f"[cleanup] 已清理 {len(_orphans)} 条冒烟写入的运行摘要记忆")
        except Exception as _exc:
            print(f"[cleanup] 清理失败（不影响冒烟结果，需手动清）: {_exc}")
    print("saved -> outputs/评测资产/长期情景记忆/v4/smoke_expanded3/smoke_result.json")


if __name__ == "__main__":
    asyncio.run(main())
