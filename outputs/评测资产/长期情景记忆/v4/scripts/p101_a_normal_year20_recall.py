# -*- coding: utf-8 -*-
"""普通年份 20 条直接题抽检（plan/37 年份门例外的回归验证）。

目的：验证 2026-11-20 加的"先引用例外"（_looks_prior_reference）没有把
普通带年份的查询误放行——20 条带年份、不含任何例外短语的直接题，
年份门必须照常生效。

口径（交接卡 §6）：
- 题源 frozen_set_v8.json 的直接题（direct_single 取 10 条 + direct_double 取 10 条），
  按编号排序取前 10 条"带年份且不含例外短语"的；
- expanded2（gptr_memory_eval_v4_expanded2，238 条主库）；
- 只召回不生成答案、不写库（freeze_usage=True）；
- 记录 delivered、year_gate 丢卡、耗时；
- 附加核对：已交付记忆与查询年份必须全部有交集（或记忆本身无年份），
  否则记 gate_missed（不该发生）。
停止条件：出现 429 立即停；连续 3 条报错停，保留现场。
"""
import asyncio
import io
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

import httpx

from gpt_researcher.memory.episodic_memory import (
    EpisodicMemoryManager,
    _extract_years,
    _looks_prior_reference,
    _year_conflict,
)
from gpt_researcher.memory.gate_llm import make_anthropic_gate_call
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore
from gpt_researcher.memory.rerank_client import RerankClient

W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
OUT = W / "normal_year20_recall_expanded2.json"
COLL = "gptr_memory_eval_v4_expanded2"
QDRANT = os.environ.get("MEMORY_QDRANT_URL", "http://127.0.0.1:6333")
QKEY = os.environ.get("QDRANT_API_KEY") or None
N_PER_LABEL = 10
# 代码里例外短语全集（episodic.py _looks_prior_reference）；比交接卡列的 4 个更严
EXCEPTION_PHRASES = ("上次", "上一份", "之前", "此前", "历史报告", "沿用上次")
YEAR_RE = re.compile(r"(?:19|20)\d{2}")

v8 = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]
direct = [q for q in v8 if q.get("label") in ("direct_single", "direct_double")]
pick = {}
for label in ("direct_single", "direct_double"):
    cand = sorted(
        (q for q in direct if q["label"] == label
         and YEAR_RE.search(q["q"])
         and not any(p in q["q"] for p in EXCEPTION_PHRASES)),
        key=lambda q: q["id"],
    )
    print(f"candidates {label}: {len(cand)} with-year no-exception", flush=True)
    pick[label] = cand[:N_PER_LABEL]
ITEMS = pick["direct_single"] + pick["direct_double"]
assert len(ITEMS) == 2 * N_PER_LABEL, f"选题不足：{len(ITEMS)}"

# 核心前置断言：这 20 条不允许触发先引用例外
for q in ITEMS:
    assert not _looks_prior_reference(q["q"]), f"例外短语漏筛：{q['id']} {q['q']}"
    assert YEAR_RE.search(q["q"]), f"无年份：{q['id']}"
print("assert ok: 20 条均带年份、均不含例外短语、_looks_prior_reference 全 False", flush=True)

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

GATE_CFG = SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={})
gate_call = make_anthropic_gate_call(model="glm-5.3-flash")


class OllamaEmbeddings:
    def embed_query(self, text):
        with httpx.Client(trust_env=False, timeout=60.0) as c:
            r = c.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3-cpu", "input": text})
            r.raise_for_status()
            return r.json()["embeddings"][0]


def load_all_payloads() -> dict[str, dict]:
    """一次性拉全库 238 条的 query+summary，用于交付后年份复核（只读）。"""
    out: dict[str, dict] = {}
    with httpx.Client(trust_env=False, timeout=30) as c:
        offset = None
        while True:
            body = {"limit": 100, "with_payload": True}
            if offset is not None:
                body["offset"] = offset
            r = c.post(f"{QDRANT}/collections/{COLL}/points/scroll", json=body, headers=({"api-key": QKEY} if QKEY else {}))
            r.raise_for_status()
            res = r.json()["result"]
            for p in res["points"]:
                pl = p.get("payload") or {}
                out[pl.get("memory_id") or p["id"]] = {
                    "query": pl.get("query") or "",
                    "summary": pl.get("summary") or "",
                }
            nxt = res.get("next_page_offset")
            if nxt is None:
                break
            offset = nxt
    return out


