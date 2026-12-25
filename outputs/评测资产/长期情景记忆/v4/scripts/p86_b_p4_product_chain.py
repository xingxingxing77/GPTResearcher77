# -*- coding: utf-8 -*-
"""真人题第二批：当前产品默认链实跑（召回 + 回答，不评分）。

产品默认：门槛 2.8 / 判定池 12 / 双事实覆盖 / 组合前提核验 / 选择器关闭。
输出：frozen/work/p4_answers.json
"""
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

SET = ROOT / "outputs/评测资产/长期情景记忆/v4/human_questions/真人题-第二批-2026-11-18.json"
DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/p4_answers.json"
COLLECTION = "gptr_memory_eval_v4_expanded2"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

doc = json.loads(SET.read_text(encoding="utf-8"))
questions = doc["questions"]

conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row
full_summary = {r["id"]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
short_summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()


class OllamaEmbeddings:
    def embed_query(self, text):
        with httpx.Client(trust_env=False, timeout=60.0) as client:
            r = client.post("http://127.0.0.1:11434/api/embed",
                            json={"model": "bge-m3-cpu", "input": text})
            r.raise_for_status()
            return r.json()["embeddings"][0]


GATE_CFG = SimpleNamespace(fast_llm_model="glm-5.3-flash", fast_llm_provider="ark-anthropic", llm_kwargs={})
gate_call = make_anthropic_gate_call(model="glm-5.3-flash")

events: list[dict] = []


def trace_sink(event: str, payload: dict) -> None:
    events.append({"event": event, **payload})


manager = EpisodicMemoryManager(
    store=QdrantEpisodicStore(collection_name=COLLECTION, url="http://127.0.0.1:6333", vector_size=1024),
    embeddings=OllamaEmbeddings(),
    scope="mem-v3",
    embedding_model="ollama:bge-m3",
    rerank=RerankClient(base_url="http://127.0.0.1:8081"),
    rerank_min_score=2.8,
    year_gate=True,
    llm_gate=True,
    llm_gate_call=gate_call,
    gate_cfg=GATE_CFG,
    top_k=3,
    token_budget=2000,
    selector_enabled=False,
    partial_fallback=False,
    judge_fail_closed=True,
    multifact_coverage=True,
    combination_check=True,
    trace_sink=trace_sink,
)

SYSTEM = ("你是记忆问答助手。只依据提供的记忆回答用户查询；记忆没有所问事实时，明确说“记忆中没有该信息”，不要编造。"
          "回答要简洁，保留关键数字、年份、实体名。")


async def answer(query: str, mem_ids: list[str]) -> str:
    if not mem_ids:
        return ""
    blocks = "\n\n".join(f"[记忆{i+1}] {full_summary.get(m, '')}" for i, m in enumerate(mem_ids))
    user = f"用户查询：{query}\n\n可用记忆：\n{blocks}\n\n请只依据上述记忆回答。"
    text = await gate_call(
        messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
        max_tokens=4096,
        temperature=0.0,
    )
    return (text or "").strip()


async def main() -> None:
    done: dict[int, dict] = {}
    rerun = {
        int(x)
        for x in os.environ.get("RERUN_IDS", "").split(",")
        if x.strip().isdigit()
    }
    if OUT.exists():
        existing = json.loads(OUT.read_text(encoding="utf-8"))
        done = {item["id"]: item for item in existing.get("items", [])}
        for qid in rerun:
            done.pop(qid, None)
        print(f"resume: {len(done)} done; rerun={sorted(rerun)}", flush=True)
    for q in questions:
        if q["id"] in done:
            continue
        events.clear()
        error = ""
        delivered: list[str] = []
        try:
            rec = await manager.recall(q["question"])
            delivered = list(rec.memory_ids or [])
            dropped = list(rec.dropped or [])
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            dropped = []
        try:
            ans = await answer(q["question"], delivered)
        except Exception as exc:
            ans = ""
            error = (error + " | " if error else "") + f"answer: {type(exc).__name__}: {exc}"
        recall_event = next((e for e in events if e.get("event") == "memory.recall"), {})
        result = {
            "id": q["id"],
            "author_type": q["type"],
            "question": q["question"],
            "expected_points": q.get("expected_points") or [],
            "delivered": delivered,
            "delivered_summaries": [short_summary.get(m, "")[:200] for m in delivered],
            "dropped": dropped,
            "answer": ans,
            "empty_return": not bool(delivered),
            "latency_ms": recall_event.get("latency_ms"),
            "trace": list(events),
            "error": error,
        }
        done[q["id"]] = result
        OUT.write_text(
            json.dumps({"set_sha256": "59198b85028e63f997abefc83ac4fc694cc0b2736e7e964cab6534f64a8077fb",
                        "config": {"rerank_min_score": 2.8, "gate_pool": 12, "multifact_coverage": True,
                                   "combination_check": True, "selector_enabled": False,
                                   "partial_fallback": False, "judge_fail_closed": True,
                                   "top_k": 3, "token_budget": 2000},
                        "items": [done[i] for i in sorted(done)]},
                       ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        print(f"[{q['id']}/30] delivered={len(delivered)} empty={not delivered} "
              f"latency={recall_event.get('latency_ms')} answer={'ok' if ans else 'empty'}",
              flush=True)
    print("done", flush=True)


asyncio.run(main())
