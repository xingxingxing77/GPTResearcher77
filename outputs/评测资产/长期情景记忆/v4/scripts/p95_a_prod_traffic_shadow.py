# -*- coding: utf-8 -*-
"""plan/33：生产影子流量批次（AI 生成查询，跑真实产品链）。

用法：
    python p95_a_prod_traffic_shadow.py --part A --ids 1,2,3,9

环境：主库 expanded2 / scope mem-v3 / ollama:bge-m3；ARK glm-5.3-flash；
产品默认门槛 2.8、判定池 12、双事实覆盖、组合核验、fail-closed 90 秒。
"""
import argparse
import asyncio
import io
import json
import os
import sqlite3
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
# plan/25 修订 1：真实冒烟全部走云端 glm-5.3-flash。STRATEGIC 用于研究规划，
# 不覆盖会回落到 .env 的本地 7B；3 路并发时 3 个本地模型实例会把显存打爆（2026-11-19 实测）。
os.environ["FAST_LLM"] = "openai:glm-5.3-flash"
os.environ["SMART_LLM"] = "openai:glm-5.3-flash"
os.environ["STRATEGIC_LLM"] = "openai:glm-5.3-flash"
os.environ["OPENAI_BASE_URL"] = "https://ark.cn-beijing.volces.com/api/coding/v3"
if os.environ.get("ARK_API_KEY"):
    os.environ["OPENAI_API_KEY"] = os.environ["ARK_API_KEY"]
os.environ["LLM_KWARGS"] = "{}"
os.environ["MEMORY_ENABLED"] = "true"
os.environ["MEMORY_COLLECTION"] = "gptr_memory_eval_v4_expanded2"
os.environ["MEMORY_SCOPE"] = "mem-v3"
os.environ["EMBEDDING"] = "ollama:bge-m3"

from gpt_researcher.agent import GPTResearcher  # noqa: E402
from gpt_researcher.memory import episodic_memory as _episodic  # noqa: E402

_episodic.LLM_GATE_TIMEOUT_SECONDS = 90
from gpt_researcher.context.context_model import Origin  # noqa: E402

COLLECTION = "gptr_memory_eval_v4_expanded2"
SQLITE = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/prod_traffic_2026-11-19"
OUT.mkdir(parents=True, exist_ok=True)

# plan/33 修订 1（跑前）：库内题按 expanded2 实际覆盖重选；原购置税/反补贴/
# Robotaxi/BM25/知情同意主题只在 expanded3，主库无记忆。
QUERIES = [
    {"id": 1, "cls": "in", "topic": "美国出口管制",
     "query": "美国 2024 年 12 月对华半导体出口管制新规限制了什么？对先进制程和 HBM 影响多大？"},
    {"id": 2, "cls": "in", "topic": "欧盟 CBAM",
     "query": "欧盟 CBAM 实施进展如何？2025 年有哪些新变化，对出口企业成本影响多大？"},
    {"id": 3, "cls": "in", "topic": "核电核准",
     "query": "中国 2022、2023、2024 年分别核准了多少台核电机组？COP28 核电三倍承诺是什么？"},
    {"id": 4, "cls": "in", "topic": "电动汽车销量",
     "query": "2025 年全球电动汽车销量排名如何？比亚迪和特斯拉的市占率各是多少？"},
    {"id": 5, "cls": "in", "topic": "风光与可再生能源",
     "query": "2025 年中国风电光伏新增装机多少？可再生能源发电量占比和消纳情况如何？"},
    {"id": 6, "cls": "in", "topic": "GDPR 域外",
     "query": "GDPR 域外适用怎么界定？中国数据出境规则和 GDPR 有哪些主要差异？"},
    {"id": 7, "cls": "in", "topic": "量子计算",
     "query": "2025 年量子计算在纠错和量子优势方面有哪些进展？对现有密码学有什么影响？"},
    {"id": 8, "cls": "in", "topic": "稳定币监管",
     "query": "2025 年主要经济体的稳定币监管框架有哪些进展？对储备和发行人有什么要求？"},
    {"id": 9, "cls": "out", "topic": "咖啡价格",
     "query": "2025 年全球咖啡价格为什么上涨？主要产区天气和库存情况如何？"},
    {"id": 10, "cls": "out", "topic": "日本央行加息",
     "query": "日本央行 2025 年的加息路径对日元汇率有什么影响？"},
    {"id": 11, "cls": "out", "topic": "图灵奖",
     "query": "2025 年图灵奖颁给了谁？获奖成果是什么？"},
    {"id": 12, "cls": "out", "topic": "铂金价格",
     "query": "2025 年全球铂金价格走势如何？主要驱动因素是什么？"},
]


def library_prefixes() -> set[str]:
    con = sqlite3.connect(f"file:{SQLITE.as_posix()}?mode=ro", uri=True)
    try:
        return {str(r[0])[:8] for r in con.execute("select id from episodic_memories")}
    finally:
        con.close()


def qcount() -> int:
    import httpx
    with httpx.Client(trust_env=False, timeout=10) as c:
        r = c.get(f"http://127.0.0.1:6333/collections/{COLLECTION}")
        r.raise_for_status()
        return int(r.json()["result"]["points_count"])


def _slim(payload: dict) -> dict:
    small = {}
    for k, v in (payload or {}).items():
        if isinstance(v, str) and len(v) > 200:
            small[k] = v[:200]
        elif isinstance(v, (list, tuple)):
            small[k] = [str(x)[:120] for x in list(v)[:12]]
        else:
            small[k] = v
    return small