async def main():
    events: list[dict] = []
    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name=COLL, url=QDRANT, vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True,
        trace_sink=lambda e, p: events.append({"event": e, **p}), freeze_usage=True,
    )
    library = load_all_payloads()
    print(f"library payloads loaded: {len(library)}", flush=True)

    done: dict[str, dict] = {}
    if OUT.exists():
        done = json.loads(OUT.read_text(encoding="utf-8")).get("results", {})
    print(f"resume {len(done)}/{len(ITEMS)}", flush=True)
    consecutive_errors = 0
    aborted = None
    for i, q in enumerate(ITEMS, 1):
        if q["id"] in done:
            continue
        events.clear()
        query_years = _extract_years(q["q"])
        t0 = time.perf_counter()
        try:
            rec = await manager.recall(q["q"])
            seconds = round(time.perf_counter() - t0, 1)
            delivered = [str(x) for x in (rec.memory_ids or [])]
            dropped = [{"reason": reason, "memory_id": mid}
                       for reason, mid in (rec.dropped or [])]
            # 交付复核：每条已交付记忆重算年份冲突，应全为 0
            conflicts = []
            for mid in delivered:
                pl = library.get(mid)
                if pl is None:
                    conflicts.append({"memory_id": mid, "note": "payload_missing"})
                    continue
                record_years = _extract_years(f"{pl['query']} {pl['summary']}")
                if _year_conflict(query_years, SimpleNamespace(query=pl["query"], summary=pl["summary"])):
                    conflicts.append({
                        "memory_id": mid,
                        "memory_years": sorted(record_years),
                        "query_years": sorted(query_years),
                    })
            done[q["id"]] = {
                "id": q["id"], "label": q["label"], "q": q["q"],
                "query_years": sorted(query_years),
                "delivered": [d[:8] for d in delivered],
                "delivered_n": len(delivered),
                "year_gate_drops": [d for d in dropped if d["reason"] == "year_gate"],
                "drop_reasons": {r: sum(1 for d in dropped if d["reason"] == r)
                                 for r in {d["reason"] for d in dropped}},
                "delivered_year_conflicts": conflicts,
                "gate_missed": bool(conflicts),
                "seconds": seconds,
                "error": "",
                "events": [e.get("event") for e in events],
            }
            consecutive_errors = 0
        except Exception as exc:
            seconds = round(time.perf_counter() - t0, 1)
            err = f"{type(exc).__name__}: {str(exc)[:300]}"
            done[q["id"]] = {
                "id": q["id"], "label": q["label"], "q": q["q"],
                "query_years": sorted(query_years),
                "delivered": [], "delivered_n": 0,
                "year_gate_drops": [], "drop_reasons": {},
                "delivered_year_conflicts": [], "gate_missed": None,
                "seconds": seconds, "error": err,
                "events": [e.get("event") for e in events],
            }
            consecutive_errors += 1
            print(f"[{i}/{len(ITEMS)}] {q['id']} ERROR {err}", flush=True)
            if "429" in err:
                aborted = f"429 at {q['id']}"
                break
            if consecutive_errors >= 3:
                aborted = f"3 consecutive errors at {q['id']}"
                break
            continue
        row = done[q["id"]]
        print(f"[{i}/{len(ITEMS)}] {q['id']} {q['label']} delivered={row['delivered_n']} "
              f"year_gate_drop={len(row['year_gate_drops'])} sec={seconds} "
              f"err={row['error']}", flush=True)
        OUT.write_text(json.dumps({"results": done}, ensure_ascii=False, indent=1),
                       encoding="utf-8")

    rows = list(done.values())
    ok_rows = [r for r in rows if not r["error"]]
    secs = [r["seconds"] for r in ok_rows]
    summary = {
        "collection": COLL,
        "n_planned": len(ITEMS),
        "n_ran": len(ok_rows),
        "n_error": len(rows) - len(ok_rows),
        "aborted": aborted,
        "delivered_total": sum(r["delivered_n"] for r in ok_rows),
        "queries_delivered_0": sum(1 for r in ok_rows if r["delivered_n"] == 0),
        "queries_with_year_gate_drop": sum(1 for r in ok_rows if r["year_gate_drops"]),
        "year_gate_drops_total": sum(len(r["year_gate_drops"]) for r in ok_rows),
        "gate_missed_queries": [r["id"] for r in ok_rows if r["gate_missed"]],
        "drop_reason_counts": {
            r: sum(row["drop_reasons"].get(r, 0) for row in ok_rows)
            for r in {k for row in ok_rows for k in row["drop_reasons"]}
        },
        "seconds": {
            "total": round(sum(secs), 1),
            "median": statistics.median(secs) if secs else None,
            "max": max(secs) if secs else None,
        },
        "exception_phrase_leak": [
            r["id"] for r in ok_rows if _looks_prior_reference(r["q"])
        ],
    }
    OUT.write_text(json.dumps({"results": done, "summary": summary},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print("SUMMARY", json.dumps(summary, ensure_ascii=False), flush=True)


asyncio.run(main())
