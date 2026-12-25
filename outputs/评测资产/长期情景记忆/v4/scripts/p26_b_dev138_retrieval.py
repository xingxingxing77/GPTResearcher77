# -*- coding: utf-8 -*-
"""任务3：138 条开发查询在扩写版集合上的重检索（嵌入 → 稠密+BM25 → RRF k=20 → 重排）。

输出：dev/p26_enriched_rerank_scores_k20_10.json、dev/p26_enriched_scan_cache.json
"""
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

from gpt_researcher.memory.bm25_scorer import BM25Index  # noqa: E402
from gpt_researcher.memory.episodic_memory import _freshness  # noqa: E402
from gpt_researcher.memory.lexical_profile import lexical_profile_id  # noqa: E402
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore  # noqa: E402
from gpt_researcher.memory.rank_fusion import rrf_fuse  # noqa: E402

DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
QDRANT_URL = "http://127.0.0.1:6333"
OLLAMA_URL = "http://127.0.0.1:11434"
RERANK_URL = "http://127.0.0.1:8081/rerank"
COLLECTION = "gptr_memory_eval_v4_enriched"
SCOPE = "mem-v3"
MODEL_ID = "ollama:bge-m3"

dev = json.loads((DEV / "dev_set_v2.json").read_text(encoding="utf-8"))
# 主口径 138 条相关查询（剔除 D052/D063）
queries = [q for q in dev["queries"]
           if q["label"] in ("direct", "partial") and q.get("label_status") != "disputed"]
assert len(queries) == 138, len(queries)

store = QdrantEpisodicStore(collection_name=COLLECTION, url=QDRANT_URL, vector_size=1024)
now = datetime.now(timezone.utc)
profile = lexical_profile_id()

cache = {"generated_at": now.isoformat(), "profile": profile, "collection": COLLECTION, "queries": {}}
t0 = time.perf_counter()
for idx, q in enumerate(queries, 1):
    resp = httpx.post(f"{OLLAMA_URL}/api/embed", json={"model": "bge-m3-cpu", "input": q["q"]}, timeout=30.0)
    resp.raise_for_status()
    vector = resp.json()["embeddings"][0]
    snapshot = store.snapshot_for_recall(scope=SCOPE, embedding_model=MODEL_ID, query_vector=vector, dense_limit=50)
    dense_scored = []
    for record, cosine in snapshot.dense:
        score = cosine * _freshness(record, now)
        if score >= 0.45:
            dense_scored.append((record.id, score))
    dense_scored.sort(key=lambda item: (-item[1], item[0]))
    docs = {h.record.id: h.lexical for h in snapshot.candidates
            if h.lexical is not None and h.lexical.profile_id == profile}
    bm25 = BM25Index(docs)
    rec_by_id = {h.record.id: h.record for h in snapshot.candidates}
    kw_scored = []
    for memory_id, raw in bm25.scores(q["q"]).items():
        record = rec_by_id.get(memory_id)
        if record is None:
            continue
        kw_scored.append((memory_id, raw * _freshness(record, now)))
    kw_scored.sort(key=lambda item: (-item[1], item[0]))
    cache["queries"][q["id"]] = {
        "dense_ranked": [m for m, _ in dense_scored],
        "keyword_ranked": [m for m, _ in kw_scored],
    }
    if idx % 20 == 0:
        print(f"[A] {idx}/138 elapsed={time.perf_counter()-t0:.0f}s", flush=True)

(DEV / "p26_enriched_scan_cache.json").write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

summary = {m["memory_id"]: m["summary"] for m in json.loads(
    (DEV / "memory_full_text.json").read_text(encoding="utf-8"))}
# 扩写文本替换（评分包/判定输入都用扩写后文本）
enriched = json.loads((DEV / "p24_fix_work/reference_fixes.json").read_text(encoding="utf-8"))  # 占位防漏读
p26texts = json.loads((ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/p26_enriched_texts.json").read_text(encoding="utf-8"))["texts"]
for mid8, text in p26texts.items():
    for full_id, s in list(summary.items()):
        if full_id.startswith(mid8):
            summary[full_id] = text

results = {}
t1 = time.perf_counter()
for idx, q in enumerate(queries, 1):
    entry = cache["queries"][q["id"]]
    dense = [m[:8] for m in entry["dense_ranked"][:10]]
    keyword = [m[:8] for m in entry["keyword_ranked"][:10]]
    ranked = [c.memory_id for c in rrf_fuse(dense, keyword, k=20)][:20]
    pairs = [{"id": mid, "text": q["q"] + " " + summary[mid]} for mid in ranked]
    if not pairs:
        results[q["id"]] = {"scores": {}}
        continue
    response = httpx.post(RERANK_URL, json={"query": q["q"], "candidates": pairs}, timeout=30.0)
    if response.status_code != 200:
        results[q["id"]] = {"error": f"http {response.status_code}"}
        continue
    data = response.json()
    results[q["id"]] = {"scores": {row["id"]: row["score"] for row in data["scores"]}}
    if idx % 20 == 0:
        print(f"[C] {idx}/138 elapsed={time.perf_counter()-t1:.0f}s", flush=True)

(DEV / "p26_enriched_rerank_scores_k20_10.json").write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")
n_err = sum(1 for v in results.values() if "error" in v)
print(f"[done] 138 条完成，错误 {n_err}")
