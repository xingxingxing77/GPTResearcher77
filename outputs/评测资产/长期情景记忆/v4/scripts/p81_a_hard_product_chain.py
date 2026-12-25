# -*- coding: utf-8 -*-
"""难题集：走新产品默认（2.8 / 池12 / 双事实覆盖 / 组合前提核验）召回 + 答案 + 盲评包。

输出：frozen/work/hard_product_answers.json、dev/handoff/hard_product_pkg_part{1,2}.json、
      frozen/work/hard_product_key.json
"""
import asyncio
import io
import json
import os
import re
import sqlite3
import sys
from types import SimpleNamespace
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))
import httpx

from gpt_researcher.memory.episodic_memory import EpisodicMemoryManager
from gpt_researcher.memory.gate_llm import make_anthropic_gate_call
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore
from gpt_researcher.memory.rerank_client import RerankClient

W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
H = ROOT / "outputs/评测资产/长期情景记忆/v4/dev/handoff"
DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
HARD = ROOT / "outputs/评测资产/长期情景记忆/v4/hard_questions/难题目-2026-11-16.json"
COLLECTION = "gptr_memory_eval_v4_expanded2"

# load .env (ARK key for gate call)
for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"^(ARK_[A-Z_]+)=(.*)$", line.strip())
    if m:
        os.environ.setdefault(m.group(1), m.group(2).strip())

doc = json.loads(HARD.read_text(encoding="utf-8"))
queries = doc["queries"]
conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
full_summary = {r["id"]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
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
    multifact_coverage=True,
    combination_check=True,
)

SYSTEM = ("你是记忆问答助手。只依据提供的记忆回答用户查询；记忆没有所问事实时，明确说“记忆中没有该信息”，不要编造。"
          "回答要简洁，保留关键数字、年份、实体名。")


async def answer(query, mem_ids):
    blocks = "\n\n".join(f"[记忆{i+1}] {full_summary.get(m, '')}" for i, m in enumerate(mem_ids[:3]))
    if not blocks:
        return ""
    user = f"用户查询：{query}\n\n可用记忆：\n{blocks}\n\n请只依据上述记忆回答。"
    try:
        text = await gate_call(messages=[{"role": "system", "content": SYSTEM},
                                         {"role": "user", "content": user}],
                               max_tokens=4096, temperature=0.0)
        return (text or "").strip()
    except Exception as exc:
        print("answer error", exc)
        return ""


async def main():
    results = {}
    for i, q in enumerate(queries, 1):
        try:
            rec = await manager.recall(q["q"])
            delivered = list(rec.memory_ids or [])
        except Exception as exc:
            print(q["id"], "recall error", exc)
            delivered = []
        ans = await answer(q["q"], delivered)
        results[q["id"]] = {"query": q["q"], "label": q["label"], "evidence": q["evidence"],
                            "missing": q.get("missing"), "delivered": delivered,
                            "answer": ans, "error": "" if ans else "no answer"}
        print(f"[{i}/{len(queries)}] {q['id']} delivered={len(delivered)} answer={'ok' if ans else 'fail'}")
    (W / "hard_product_answers.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")

    # package
    rubric = json.loads((W / "v8_joint2_key.json").read_text(encoding="utf-8"))["rubric"]
    items = []
    for q in queries:
        r = results[q["id"]]
        if q["label"] == "irrelevant" or not r["answer"]:
            continue
        ref = "\n\n".join(summary.get(m, "") for m in q["evidence"]) or "（该查询没有标注证据）"
        items.append({"qid": q["id"], "label": q["label"], "query": q["q"],
                      "answer": r["answer"], "reference_answer": ref})
    rows, key = [], []
    for i, it in enumerate(items, 1):
        eid = f"HP{i:03d}"
        rows.append({"entry_id": eid, "query": it["query"], "answer": it["answer"],
                     "reference_answer": it["reference_answer"]})
        key.append({"entry_id": eid, "qid": it["qid"], "label": it["label"]})
    parts = 2
    size = (len(rows) + parts - 1) // parts
    for p in range(parts):
        sub = rows[p * size:(p + 1) * size]
        (H / f"hard_product_pkg_part{p+1}.json").write_text(json.dumps({
            "note": f"难题集产品链答案盲评包 第 {p+1}/{parts} 部分（打乱匿名）",
            "rubric": rubric, "entries": sub,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
    (W / "hard_product_key.json").write_text(json.dumps({"key": key}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("answers", len(results), "package entries", len(rows))


asyncio.run(main())
