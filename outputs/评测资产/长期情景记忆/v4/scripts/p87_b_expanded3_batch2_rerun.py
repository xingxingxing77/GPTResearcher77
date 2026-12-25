# -*- coding: utf-8 -*-
"""补库第二批：H26/Q27/Q28/Q36 在 expanded2 vs expanded3 上对照重跑。"""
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

from gpt_researcher.memory.episodic_memory import EpisodicMemoryManager
from gpt_researcher.memory.gate_llm import make_anthropic_gate_call
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore
from gpt_researcher.memory.rerank_client import RerankClient

OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/expanded3_batch2_rerun.json"
hard = {q["id"]: q for q in json.loads((ROOT / "outputs/评测资产/长期情景记忆/v4/hard_questions/难题目-2026-11-16.json").read_text(encoding="utf-8"))["queries"]}
blind = {q["id"]: q for q in json.loads((ROOT / "outputs/评测资产/长期情景记忆/v4/human_questions/独立盲出题-2026-11-18.json").read_text(encoding="utf-8"))["questions"]}
p4 = {q["id"]: q for q in json.loads((ROOT / "outputs/评测资产/长期情景记忆/v4/human_questions/真人题-第二批-2026-11-18.json").read_text(encoding="utf-8"))["questions"]}
QUESTIONS = [
    {"id": "H26", "q": hard["H26"]["q"]},
    {"id": "Q27", "q": p4[27]["question"]},
    {"id": "Q28", "q": blind[28]["question"]},
    {"id": "Q36", "q": p4[36]["question"]},
]
ARMS = {
    "expanded2": {"collection": "gptr_memory_eval_v4_expanded2", "db": ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"},
    "expanded3": {"collection": "gptr_memory_eval_v4_expanded3", "db": ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded3/mem_v3_expanded3.sqlite3"},
}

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


async def run_arm(name, spec):
    conn = sqlite3.connect(spec["db"]); conn.row_factory = sqlite3.Row
    summaries = {r["id"]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
    conn.close()
    events = []
    manager = EpisodicMemoryManager(
        store=QdrantEpisodicStore(collection_name=spec["collection"], url="http://127.0.0.1:6333", vector_size=1024),
        embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
        rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
        year_gate=True, llm_gate=True, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
        top_k=3, token_budget=2000, selector_enabled=False,
        partial_fallback=False, judge_fail_closed=True,
        multifact_coverage=True, combination_check=True,
        trace_sink=lambda e, p: events.append({"event": e, **p}), freeze_usage=True,
    )
    rows = {}
    for item in QUESTIONS:
        events.clear()
        rec = await manager.recall(item["q"])
        delivered = list(rec.memory_ids or [])
        blocks = "\n\n".join(f"[记忆{i+1}] {summaries.get(m, '')}" for i, m in enumerate(delivered))
        answer = ""
        if blocks:
            answer = await gate_call(
                messages=[{"role": "system", "content": "你是记忆问答助手。只依据提供的记忆回答；记忆没有所问事实时，明确说“记忆中没有该信息”，不要编造。"},
                          {"role": "user", "content": f"用户查询：{item['q']}\n\n可用记忆：\n{blocks}\n\n请只依据上述记忆回答。"}],
                max_tokens=4096, temperature=0.0,
            )
        recall_event = next((e for e in events if e.get("event") == "memory.recall"), {})
        rows[item["id"]] = {"q": item["q"], "delivered": delivered, "delivered_short": [d[:8] for d in delivered],
                            "answer": (answer or "").strip(), "latency_ms": recall_event.get("latency_ms"),
                            "trace": list(events)}
        print(f"[{name}] {item['id']} delivered={len(delivered)} answer={'ok' if answer else 'empty'}", flush=True)
    return rows


async def main():
    out = {}
    for name, spec in ARMS.items():
        out[name] = await run_arm(name, spec)
    OUT.write_text(json.dumps({"note": "补库第二批：expanded3=244（238+3+3）", "results": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("saved", OUT)


asyncio.run(main())
