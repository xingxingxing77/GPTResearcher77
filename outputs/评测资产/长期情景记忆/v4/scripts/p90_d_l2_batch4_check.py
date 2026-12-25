# -*- coding: utf-8 -*-
"""batch4 护栏：H27/H28 全链，确认新 CBAM 记忆不会被误交付。"""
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

OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/expanded3_batch4_l2_check.json"
hard = {q["id"]: q for q in json.loads((ROOT / "outputs/评测资产/长期情景记忆/v4/hard_questions/难题目-2026-11-16.json").read_text(encoding="utf-8"))["queries"]}
ITEMS = [{"id": "H27", "q": hard["H27"]["q"]}, {"id": "H28", "q": hard["H28"]["q"]}]
NEW_IDS = {"a3527443", "a8b4fab3", "ced8add4"}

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
    rows = {}
    for item in ITEMS:
        events.clear()
        rec = await manager.recall(item["q"])
        delivered = [d[:8] for d in (rec.memory_ids or [])]
        rows[item["id"]] = {"q": item["q"], "delivered": delivered,
                            "newmem_delivered": [d for d in delivered if d in NEW_IDS],
                            "events": [e.get("event") for e in events]}
        print(item["id"], delivered, rows[item["id"]]["events"], flush=True)
    OUT.write_text(json.dumps({"results": rows}, ensure_ascii=False, indent=1), encoding="utf-8")


asyncio.run(main())
