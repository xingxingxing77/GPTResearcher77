# -*- coding: utf-8 -*-
"""方向 A 第 5 步：6 条定向补写的检索验证（基线集合 vs 处理集合）。

只验证“目标记忆是否被检索到、重排是否进前 5”，不跑判定/选择器，不改任何库。
输出：data_gap_treatment/probe_report.json / .md
"""
import json
import os
import sys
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

DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
FROZEN = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen"
OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_treatment"
QDRANT_URL = "http://127.0.0.1:6333"
OLLAMA_URL = "http://127.0.0.1:11434"
RERANK_URL = "http://127.0.0.1:8081/rerank"
SCOPE = "mem-v3"
MODEL_ID = "ollama:bge-m3"

TARGETS = {
    "F008": "0254252e",
    "F023": "7a86cd9d",
    "F036": "94212604",
    "D151": "056ab5eb",
    "D131": "39575602",
    "D054": "24d59f36",
}
COLLECTIONS = {
    "baseline": "gptr_memory_eval_v4",
    "treatment": "gptr_memory_eval_v4_datagap",
}


def load_queries():
    out = {}
    dev = json.loads((DEV / "dev_set_v2.json").read_text(encoding="utf-8"))
    for q in dev["queries"]:
        if q["id"] in TARGETS:
            out[q["id"]] = {"query": q["q"], "dataset": "dev_set_v2"}
    frozen = json.loads((FROZEN / "frozen_set_v2.json").read_text(encoding="utf-8"))
    for q in frozen["queries"]:
        if q["id"] in TARGETS:
            out[q["id"]] = {"query": q["q"], "dataset": "frozen_set_v2"}
    assert len(out) == 6, out
    return out


def client():
    return httpx.Client(trust_env=False, timeout=60.0)


def retrieve(collection, query):
    with client() as c:
        resp = c.post(f"{OLLAMA_URL}/api/embed", json={"model": "bge-m3-cpu", "input": query})
        resp.raise_for_status()
        vector = resp.json()["embeddings"][0]
    store = QdrantEpisodicStore(collection_name=collection, url=QDRANT_URL, vector_size=1024)
    now = datetime.now(timezone.utc)
    snap = store.snapshot_for_recall(scope=SCOPE, embedding_model=MODEL_ID, query_vector=vector, dense_limit=50)
    dense = sorted(((r.id, cos * _freshness(r, now)) for r, cos in snap.dense if cos * _freshness(r, now) >= 0.45), key=lambda x: (-x[1], x[0]))[:10]
    profile = lexical_profile_id()
    docs = {h.record.id: h.lexical for h in snap.candidates if h.lexical and h.lexical.profile_id == profile}
    recs = {h.record.id: h.record for h in snap.candidates}
    kw = []
    for mid, raw in BM25Index(docs).scores(query).items():
        rec = recs.get(mid)
        if rec:
            kw.append((mid, raw * _freshness(rec, now)))
    kw.sort(key=lambda x: (-x[1], x[0]))
    kw = kw[:10]
    fused = [x.memory_id for x in rrf_fuse([m for m, _ in dense], [m for m, _ in kw], k=20)][:20]
    by_id = {r.id: r for r in recs.values()}
    # Qdrant snapshot candidates may not include all dense ids? build from snap candidates + dense records
    for r, _ in snap.dense:
        by_id.setdefault(r.id, r)
    pairs = [{"id": mid, "text": query + " " + by_id[mid].summary} for mid in fused if mid in by_id]
    reranked = []
    if pairs:
        with client() as c:
            resp = c.post(RERANK_URL, json={"query": query, "candidates": pairs})
            resp.raise_for_status()
            scores = {row["id"]: row["score"] for row in resp.json()["scores"]}
        reranked = sorted(scores.items(), key=lambda x: (-x[1], x[0]))[:5]
    return {
        "dense_top10": [m[:8] for m, _ in dense],
        "keyword_top10": [m[:8] for m, _ in kw],
        "rrf_top20": [m[:8] for m in fused],
        "rerank_top5": [[m[:8], round(s, 4)] for m, s in reranked],
        "summaries": {m[:8]: by_id[m].summary for m in fused if m in by_id},
    }


def main():
    queries = load_queries()
    out = {"targets": TARGETS, "collections": COLLECTIONS, "results": {}}
    for qid, meta in queries.items():
        out["results"][qid] = {"query": meta["query"], "dataset": meta["dataset"], "arms": {}}
        for arm, collection in COLLECTIONS.items():
            res = retrieve(collection, meta["query"])
            target = TARGETS[qid]
            res["target_prefix"] = target
            res["target_in_dense"] = target in res["dense_top10"]
            res["target_in_rrf"] = target in res["rrf_top20"]
            res["target_rerank"] = dict(res["rerank_top5"]).get(target)
            res["target_summary"] = res["summaries"].get(target, "")
            out["results"][qid]["arms"][arm] = res
            print(qid, arm, "dense", res["target_in_dense"], "rrf", res["target_in_rrf"], "rerank", res["target_rerank"])
    (OUT / "probe_report.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    md = ["# 6 条定向补写的检索验证（基线 vs 处理）", "", "| 查询 | 集合 | 目标记忆 | dense 前10 | RRF 前20 | 重排前5 | 目标重排分 |", "|---|---|---|---|---|---:|---:|"]
    for qid, r in out["results"].items():
        for arm in ("baseline", "treatment"):
            a = r["arms"][arm]
            md.append(
                f"| {qid} | {arm} | {a['target_prefix']} | {'是' if a['target_in_dense'] else '否'} | "
                f"{'是' if a['target_in_rrf'] else '否'} | {'是' if a['target_rerank'] is not None else '否'} | "
                f"{a['target_rerank'] if a['target_rerank'] is not None else '—'} |"
            )
    md += ["", "## 目标记忆摘要（处理组）", ""]
    for qid, r in out["results"].items():
        md.append(f"### {qid} {r['query']}")
        md.append("")
        md.append(r["arms"]["treatment"]["target_summary"])
        md.append("")
    (OUT / "probe_report.md").write_text("\n".join(md), encoding="utf-8")
    print("written", OUT / "probe_report.md")


if __name__ == "__main__":
    main()
