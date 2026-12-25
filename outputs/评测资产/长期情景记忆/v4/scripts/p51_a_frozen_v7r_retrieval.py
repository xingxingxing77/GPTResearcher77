# -*- coding: utf-8 -*-
"""frozen_set_v7 检索链路：嵌入 → Qdrant 稠密+BM25 → RRF k=20 → 重排。

集合：gptr_memory_eval_v4_expanded2（90 条库，v5 复用同一集合；名称沿用 v4 集合名）
输出：frozen/work/frozen_v7r_scan_cache.json、frozen_v7r_rerank_scores_k20_10.json
"""
import hashlib
import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"

import httpx

ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

from gpt_researcher.memory.bm25_scorer import BM25Index  # noqa: E402
from gpt_researcher.memory.episodic_memory import _freshness  # noqa: E402
from gpt_researcher.memory.rank_fusion import rrf_fuse  # noqa: E402
from gpt_researcher.memory.lexical_profile import lexical_profile_id  # noqa: E402
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore  # noqa: E402

FROZEN = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen"
WORK = FROZEN / "work"
DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
QDRANT_URL = "http://127.0.0.1:6333"
OLLAMA_URL = "http://127.0.0.1:11434"
RERANK_URL = "http://127.0.0.1:8081/rerank"
COLLECTION = "gptr_memory_eval_v4_expanded2"
SCOPE = "mem-v3"
MODEL_ID = "ollama:bge-m3"
DENSE_LIMIT = 50
DENSE_THRESHOLD = 0.45
MAX_CANDIDATES = 20

v3 = json.loads((WORK / "frozen_set_v7.json").read_text(encoding="utf-8"))
queries = v3["queries"]
sha = hashlib.sha256((WORK / "frozen_set_v7.json").read_bytes()).hexdigest()
expect = json.loads((FROZEN / "frozen_set_v7_manifest.json").read_text(encoding="utf-8"))["sha256"]
assert sha == expect, f"SHA256 mismatch {sha} != {expect}"
print(f"[seal] v4 SHA256 ok {sha[:16]}… count={len(queries)}")

conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()
assert len(summary) == 123, len(summary)

store = QdrantEpisodicStore(collection_name=COLLECTION, url=QDRANT_URL, vector_size=1024)
now = datetime.now(timezone.utc)
profile = lexical_profile_id()
cache_path = WORK / "frozen_v7r_scan_cache.json"
if cache_path.exists():
    cache = json.loads(cache_path.read_text(encoding="utf-8"))
    print(f"[retrieval] reuse cache {len(cache.get('queries', {}))} queries")
else:
    cache = {"generated_at": now.isoformat(), "profile": profile, "collection": COLLECTION, "queries": {}}
    with httpx.Client(trust_env=False, timeout=60.0) as client:
        for idx, q in enumerate(queries, 1):
            resp = client.post(f"{OLLAMA_URL}/api/embed", json={"model": "bge-m3-cpu", "input": q["q"]})
            resp.raise_for_status()
            vector = resp.json()["embeddings"][0]
            snap = store.snapshot_for_recall(scope=SCOPE, embedding_model=MODEL_ID, query_vector=vector, dense_limit=DENSE_LIMIT)
            dense_scored = []
            for record, cosine in snap.dense:
                score = cosine * _freshness(record, now)
                if score >= DENSE_THRESHOLD:
                    dense_scored.append((record.id, score))
            dense_scored.sort(key=lambda x: (-x[1], x[0]))
            docs = {h.record.id: h.lexical for h in snap.candidates if h.lexical is not None and h.lexical.profile_id == profile}
            bm25 = BM25Index(docs)
            rec_by_id = {h.record.id: h.record for h in snap.candidates}
            kw_scored = []
            for mid, raw in bm25.scores(q["q"]).items():
                rec = rec_by_id.get(mid)
                if rec:
                    kw_scored.append((mid, raw * _freshness(rec, now)))
            kw_scored.sort(key=lambda x: (-x[1], x[0]))
            cache["queries"][q["id"]] = {
                "dense_ranked": [m for m, _ in dense_scored],
                "dense_scores": {m: s for m, s in dense_scored},
                "keyword_ranked": [m for m, _ in kw_scored],
            }
            if idx % 10 == 0:
                print(f"[retrieval] {idx}/{len(queries)}", flush=True)
    cache_path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

partial_path = WORK / "frozen_v7r_rerank_scores_k20_10.partial.json"
results = json.loads(partial_path.read_text(encoding="utf-8")) if partial_path.exists() else {}
with httpx.Client(trust_env=False, timeout=60.0) as client:
    for idx, q in enumerate(queries, 1):
        if q["id"] in results:
            continue
        entry = cache["queries"][q["id"]]
        dense = [m[:8] for m in entry["dense_ranked"][:10]]
        keyword = [m[:8] for m in entry["keyword_ranked"][:10]]
        ranked = [c.memory_id for c in rrf_fuse(dense, keyword, k=20)][:MAX_CANDIDATES]
        # 候选文本截 800 字：长实体名单（F060）会显著拖慢 CPU 重排；检索/判定仍用全文
        pairs = [{"id": mid, "text": (q["q"] + " " + summary[mid])[:800]} for mid in ranked if mid in summary]
        if not pairs:
            results[q["id"]] = {"scores": {}}
            continue
        resp = client.post(RERANK_URL, json={"query": q["q"], "candidates": pairs})
        if resp.status_code != 200:
            results[q["id"]] = {"error": f"http {resp.status_code}: {resp.text[:120]}"}
            continue
        data = resp.json()
        results[q["id"]] = {"scores": {row["id"]: row["score"] for row in data["scores"]}}
        if idx % 10 == 0:
            partial_path.write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")
            print(f"[rerank] {len(results)}/{len(queries)}", flush=True)
(WORK / "frozen_v7r_rerank_scores_k20_10.json").write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")
if partial_path.exists():
    partial_path.unlink()
n_err = sum(1 for v in results.values() if "error" in v)
n_empty = sum(1 for v in results.values() if not v.get("scores"))
print(f"[done] {len(queries)} queries errors={n_err} empty_scores={n_empty}")
