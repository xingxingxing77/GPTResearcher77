# -*- coding: utf-8 -*-
"""D6-5 阶段 A+B：无重排候选诊断与离线参数扫描。

阶段 A：对 200 条开发查询计算 稠密排名（余弦×新鲜度≥0.45）+ BM25 排名，落盘缓存。
阶段 B：离线扫描 RRF k ∈ {10,20,60} × 两路候选数 ∈ {5,10,20} 的预重排指标，
        输出配置对比表，供选择 ≤3 个混合候选 + 1 个稠密基线进入重排复核。

指标口径（§5.2 开发版）：direct 命中算正确；partial 不算正确不计误召回；
irrelevant 查询返回≥1条计误召回（查询级）；覆盖分按 1/log2(j+1)，理想分母为池内 direct 数（≤5）。
"""

from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT))

from gpt_researcher.memory.bm25_scorer import BM25Index  # noqa: E402
from gpt_researcher.memory.episodic_memory import _freshness  # noqa: E402
from gpt_researcher.memory.lexical_profile import lexical_profile_id  # noqa: E402
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore  # noqa: E402

QDRANT_URL = "http://127.0.0.1:6333"
OLLAMA_URL = "http://127.0.0.1:11434"
EVAL_COLLECTION = "gptr_memory_eval_v4"
SCOPE = "mem-v3"
MODEL_ID = "ollama:bge-m3"
DENSE_LIMIT = 50
DENSE_THRESHOLD = 0.45
DEV_DIR = Path(__file__).resolve().parent.parent / "dev"
CACHE = DEV_DIR / "scan_cache.json"


def embed_query(text: str) -> list[float]:
    response = httpx.post(
        f"{OLLAMA_URL}/api/embed",
        json={"model": "bge-m3-cpu", "input": text},
        timeout=30.0,
    )
    response.raise_for_status()
    return response.json()["embeddings"][0]


