# -*- coding: utf-8 -*-
"""plan/34 Stage A：用已生成的两条真摘要建库，跑 2 条新面向追问 + 2 条无关对照。"""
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

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())
os.environ["FAST_LLM"] = os.environ["SMART_LLM"] = os.environ["STRATEGIC_LLM"] = "openai:glm-5.3-flash"
os.environ["OPENAI_BASE_URL"] = "https://ark.cn-beijing.volces.com/api/coding/v3"
os.environ["OPENAI_API_KEY"] = os.environ.get("ARK_API_KEY", "")
os.environ["LLM_KWARGS"] = "{}"
os.environ["MEMORY_ENABLED"] = "true"
os.environ["MEMORY_COLLECTION"] = "gptr_write_ab_fixed_20261120"
os.environ["MEMORY_SCOPE"] = "write-ab"
os.environ["EMBEDDING"] = "ollama:bge-m3"

from gpt_researcher.agent import GPTResearcher  # noqa: E402
from gpt_researcher.memory.episodic_memory import RunSnapshot  # noqa: E402

OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/write_summary_ab_2026-11-20"
COLL = "gptr_write_ab_fixed_20261120"
REPORT_DIR = ROOT / "outputs/评测资产/长期情景记忆/v4/prod_shadow_2026-11-19"
TASKS = {
    "imo": {
        "query": "2025 年国际海事组织（IMO）航运脱碳规则有哪些新进展？",
        "report": REPORT_DIR / "write_1.md",
        "sources": ["http://www.cctp.org.cn/guojiwenjian/3716.html",
                    "https://www.imo.org/zh/mediacentre/pressbriefings/pages/imo-approves-netzero-regulations.aspx"],
        "run_id": "abfixedimo001",
    },
    "fukushima": {
        "query": "日本福岛核污染水排海 2025 年的监测与周边国家反应如何？",
        "report": REPORT_DIR / "write_2.md",
        "sources": ["https://news.un.org/zh/story/2025/08/1140492",
                    "http://www.news.cn/20250123/31ab954c436f4be9855de6c613d21912/c.html"],
        "run_id": "abfixedfukushima001",
    },
}
QUERIES = [
    ("imo_fuel", "IMO 2025 航运脱碳新规对船东的燃料成本有什么影响？", "imo"),
    ("fukushima_dispute", "日本核污染水排海监测 2025 年有哪些争议？", "fukushima"),
    ("control_platinum", "2025 年全球铂金价格走势如何？", None),
    ("control_turing", "2025 年图灵奖颁给了谁？", None),
]


def reset_collection():
    import httpx
    c = httpx.Client(trust_env=False, timeout=20)
    c.delete(f"http://127.0.0.1:6333/collections/{COLL}")
    r = c.put(f"http://127.0.0.1:6333/collections/{COLL}",
              json={"vectors": {"size": 1024, "distance": "Cosine"}})
    r.raise_for_status()


async def main():
    gens = json.loads((OUT / "summary_fix.json").read_text(encoding="utf-8"))["tasks"]
    by_key = {g["key"]: g for g in gens}
    summaries = {k: by_key[k]["summary"] for k in TASKS if by_key.get(k, {}).get("summary")}
    print("summaries_loaded", {k: len(v) for k, v in summaries.items()}, flush=True)
    if set(summaries) != set(TASKS):
        print("MISSING_SUMMARY_STOP", flush=True)
        return

    reset_collection()
    researcher = GPTResearcher(query=TASKS["imo"]["query"], report_type="research_report")
    mgr = researcher.episodic_memory
    targets = {}
    for key, task in TASKS.items():
        async def fake(snapshot, _s=summaries[key]):
            return _s
        mgr.summarize = fake
        snap = RunSnapshot(run_id=task["run_id"], query=task["query"], sub_queries=[],
                           context_text=task["report"].read_text(encoding="utf-8"),
                           source_urls=task["sources"],
                           report_type="research_report", report_source="web")
        wr = await mgr.write_run(snap)
        targets[key] = wr.memory_id
        print("write", key, wr.status, wr.memory_id, flush=True)

    results = []
    for tag, query, target_key in QUERIES:
        events = []
        orig_trace = mgr._trace

        def trace(name, payload, _events=events):
            if len(_events) < 200:
                _events.append({"event": name, "data": payload})
            return orig_trace(name, payload)

        mgr._trace = trace
        t = time.perf_counter()
        try:
            res = await mgr.recall(query)
            delivered = [str(x) for x in (res.memory_ids or [])]
            target_id = targets.get(target_key) if target_key else None
            results.append({"tag": tag, "query": query, "target_key": target_key,
                            "target_id": target_id,
                            "seconds": round(time.perf_counter() - t, 1),
                            "delivered": len(res.documents),
                            "memory_ids": delivered,
                            "target_hit": bool(target_id and target_id in delivered),
                            "events": events})
        except Exception as exc:
            results.append({"tag": tag, "query": query, "target_key": target_key,
                            "seconds": round(time.perf_counter() - t, 1),
                            "crash": f"{type(exc).__name__}: {str(exc)[:200]}",
                            "events": events})
        mgr._trace = orig_trace
        r = results[-1]
        print("recall", tag, "delivered", r.get("delivered"), "target_hit",
              r.get("target_hit"), "sec", r["seconds"], "crash", r.get("crash"), flush=True)

    out = {"collection": COLL, "summaries": gens, "targets": targets,
           "queries": results,
           "coffee_summary_error": by_key.get("coffee", {}).get("error")}
    (OUT / "stage_a_result.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("saved", OUT / "stage_a_result.json", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
