# -*- coding: utf-8 -*-
"""plan/36：长期记忆价值 A/B。

用法：
  python p100_a_lm_value.py --pair 1 --role A
  python p100_a_lm_value.py --pair 1 --role B --arm on|off

A：真实研究，产品正常写记忆到 gptr_lm_value_pairN / scope lm-value。
B：新任务；on 读同一集合，off 关闭 MEMORY_ENABLED；同一查询/模型/联网。
"""
import argparse
import asyncio
import io
import json
import os
import sys
import time
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--pair", type=int, required=True, choices=[1, 2, 3])
ap.add_argument("--role", required=True, choices=["A", "B"])
ap.add_argument("--arm", default="on", choices=["on", "off"])
args = ap.parse_args()

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())
os.environ["FAST_LLM"] = os.environ["SMART_LLM"] = os.environ["STRATEGIC_LLM"] = "openai:glm-5.3-flash"
os.environ["OPENAI_BASE_URL"] = "https://ark.cn-beijing.volces.com/api/coding/v3"
os.environ["OPENAI_API_KEY"] = os.environ.get("ARK_API_KEY", "")
os.environ["LLM_KWARGS"] = "{}"
os.environ["EMBEDDING"] = "ollama:bge-m3"
os.environ["MEMORY_COLLECTION"] = f"gptr_lm_value_pair{args.pair}"
os.environ["MEMORY_SCOPE"] = "lm-value"
memory_on = args.role == "A" or (args.role == "B" and args.arm == "on")
os.environ["MEMORY_ENABLED"] = "true" if memory_on else "false"

from gpt_researcher.agent import GPTResearcher  # noqa: E402
from gpt_researcher.context.context_model import Origin  # noqa: E402

OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/lm_value_2026-11-20"
OUT.mkdir(parents=True, exist_ok=True)
COLL = os.environ["MEMORY_COLLECTION"]
QDRANT = "http://127.0.0.1:6333"

A_QUERIES = {
    1: "2026 年日本央行加息路径、政策利率与日本国债收益率控制的最新变化",
    2: "2026 年全球咖啡主产区天气、库存与价格的最新情况",
    3: "2026 年全球白银价格、供需与光伏需求的最新情况",
}
B_QUERIES = {
    1: "上次报告里日本央行的政策利率、通胀假设和时间表分别是什么？基于这些数字，判断 2026 年四季度日元兑美元的可能区间，并给一家中国出口企业 3 个月和 6 个月的对冲比例建议。",
    2: "上次报告里全球咖啡的库存、价格和主产区天气数据是什么？基于这些数字，给一家连锁咖啡店做 2027 年一季度采购与定价建议。",
    3: "上次报告里白银价格、供需和光伏装机数据是什么？基于这些数字，给一家光伏组件厂做 2027 年白银采购与套期保值建议。",
}


def reset_collection():
    import httpx
    with httpx.Client(trust_env=False, timeout=20) as c:
        c.delete(f"{QDRANT}/collections/{COLL}")
        r = c.put(f"{QDRANT}/collections/{COLL}",
                  json={"vectors": {"size": 1024, "distance": "Cosine"}})
        r.raise_for_status()


def ensure_collection():
    import httpx
    with httpx.Client(trust_env=False, timeout=20) as c:
        r = c.get(f"{QDRANT}/collections/{COLL}")
        if r.status_code == 404:
            raise RuntimeError(f"A 记忆集合不存在：{COLL}；先跑 --role A")


def fetch_points():
    import httpx
    with httpx.Client(trust_env=False, timeout=20) as c:
        r = c.post(f"{QDRANT}/collections/{COLL}/points/scroll",
                   json={"limit": 50, "with_payload": True, "with_vector": False})
        r.raise_for_status()
        return r.json()["result"]["points"]


async def main():
    query = (A_QUERIES if args.role == "A" else B_QUERIES)[args.pair]
    tag = f"pair{args.pair}_{args.role}_{args.arm}" if args.role == "B" else f"pair{args.pair}_A"
    if args.role == "A":
        reset_collection()
    else:
        ensure_collection()
    started = time.perf_counter()
    rec = {"pair": args.pair, "role": args.role, "arm": args.arm if args.role == "B" else None,
           "query": query, "collection": COLL, "memory_enabled": os.environ["MEMORY_ENABLED"]}
    calls = []
    try:
        researcher = GPTResearcher(query=query, report_type="research_report")
        if args.role == "B" and researcher.episodic_memory is not None:
            orig = researcher.episodic_memory.recall

            async def timed(q, _orig=orig):
                t0 = time.perf_counter()
                res = await _orig(q)
                calls.append({"query": q, "seconds": round(time.perf_counter() - t0, 1),
                              "delivered": len(res.documents),
                              "memory_ids": [str(x)[:8] for x in (res.memory_ids or [])]})
                return res
            researcher.episodic_memory.recall = timed
        await researcher.conduct_research()
        research_done = time.perf_counter()
        report = await researcher.write_report()
        total_done = time.perf_counter()
        mem_docs = getattr(researcher.research_conductor, "_memory_docs", []) or []
        try:
            ctx_mem = sum(1 for s in researcher.research_context.sources if s.origin == Origin.MEMORY)
        except Exception:
            ctx_mem = -1
        rec.update({
            "research_seconds": round(research_done - started, 1),
            "total_seconds": round(total_done - started, 1),
            "report_chars": len(report),
            "memory_docs_in_context": len(mem_docs),
            "context_memory_entries": ctx_mem,
            "recall_calls": calls,
            "report_path": str(OUT / f"{tag}_report.md"),
        })
        (OUT / f"{tag}_report.md").write_text(report, encoding="utf-8")
        if args.role == "A":
            points = fetch_points()
            rec["written_points"] = [{
                "point_id": str(p["id"]),
                "memory_id": p["payload"].get("memory_id"),
                "summary": p["payload"].get("summary"),
                "summary_len": len(str(p["payload"].get("summary") or "")),
                "source_urls": p["payload"].get("source_urls"),
                "created_at": p["payload"].get("created_at"),
                "fallback_like": str(p["payload"].get("summary") or "").startswith(query[:10])
                                 and ("来源：" in str(p["payload"].get("summary") or "")[:300]
                                      or "内容：" in str(p["payload"].get("summary") or "")[:300]),
            } for p in points]
        rec["ok"] = True
    except Exception as exc:
        rec["ok"] = False
        rec["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    rec["elapsed_seconds"] = round(time.perf_counter() - started, 1)
    (OUT / f"{tag}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: rec.get(k) for k in
                      ("pair", "role", "arm", "ok", "research_seconds", "total_seconds",
                       "report_chars", "memory_docs_in_context", "context_memory_entries",
                       "recall_calls", "written_points", "error")},
                     ensure_ascii=False), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
