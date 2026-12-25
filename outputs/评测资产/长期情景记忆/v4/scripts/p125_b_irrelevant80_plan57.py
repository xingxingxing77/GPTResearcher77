# -*- coding: utf-8 -*-
"""plan/57 验收：误召回专项 80 条（p109_d 同机制），年门复合题放宽开启口径。

无关题 80 条交付非空即误召回；判据 ≤1/80 且不得新增（基线 Z244 1 条）。
输出：frozen/work/gate3_irrelevant80_after_plan57.json
"""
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
OUT = W / "gate3_irrelevant80_after_plan57.json"
RELEASE = os.environ.get("MEMORY_YEAR_GATE_RELEASE", "1") == "1"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

v8 = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]
IRR = [q for q in v8 if q.get("label") == "irrelevant"]
assert len(IRR) == 80, f"无关题应 80 条，实际 {len(IRR)}"

GATE_CFG = SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={})
gate_call = make_anthropic_gate_call(model="glm-5.3-flash")


class OllamaEmbeddings:
    def embed_query(self, text):
        with httpx.Client(trust_env=False, timeout=60.0) as c:
            r = c.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3-cpu", "input": text})
            r.raise_for_status()
            return r.json()["embeddings"][0]


async def main():
    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name="gptr_memory_eval_v4_expanded2", vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True, freeze_usage=True,
        year_gate_multi_fact_release=RELEASE,
    )

    rows = {}
    misses = []
    for i, q in enumerate(IRR, 1):
        t0 = time.perf_counter()
        try:
            rec = await manager.recall(q["q"])
            delivered = sorted(str(x)[:8] for x in (rec.memory_ids or []))
            err = ""
        except Exception as exc:
            delivered, err = [], f"{type(exc).__name__}: {str(exc)[:100]}"
        sec = round(time.perf_counter() - t0, 1)
        rows[q["id"]] = {"delivered": delivered, "seconds": sec, "error": err}
        if delivered:
            misses.append(q["id"])
        if i % 20 == 0:
            print(f"[{i}/80] misses so far: {len(misses)}", flush=True)

    out = {
        "collection": "gptr_memory_eval_v4_expanded2",
        "n": len(IRR),
        "year_gate_multi_fact_release": RELEASE,
        "misrecall": len(misses),
        "misrecall_ids": misses,
        "rows": rows,
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"SUMMARY misrecall={len(misses)}/80 ids={misses}", flush=True)


asyncio.run(main())
