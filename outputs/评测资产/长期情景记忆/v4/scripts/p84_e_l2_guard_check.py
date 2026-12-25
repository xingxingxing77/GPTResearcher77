# -*- coding: utf-8 -*-
"""plan/30 修订 2 复测：L2 四题 + fallback=True + fail_closed=True，必须 0/4。"""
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

OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/l2_guard_check.json"
hard = json.loads((ROOT / "outputs/评测资产/长期情景记忆/v4/hard_questions/难题目-2026-11-16.json").read_text(encoding="utf-8"))["queries"]
items = [q for q in hard if q["id"] in ("H27", "H28", "H29", "H30")]

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())


class OllamaEmbeddings:
    def embed_query(self, text):
        with httpx.Client(trust_env=False, timeout=60.0) as client:
            r = client.post("http://127.0.0.1:11434/api/embed",
                            json={"model": "bge-m3-cpu", "input": text})
            r.raise_for_status()
            return r.json()["embeddings"][0]


async def main() -> None:
    events = []
    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name="gptr_memory_eval_v4_expanded2",
                                  url="http://127.0.0.1:6333", vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True,
        llm_gate_call=make_anthropic_gate_call(model="glm-5.3-flash"),
        gate_cfg=SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={}),
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=True, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True,
        trace_sink=lambda e, p: events.append({"event": e, **p}), freeze_usage=True,
    )
    rows = {}
    for q in items:
        events.clear()
        rec = await manager.recall(q["q"])
        rows[q["id"]] = {
            "q": q["q"], "delivered": [d[:8] for d in (rec.memory_ids or [])],
            "empty": not (rec.memory_ids or []),
            "events": [e.get("event") for e in events],
        }
        print(q["id"], rows[q["id"]]["delivered"], rows[q["id"]]["events"], flush=True)
    OUT.write_text(json.dumps({"results": rows, "l2_nonempty": sum(1 for r in rows.values() if not r["empty"])},
                              ensure_ascii=False, indent=1), encoding="utf-8")


asyncio.run(main())
