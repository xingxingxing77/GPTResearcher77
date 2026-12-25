# -*- coding: utf-8 -*-
"""冻结集检索链路：嵌入 → Qdrant 稠密+BM25 → RRF k=20 → 重排（与 D6 阶段 A+C 同流程）。

输入：outputs/评测资产/长期情景记忆/v4/frozen/frozen_set_v2.json（封存版，只读）
输出：outputs/评测资产/长期情景记忆/v4/frozen/work/frozen_v2_enr_rerank_scores_k20_10.json + frozen_v2_enr_scan_cache.json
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

FROZEN = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen"
WORK = FROZEN / "work"
QDRANT_URL = "http://127.0.0.1:6333"
OLLAMA_URL = "http://127.0.0.1:11434"
RERANK_URL = "http://127.0.0.1:8081/rerank"
EVAL_COLLECTION = "gptr_memory_eval_v4_enriched"
SCOPE = "mem-v3"
MODEL_ID = "ollama:bge-m3"
DENSE_LIMIT = 50
DENSE_THRESHOLD = 0.45
MAX_CANDIDATES = 20

frozen = json.loads((FROZEN / "frozen_set_v2.json").read_text(encoding="utf-8"))
queries = frozen["queries"]

# hash 校验（评估前必须核对）
sha = hashlib.sha256((FROZEN / "frozen_set_v2.json").read_bytes()).hexdigest()
expect = json.loads((FROZEN / "frozen_set_v2_manifest.json").read_text(encoding="utf-8"))["sha256"]
assert sha == expect, f"SHA256 不匹配: {sha} != {expect}"
print(f"[seal] SHA256 校验通过: {sha[:16]}…，共 {len(queries)} 条查询")

store = QdrantEpisodicStore(collection_name=EVAL_COLLECTION, url=QDRANT_URL, vector_size=1024)
now = datetime.now(timezone.utc)
profile = lexical_profile_id()

cache = {"generated_at": now.isoformat(), "profile": profile, "queries": {}}
t0 = time.perf_counter()
for idx, q in enumerate(queries, 1):
    resp = httpx.post(f"{OLLAMA_URL}/api/embed", json={"model": "bge-m3-cpu", "input": q["q"]}, timeout=30.0)
    resp.raise_for_status()
    vector = resp.json()["embeddings"][0]
    snapshot = store.snapshot_for_recall(
        scope=SCOPE, embedding_model=MODEL_ID, query_vector=vector,
        dense_limit=DENSE_LIMIT,
    )
    dense_scored = []
    for record, cosine in snapshot.dense:
        score = cosine * _freshness(record, now)
        if score >= DENSE_THRESHOLD:
            dense_scored.append((record.id, score))
    dense_scored.sort(key=lambda item: (-item[1], item[0]))

    docs = {
        hit.record.id: hit.lexical
        for hit in snapshot.candidates
        if hit.lexical is not None and hit.lexical.profile_id == profile
    }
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
        "dense_scores": {m: s for m, s in dense_scored},
        "keyword_ranked": [m for m, _ in kw_scored],
    }
    if idx % 10 == 0:
        print(f"[A] {idx}/{len(queries)} elapsed={time.perf_counter()-t0:.0f}s", flush=True)

(WORK / "frozen_v2_enr_scan_cache.json").write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

# 阶段 C：RRF + 重排
summary8 = {m["memory_id"]: m["summary"] for m in json.loads(
    (WORK / "write_side_enriched_summary.json").read_text(encoding="utf-8"))}
results = {}
t1 = time.perf_counter()
for idx, q in enumerate(queries, 1):
    entry = cache["queries"][q["id"]]
    dense = [m[:8] for m in entry["dense_ranked"][:10]]
    keyword = [m[:8] for m in entry["keyword_ranked"][:10]]
    ranked = [c.memory_id for c in rrf_fuse(dense, keyword, k=20)][:MAX_CANDIDATES]
    pairs = [{"id": mid, "text": q["q"] + " " + summary8[mid]} for mid in ranked]
    if not pairs:
        results[q["id"]] = {"scores": {}}
        continue
    response = httpx.post(RERANK_URL, json={"query": q["q"], "candidates": pairs}, timeout=30.0)
    if response.status_code != 200:
        results[q["id"]] = {"error": f"http {response.status_code}: {response.text[:120]}"}
        continue
    data = response.json()
    results[q["id"]] = {"scores": {row["id"]: row["score"] for row in data["scores"]}}
    if idx % 10 == 0:
        print(f"[C] {idx}/{len(queries)} elapsed={time.perf_counter()-t1:.0f}s", flush=True)

out = WORK / "frozen_v2_enr_rerank_scores_k20_10.json"
out.write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")
n_err = sum(1 for v in results.values() if "error" in v)
n_empty = sum(1 for v in results.values() if not v.get("scores"))
print(f"[done] 80 条完成，错误 {n_err}，空分数 {n_empty} -> {out}")
