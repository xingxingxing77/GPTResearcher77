# -*- coding: utf-8 -*-
"""第三阶段：对重排后新记忆进判定池的查询跑全链，检查是否真的交付。"""
import asyncio
import io
import json
import os
import re
import sys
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
OUT = W / "expanded3_newmem_fullchain_check.json"
NEW_IDS = {"e92921e7", "c6c44828", "229dd9af", "d2d1098c", "bc6ebf0b", "ae967cb5", "57cdd510", "eb8e1179"}
v8 = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]
hard = json.loads((ROOT / "outputs/评测资产/长期情景记忆/v4/hard_questions/难题目-2026-11-16.json").read_text(encoding="utf-8"))["queries"]
all_items = {q["id"]: {"id": q["id"], "q": q["q"]} for q in v8}
all_items.update({q["id"]: {"id": q["id"], "q": q["q"]} for q in hard})
rerank = json.loads((W / "expanded3_newmem_gate_check.json").read_text(encoding="utf-8"))
done = set(json.loads((W / "expanded3_regression.json").read_text(encoding="utf-8")).get("results", {}))
items = [all_items[h["id"]] for h in rerank["hits"] if h["id"] not in done]

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+)=(.*)$", line.strip())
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
    if not items:
        print("no remaining items", flush=True)
        return
    events = []
    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name="gptr_memory_eval_v4_expanded3",
                                  url="http://127.0.0.1:6333", vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True,
        trace_sink=lambda e, p: events.append({"event": e, **p}), freeze_usage=True,
    )
    results = {}
    for i, item in enumerate(items, 1):
        events.clear()
        rec = await manager.recall(item["q"])
        delivered = [d[:8] for d in (rec.memory_ids or [])]
        bad = [d for d in delivered if d in NEW_IDS]
        results[item["id"]] = {"id": item["id"], "q": item["q"], "delivered": delivered,
                               "empty": not delivered, "newmem_delivered": bad,
                               "events": [e.get("event") for e in events]}
        print(f"[{i}/{len(items)}] {item['id']} delivered={len(delivered)} newmem={bad}", flush=True)
        OUT.write_text(json.dumps({"results": results}, ensure_ascii=False, indent=1), encoding="utf-8")
    summary = {"n": len(results), "nonempty": sum(1 for r in results.values() if not r["empty"]),
               "newmem_delivered": [r["id"] for r in results.values() if r["newmem_delivered"]]}
    OUT.write_text(json.dumps({"results": results, "summary": summary}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("SUMMARY", json.dumps(summary, ensure_ascii=False), flush=True)


asyncio.run(main())
