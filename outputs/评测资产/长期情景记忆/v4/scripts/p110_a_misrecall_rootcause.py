# -*- coding: utf-8 -*-
"""误召回根源探针：重放 Z251/Z252/Z255，捕获判定→覆盖→核验完整事件链。

不改产品，只诊断。输出：frozen/work/misrecall_rootcause.json + .log（UTF-8）
"""
import asyncio
import io
import json
import logging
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
OUT = W / "misrecall_rootcause.json"
LOG = W / "misrecall_rootcause.log"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

for name in ("gpt_researcher.memory.episodic_memory", "reranker", "qdrant_client"):
    logger = logging.getLogger(name if name.startswith("gpt") else name)
    logger.setLevel(logging.INFO)
handler = logging.FileHandler(LOG, encoding="utf-8", mode="w")
handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
for name in ("gpt_researcher.memory.episodic_memory",):
    logging.getLogger(name).addHandler(handler)

v8 = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]
meta = {q["id"]: q for q in v8}
TARGETS = ["Z251", "Z252", "Z255"]

GATE_CFG = SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={})
gate_call = make_anthropic_gate_call(model="glm-5.3-flash")


class OllamaEmbeddings:
    def embed_query(self, text):
        with httpx.Client(trust_env=False, timeout=60.0) as c:
            r = c.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3-cpu", "input": text})
            r.raise_for_status()
            return r.json()["embeddings"][0]


async def main():
    traces: list[dict] = []
    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name="gptr_memory_eval_v4_expanded2", vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True, freeze_usage=True,
        trace_sink=lambda name, data: traces.append({"event": name, "data": data}),
    )

    out = {}
    for qid in TARGETS:
        traces.clear()
        q = meta[qid]["q"]
        delivered, err = [], ""
        try:
            rec = await manager.recall(q)
            delivered = sorted(str(x)[:8] for x in (rec.memory_ids or []))
        except Exception as exc:
            err = f"{type(exc).__name__}: {str(exc)[:120]}"
        out[qid] = {"query": q, "delivered": delivered, "error": err, "events": list(traces)}
        print(f"== {qid} delivered={delivered} err={err[:60]}")
        for ev in traces:
            print("   ", ev["event"], json.dumps(ev["data"], ensure_ascii=False)[:200])
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


asyncio.run(main())
