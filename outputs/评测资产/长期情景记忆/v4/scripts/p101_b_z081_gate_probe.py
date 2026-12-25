# -*- coding: utf-8 -*-
"""Z081 单条复现：抓判定异常的真实类型与事件载荷（只召回，不写库）。"""
import asyncio
import io
import json
import os
import re
import sys
import time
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
OUT = W / "normal_year20_z081_gate_probe.json"
COLL = "gptr_memory_eval_v4_expanded2"

v8 = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]
Z081 = next(q for q in v8 if q["id"] == "Z081")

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
    events: list[dict] = []
    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name=COLL, url="http://127.0.0.1:6333", vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True,
        trace_sink=lambda e, p: events.append({"event": e, "payload": p}), freeze_usage=True,
    )
    t0 = time.perf_counter()
    try:
        rec = await manager.recall(Z081["q"])
        result = {
            "delivered": [str(x) for x in (rec.memory_ids or [])],
            "dropped": [list(d) for d in (rec.dropped or [])],
        }
    except Exception as exc:
        result = {"crash": f"{type(exc).__name__}: {str(exc)[:300]}"}
    result["seconds"] = round(time.perf_counter() - t0, 1)
    result["query"] = Z081["q"]
    result["events"] = events
    (OUT).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print("seconds", result["seconds"], "delivered", result.get("delivered"), "crash", result.get("crash"), flush=True)
    for e in events:
        if "error" in e["event"] or "judge" in e["event"]:
            print(e["event"], json.dumps(e["payload"], ensure_ascii=False)[:400], flush=True)


asyncio.run(main())