def phase_a() -> dict:
    dev = json.loads((DEV_DIR / "dev_set_draft.json").read_text(encoding="utf-8"))
    queries = dev["queries"]
    store = QdrantEpisodicStore(
        collection_name=EVAL_COLLECTION, url=QDRANT_URL, vector_size=1024
    )
    now = datetime.now(timezone.utc)
    profile = lexical_profile_id()
    cache = {"generated_at": now.isoformat(), "profile": profile, "queries": {}}
    started = time.perf_counter()
    for index, q in enumerate(queries, 1):
        vector = embed_query(q["q"])
        snapshot = store.snapshot_for_recall(
            scope=SCOPE,
            embedding_model=MODEL_ID,
            query_vector=vector,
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
        kw_scored = []
        for memory_id, raw in bm25.scores(q["q"]).items():
            record = next((h.record for h in snapshot.candidates if h.record.id == memory_id), None)
            if record is None:
                continue
            kw_scored.append((memory_id, raw * _freshness(record, now)))
        kw_scored.sort(key=lambda item: (-item[1], item[0]))

        truncated = len(snapshot.dense) == DENSE_LIMIT and min(
            c for _r, c in snapshot.dense
        ) >= DENSE_THRESHOLD
        cache["queries"][q["id"]] = {
            "dense_ranked": [memory_id for memory_id, _ in dense_scored],
            "dense_scores": {memory_id: score for memory_id, score in dense_scored},
            "keyword_ranked": [memory_id for memory_id, _ in kw_scored],
            "dense_truncated_flag": bool(truncated),
        }
        if index % 20 == 0:
            print(f"[A] {index}/{len(queries)} elapsed={time.perf_counter()-started:.0f}s", flush=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    print(f"[A] done in {time.perf_counter()-started:.0f}s -> {CACHE.name}")
    return cache


def rrf_fuse(dense, keyword, k):
    scores = {}
    for rank, mid in enumerate(dense, 1):
        scores[mid] = scores.get(mid, 0.0) + 1.0 / (k + rank)
    for rank, mid in enumerate(keyword, 1):
        scores[mid] = scores.get(mid, 0.0) + 1.0 / (k + rank)
    dense_pos = {m: i for i, m in enumerate(dense, 1)}
    kw_pos = {m: i for i, m in enumerate(keyword, 1)}
    fused = sorted(
        scores,
        key=lambda m: (
            -scores[m],
            dense_pos.get(m, 10**9),
            kw_pos.get(m, 10**9),
            m,
        ),
    )
    return fused


def metrics_for(fused_by_query, dev, pool_direct):
    p5_correct = p5_total = 0
    hit_hits = hit_total = 0
    cov_num = cov_den = 0.0
    irrelevant_returns = 0
    irrelevant_total = 0
    per_query = {}
    for q in dev["queries"]:
        fused = [m[:8] for m in fused_by_query[q["id"]][:5]]
        label = q["label"]
        if label == "irrelevant":
            irrelevant_total += 1
            if fused:
                irrelevant_returns += 1
            per_query[q["id"]] = {"fused": fused, "flags": []}
            continue
        if label == "direct":
            hit_total += 1
            ideal = min(len(pool_direct[q["theme"]]), 5)
        else:
            ideal = 0
        correct = [m for m in fused if m in set(q.get("evidence", []))]
        cov = 0.0
        for j, m in enumerate(fused, 1):
            if m in set(q.get("evidence", [])):
                cov += 1.0 / math.log2(j + 1)
        if label == "direct":
            cov_num += cov
            cov_den += ideal
            if correct:
                hit_hits += 1
        p5_correct += len(correct)
        p5_total += len(fused)
        per_query[q["id"]] = {"fused": fused, "cov": cov}
    return {
        "p5_precision": round(p5_correct / p5_total, 4) if p5_total else None,
        "hit_rate": round(hit_hits / hit_total, 4) if hit_total else None,
        "coverage": round(cov_num / cov_den, 4) if cov_den else None,
        "irrelevant_recall_rate": (
            round(irrelevant_returns / irrelevant_total, 4) if irrelevant_total else None
        ),
        "irrelevant_returns": irrelevant_returns,
    }


def phase_b(cache: dict) -> None:
    dev = json.loads((DEV_DIR / "dev_set_draft.json").read_text(encoding="utf-8"))
    matrix = json.loads((DEV_DIR / "theme_matrix_draft.json").read_text(encoding="utf-8"))
    theme_of_memory = {}
    pool_direct = {}
    for theme in matrix["themes"]:
        for mid in theme["memories"]:
            theme_of_memory[mid] = theme["id"]
        pool_direct[theme["id"]] = list(theme["memories"])

    results = []
    for k in (10, 20, 60):
        for per_path in (5, 10, 20):
            fused_by_query = {}
            for q in dev["queries"]:
                entry = cache["queries"][q["id"]]
                dense = entry["dense_ranked"][:per_path]
                keyword = entry["keyword_ranked"][:per_path]
                fused_by_query[q["id"]] = rrf_fuse(dense, keyword, k)
            m = metrics_for(fused_by_query, dev, pool_direct)
            results.append({"k": k, "per_path": per_path, **m})
            print(f"k={k:>2} per_path={per_path:>2} | p5={m['p5_precision']} hit={m['hit_rate']} cov={m['coverage']} irr={m['irrelevant_recall_rate']}({m['irrelevant_returns']}/60)", flush=True)

    # 稠密基线（无关键词路，无重排）预重排指标
    fused_by_query = {
        q["id"]: cache["queries"][q["id"]]["dense_ranked"] for q in dev["queries"]
    }
    dense_m = metrics_for(fused_by_query, dev, pool_direct)
    print(f" dense-only pre-rerank | p5={dense_m['p5_precision']} hit={dense_m['hit_rate']} cov={dense_m['coverage']} irr={dense_m['irrelevant_recall_rate']}", flush=True)

    out = DEV_DIR / "scan_results_phaseB.json"
    out.write_text(
        json.dumps({"configs": results, "dense_pre_rerank": dense_m}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(f"[B] -> {out.name}")


if __name__ == "__main__":
    if CACHE.exists():
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
        print(f"[A] loaded cache ({len(cache['queries'])} queries)")
    else:
        cache = phase_a()
    phase_b(cache)
