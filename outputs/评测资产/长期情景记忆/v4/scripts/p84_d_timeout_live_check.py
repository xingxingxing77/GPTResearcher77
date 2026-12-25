# -*- coding: utf-8 -*-
"""plan/31 实机验证：Q25 强制 1 秒判定超时 → fail-closed 空返回。"""
import asyncio
import io
import json
import os
import re
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

import httpx

from gpt_researcher.memory import episodic_memory
from gpt_researcher.memory.episodic_memory import EpisodicMemoryManager
from gpt_researcher.memory.gate_llm import make_anthropic_gate_call
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore
from gpt_researcher.memory.rerank_client import RerankClient

OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/timeout_live_check.json"
QUERY = "法国核电占比高，机组已经在做负荷跟踪；中国风光装机全球最大，为什么“华龙一号”还主要按基荷运行？两国电网可用的调峰资源差在哪？"
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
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
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True,
        trace_sink=lambda e, p: events.append({"event": e, **p}), freeze_usage=True,
    )
    original = episodic.LLM_GATE_TIMEOUT_SECONDS
    episodic.LLM_GATE_TIMEOUT_SECONDS = 1.0
    try:
        rec = await manager.recall(QUERY)
    finally:
        episodic.LLM_GATE_TIMEOUT_SECONDS = original
    result = {
        "query": QUERY, "timeout_seconds_used": 1.0,
        "delivered": [d[:8] for d in (rec.memory_ids or [])],
        "empty": not (rec.memory_ids or []),
        "events": events,
        "judge_fail_closed_seen": any(e.get("event") == "memory.judge_fail_closed" for e in events),
        "error_seen": [e for e in events if e.get("event") == "memory.error"],
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("delivered", "empty", "judge_fail_closed_seen")}, ensure_ascii=False))


asyncio.run(main())
