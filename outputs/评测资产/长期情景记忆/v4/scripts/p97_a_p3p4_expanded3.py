# -*- coding: utf-8 -*-
"""plan/36（评分样本）：在补库试点 expanded3 上重跑未评分但有覆盖的题，产出记忆答案。

候选：第三批/第二批/第一批中 coverage != none 且未评分的题（共 20 条）。
产品默认：门槛 2.8 / 池 12 / 双事实覆盖 / 组合核验 / 选择器与兜底关闭。
只召回+作答，不跑完整研究；输出 frozen/work/p97_expanded3_answers.json。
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

W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded3/mem_v3_expanded3.sqlite3"
OUT = W / "p97_expanded3_answers.json"
COLLECTION = "gptr_memory_eval_v4_expanded3"

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

# 三批：mapping / scorecard / 名称
BATCHES = [
    ("p3", "第三批", W / "p3_mapping.json", W / "p3_scorecard.json"),
    ("p4", "第二批", W / "p4_mapping.json", W / "p4_scorecard.json"),
    ("blind", "第一批", W / "blind_set_mapping.json", W / "blind_set_scorecard.json"),
]

items = []
for tag, label, mp, sp in BATCHES:
    mapping = json.loads(mp.read_text(encoding="utf-8"))["items"]
    scorecard = json.loads(sp.read_text(encoding="utf-8"))
    scored = {r.get("qid") for r in scorecard.get("rows", [])}
    for m in mapping:
        if m.get("coverage") == "none" or m["id"] in scored:
            continue
        items.append({
            "source": tag, "source_label": label, "source_id": m["id"],
            "question": m["question"],
            "expected_points": m.get("expected_points") or [],
            "coverage": m.get("coverage"), "block": m.get("block"),
            "missing_points": m.get("missing_points") or [],
            "evidence_ids": m.get("evidence_ids") or [],
        })
print("candidates", len(items), [(x["source"], x["source_id"], x["coverage"]) for x in items], flush=True)

conn = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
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

manager = EpisodicMemoryManager(
    store=QdrantEpisodicStore(collection_name=COLLECTION, url="http://127.0.0.1:6333", vector_size=1024),
    embeddings=OllamaEmbeddings(), scope="mem-v3", embedding_model="ollama:bge-m3",
    rerank=RerankClient(base_url="http://127.0.0.1:8081"), rerank_min_score=2.8,
    year_gate=True, llm_gate=True, llm_gate_call=gate_call, gate_cfg=GATE_CFG,
    top_k=3, token_budget=2000, selector_enabled=False,
    partial_fallback=False, judge_fail_closed=True,
    multifact_coverage=True, combination_check=True,
    trace_sink=lambda e, p: events.append({"event": e, **p}),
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
        max_tokens=4096, temperature=0.0,
    )
    return (text or "").strip()


def key(x):
    return f"{x['source']}:{x['source_id']}"


async def main() -> None:
    done = {}
    if OUT.exists():
        done = {x["key"]: x for x in json.loads(OUT.read_text(encoding="utf-8")).get("items", [])}
        print("resume", len(done), flush=True)
    for i, q in enumerate(items, 1):
        k = key(q)
        if k in done:
            continue
        events.clear()
        error = ""
        delivered = []
        try:
            rec = await manager.recall(q["question"])
            delivered = list(rec.memory_ids or [])
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        try:
            ans = await answer(q["question"], delivered)
        except Exception as exc:
            ans = ""
            error = (error + " | " if error else "") + f"answer: {type(exc).__name__}: {exc}"
        recall_event = next((e for e in events if e.get("event") == "memory.recall"), {})
        rec_out = {
            **q, "key": k,
            "delivered": delivered,
            "delivered_summaries": [short_summary.get(m[:8], "")[:200] for m in delivered],
            "answer": ans,
            "empty_return": not bool(delivered),
            "latency_ms": recall_event.get("latency_ms"),
            "trace": list(events),
            "error": error,
        }
        done[k] = rec_out
        OUT.write_text(json.dumps({"library": "expanded3", "items": [done[x] for x in done]},
                                  ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"[{i}/{len(items)}] {k} delivered={len(delivered)} empty={not delivered} "
              f"answer={'ok' if ans else 'empty'}", flush=True)
    nonempty = [x for x in done.values() if x["answer"]]
    print("SUMMARY", json.dumps({"n": len(done), "nonempty": len(nonempty),
                                 "nonempty_keys": [x["key"] for x in nonempty]},
                                ensure_ascii=False), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
