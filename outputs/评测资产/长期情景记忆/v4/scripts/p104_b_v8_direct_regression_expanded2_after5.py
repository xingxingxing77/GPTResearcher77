# -*- coding: utf-8 -*-
"""plan/38 Part B 判据 2：5 条补卡并入 expanded2（243 点）后的 160 直接块全量回归。只召回，不生成答案。

与 p92_b/p102_a 同口径（产品默认、scope mem-v3、freeze_usage）；对比基线=v8_direct_regression_expanded2.json（238 点、旧时限）。
新增停止条件：429 立即停；连续 5 条报错停（保留现场，支持断点续跑）。
"""
import asyncio
import io
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

import httpx

from gpt_researcher.memory.episodic_memory import EpisodicMemoryManager
from gpt_researcher.memory.gate_llm import make_anthropic_gate_call
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore
from gpt_researcher.memory.rerank_client import RerankClient

W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
OUT = W / "v8_direct_regression_expanded2_after5.json"
COLL = "gptr_memory_eval_v4_expanded2"
v8 = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]
ITEMS = [q for q in v8 if q.get("label") in ("direct_single", "direct_double")]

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


async def main():
    events = []
    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name=COLL,
                                  url=os.environ.get("MEMORY_QDRANT_URL", "http://127.0.0.1:6333"), vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True,
        trace_sink=lambda e, p: events.append({"event": e, **p}), freeze_usage=True,
    )
    done = {}
    if OUT.exists():
        done = json.loads(OUT.read_text(encoding="utf-8")).get("results", {})
    print(f"resume {len(done)}/{len(ITEMS)}", flush=True)
    consecutive = 0
    aborted = None
    for i, q in enumerate(ITEMS, 1):
        if q["id"] in done:
            continue
        events.clear()
        try:
            rec = await manager.recall(q["q"])
            delivered = [d[:8] for d in (rec.memory_ids or [])]
            year_gate_drops = sum(1 for r, _m in (rec.dropped or []) if r == "year_gate")
            err = ""
            consecutive = 0
        except Exception as exc:
            delivered = []
            year_gate_drops = 0
            err = f"{type(exc).__name__}: {str(exc)[:200]}"
            consecutive += 1
            print(f"[{i}/{len(ITEMS)}] {q['id']} ERROR {err}", flush=True)
            if "429" in err:
                aborted = f"429 at {q['id']}"
                break
            if consecutive >= 5:
                aborted = f"5 consecutive errors at {q['id']}"
                break
            continue
        evidence = [e[:8] for e in (q.get("evidence") or [])]
        done[q["id"]] = {
            "id": q["id"], "label": q["label"], "q": q["q"],
            "evidence": evidence, "delivered": delivered,
            "empty": not delivered,
            "year_gate_drops": year_gate_drops,
            "evidence_hit": bool(set(evidence) & set(delivered)),
            "double_complete": (set(evidence) <= set(delivered)) if q["label"] == "direct_double" else None,
            "error": err,
            "events": [e.get("event") for e in events],
        }
        OUT.write_text(json.dumps({"results": done}, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"[{i}/{len(ITEMS)}] {q['id']} {q['label']} delivered={len(delivered)} "
              f"hit={done[q['id']]['evidence_hit']} yg={year_gate_drops}", flush=True)
    # plan/39 Part C：memory.error 行自动补跑一次（重排器瞬时故障不污染读数）
    err_ids = [rid for rid, r in done.items() if "memory.error" in r.get("events", [])]
    if err_ids:
        print(f"auto-retry memory.error rows: {err_ids}", flush=True)
        for rid in err_ids:
            q = next(x for x in ITEMS if x["id"] == rid)
            events.clear()
            try:
                rec = await manager.recall(q["q"])
                delivered = [d[:8] for d in (rec.memory_ids or [])]
                year_gate_drops = sum(1 for r2, _m in (rec.dropped or []) if r2 == "year_gate")
                err = ""
            except Exception as exc:
                delivered = []
                year_gate_drops = 0
                err = f"{type(exc).__name__}: {str(exc)[:200]}"
            evidence = [e[:8] for e in (q.get("evidence") or [])]
            done[rid] = {
                "id": rid, "label": q["label"], "q": q["q"],
                "evidence": evidence, "delivered": delivered,
                "empty": not delivered,
                "year_gate_drops": year_gate_drops,
                "evidence_hit": bool(set(evidence) & set(delivered)),
                "double_complete": (set(evidence) <= set(delivered)) if q["label"] == "direct_double" else None,
                "error": err,
                "auto_retry": True,
                "first_attempt_events": done[rid]["events"],
                "events": [e.get("event") for e in events],
            }
            OUT.write_text(json.dumps({"results": done}, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"retry {rid} delivered={len(delivered)} hit={done[rid]['evidence_hit']} err={err}", flush=True)

    rows = list(done.values())
    summary = {"collection": COLL, "n_total": len(ITEMS), "n_ran": len(rows), "aborted": aborted}
    for label in ("direct_single", "direct_double"):
        sub = [r for r in rows if r["label"] == label]
        summary[label] = {
            "n": len(sub), "empty": sum(1 for r in sub if r["empty"]),
            "evidence_hit": sum(1 for r in sub if r["evidence_hit"]),
            "double_complete": sum(1 for r in sub if r["double_complete"]),
            "year_gate_drops_total": sum(r["year_gate_drops"] for r in sub),
            "errors": [r["id"] for r in sub if r["error"]],
        }
    OUT.write_text(json.dumps({"results": done, "summary": summary}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print("SUMMARY", json.dumps(summary, ensure_ascii=False), flush=True)


asyncio.run(main())