async def run_one(item: dict, lib_prefixes: set[str]) -> dict:
    started = time.perf_counter()
    rec = {**item}
    calls: list[dict] = []
    events: list[dict] = []
    try:
        researcher = GPTResearcher(query=item["query"], report_type="research_report")
        if researcher.episodic_memory is not None:
            mgr = researcher.episodic_memory
            orig_recall = mgr.recall

            async def timed(q, _orig=orig_recall):
                t0 = time.perf_counter()
                try:
                    res = await _orig(q)
                except Exception as exc:
                    calls.append({"query": q, "seconds": round(time.perf_counter() - t0, 1),
                                  "crash": f"{type(exc).__name__}: {str(exc)[:200]}"})
                    raise
                ids = [str(x) for x in (res.memory_ids or [])]
                docs = []
                for d in res.documents:
                    docs.append({
                        "title": getattr(d, "title", ""),
                        "url": getattr(d, "url", ""),
                        "content": str(getattr(d, "content", ""))[:2000],
                    })
                calls.append({
                    "query": q,
                    "seconds": round(time.perf_counter() - t0, 1),
                    "delivered": len(res.documents),
                    "memory_ids": [i[:8] for i in ids],
                    "library_hits": [i[:8] for i in ids if i[:8] in lib_prefixes],
                    "shadow_hits": [i[:8] for i in ids if i[:8] not in lib_prefixes],
                    "docs": docs,
                })
                return res

            mgr.recall = timed
            orig_trace = mgr._trace

            def trace(name, payload):
                if len(events) < 300:
                    try:
                        events.append({"event": name, "data": _slim(payload)})
                    except Exception:
                        pass
                return orig_trace(name, payload)

            mgr._trace = trace

        q_before = qcount()
        await researcher.conduct_research()
        research_seconds = time.perf_counter() - started
        report = await researcher.write_report()
        q_after = qcount()

        mem_docs = []
        try:
            for doc in getattr(researcher.research_conductor, "_memory_docs", []) or []:
                mem_docs.append({"title": getattr(doc, "title", ""),
                                 "url": getattr(doc, "url", ""),
                                 "content_head": str(getattr(doc, "content", ""))[:120]})
        except Exception as exc:
            mem_docs = [{"error": f"conductor 遍历失败: {exc}"}]
        try:
            ctx_mem = sum(1 for s in researcher.research_context.sources
                          if s.origin == Origin.MEMORY)
        except Exception:
            ctx_mem = -1

        rec.update({
            "q_before": q_before,
            "q_after": q_after,
            "research_seconds": round(research_seconds, 1),
            "total_seconds": round(time.perf_counter() - started, 1),
            "memory_docs_in_context": len(mem_docs),
            "context_memory_entries": ctx_mem,
            "memory_docs": mem_docs,
            "recall_calls": calls,
            "recall_events": events,
            "report_chars": len(report),
            "report_head": report[:300],
        })
        (OUT / f"report_{item['id']:02d}.md").write_text(report, encoding="utf-8")
    except Exception as exc:
        rec["crash"] = f"{type(exc).__name__}: {str(exc)[:300]}"
        rec["recall_calls"] = calls
        rec["recall_events"] = events
    rec["elapsed_seconds"] = round(time.perf_counter() - started, 1)
    print(json.dumps({
        "id": item["id"], "cls": item["cls"], "crash": rec.get("crash"),
        "recall": calls, "mem_docs": rec.get("memory_docs_in_context"),
        "ctx_mem": rec.get("context_memory_entries"),
        "research_s": rec.get("research_seconds"), "total_s": rec.get("total_seconds"),
        "report_chars": rec.get("report_chars"),
    }, ensure_ascii=False), flush=True)
    return rec


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", required=True)
    ap.add_argument("--ids", required=True, help="逗号分隔的查询 id，如 1,2,3,9")
    ap.add_argument("--outdir", default=None, help="可选：独立输出目录（串行诊断用）")
    args = ap.parse_args()
    if args.outdir:
        global OUT
        OUT = ROOT / args.outdir
        OUT.mkdir(parents=True, exist_ok=True)

    want = [int(x) for x in args.ids.split(",") if x.strip()]
    chosen = [q for q in QUERIES if q["id"] in want]
    missing = sorted(set(want) - {q["id"] for q in chosen})
    if missing:
        raise SystemExit(f"未知查询 id: {missing}")

    lib = library_prefixes()
    part_path = OUT / f"part_{args.part}.json"
    existing = json.loads(part_path.read_text(encoding="utf-8"))["queries"] if part_path.exists() else []
    done = {r["id"] for r in existing
            if not r.get("crash") and int(r.get("report_chars") or 0) > 0}
    print(f"[part {args.part}] ids={want} library_prefixes={len(lib)} done={sorted(done)}",
          flush=True)

    for item in chosen:
        if item["id"] in done:
            print(f"[part {args.part}] id={item['id']} 已完成，跳过", flush=True)
            continue
        try:
            rec = await run_one(item, lib)
        except Exception as exc:
            rec = {**item, "crash": f"{type(exc).__name__}: {str(exc)[:300]}"}
            print(f"[part {args.part}] id={item['id']} CRASH {rec['crash']}", flush=True)
        existing = [r for r in existing if r.get("id") != item["id"]]
        existing.append(rec)
        part_path.write_text(json.dumps(
            {"part": args.part, "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
             "queries": existing}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[part {args.part}] DONE -> {part_path}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
