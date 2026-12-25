# -*- coding: utf-8 -*-
"""plan/47 验收探针：H26（数据缺口题）与 S15（可回答题）的 gaps 输出。

分解下限修正为 1 条后，验证 H26 空交付能表达缺口、S15 正常题 gaps 为空。
输出：frozen/work/subq_gaps_probe.json
"""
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
OUT = W / "subq_gaps_probe.json"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+|MEMORY_QDRANT_URL|QDRANT_API_KEY)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

hard = json.loads((W / "hard_product_answers.json").read_text(encoding="utf-8"))
CASES = {
    "H26": hard["H26"]["query"],
    "S15": "截至 2024 年底，中国新型储能累计装机达到多少，锂离子电池占多大比重？",
}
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
        top_k=3, token_budget=2000, selector_enabled=False, partial_fallback=False,
        judge_fail_closed=True, multifact_coverage=True, combination_check=True,
        freeze_usage=True, subq_gaps=True,
    )
    out = {}
    for qid, q in CASES.items():
        rec = await manager.recall(q)
        out[qid] = {
            "query": q,
            "delivered": sorted(str(x)[:8] for x in rec.memory_ids),
            "gaps": list(rec.gaps),
        }
        print(qid, "delivered=", out[qid]["delivered"], "gaps=", out[qid]["gaps"], flush=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


asyncio.run(main())
