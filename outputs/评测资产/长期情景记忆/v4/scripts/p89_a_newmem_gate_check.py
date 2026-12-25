# -*- coding: utf-8 -*-
"""expanded3 新记忆门槛检查：8 条新记忆是否进入 84 条无关/L2 查询的重排前 12。"""
import asyncio
import io
import json
import os
import sqlite3
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

import httpx

from gpt_researcher.memory.bm25_scorer import BM25Index
from gpt_researcher.memory.rank_fusion import rrf_fuse
from gpt_researcher.memory.lexical_profile import build_lexical_data

DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded3/mem_v3_expanded3.sqlite3"
COLL = "gptr_memory_eval_v4_expanded3"
OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/expanded3_newmem_gate_check.json"
NEW_IDS = {"e92921e7", "c6c44828", "229dd9af", "d2d1098c", "bc6ebf0b", "ae967cb5", "57cdd510", "eb8e1179"}
W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
v8 = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]
hard = json.loads((ROOT / "outputs/评测资产/长期情景记忆/v4/hard_questions/难题目-2026-11-16.json").read_text(encoding="utf-8"))["queries"]
ITEMS = [{"id": q["id"], "q": q["q"], "kind": "v8_unrelated"} for q in v8 if q.get("label") == "irrelevant"]
ITEMS += [{"id": q["id"], "q": q["q"], "kind": "hard_l2"} for q in hard if q["id"] in ("H27", "H28", "H29", "H30")]


class OllamaEmbeddings:
    def embed_query(self, text):
        with httpx.Client(trust_env=False, timeout=60.0) as c:
            r = c.post("http://127.0.0.1:11434/api/embed", json={"model": "bge-m3-cpu", "input": text})
            r.raise_for_status()
            return r.json()["embeddings"][0]


async def main():
    conn = sqlite3.connect(DB); conn.row_factory = sqlite3.Row
    rows = list(conn.execute("SELECT id, query, summary, created_at FROM episodic_memories"))
    conn.close()
    memories = {r["id"][:8]: {"query": r["query"], "summary": r["summary"]} for r in rows}
    lexical = {mid: build_lexical_data(m["query"], m["summary"]) for mid, m in memories.items()}
    bm25 = BM25Index(lexical)
    emb = OllamaEmbeddings()
    hits = []
    for i, item in enumerate(ITEMS, 1):
        vec = emb.embed_query(item["q"])
        with httpx.Client(trust_env=False, timeout=30.0) as c:
            r = c.post(f"http://127.0.0.1:6333/collections/{COLL}/points/search",
                       json={"vector": vec, "limit": 10, "with_payload": True, "with_vector": False,
                             "filter": {"must": [{"key": "scope", "match": {"value": "mem-v3"}}]}})
            r.raise_for_status()
            dense = [p["payload"]["memory_id"][:8] for p in r.json()["result"]]
        kw = [mid for mid, _ in sorted(bm25.scores(item["q"]).items(), key=lambda kv: -kv[1])[:10]]
        fused = rrf_fuse(dense, kw)[:20]
        ids = [c.memory_id for c in fused]
        found = [(mid, rank + 1) for rank, mid in enumerate(ids) if mid in NEW_IDS]
        if found:
            hits.append({"id": item["id"], "kind": item["kind"], "q": item["q"], "hits": found})
        print(f"[{i}/{len(ITEMS)}] {item['kind']} {item['id']} fused=20 newmem={found}", flush=True)
    summary = {"n": len(ITEMS), "queries_with_newmem_in_fused20": len(hits), "hits": hits}
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print("SUMMARY", json.dumps(summary, ensure_ascii=False), flush=True)


asyncio.run(main())
