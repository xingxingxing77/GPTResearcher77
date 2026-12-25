# -*- coding: utf-8 -*-
"""方向 A 第 7 步：5 条扩语料查询的检索验证（基线 50 vs 扩展 55）。

输出：data_gap_expanded/probe_report.json / .md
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

FROZEN = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen"
OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded"
QDRANT_URL = "http://127.0.0.1:6333"
OLLAMA_URL = "http://127.0.0.1:11434"
RERANK_URL = "http://127.0.0.1:8081/rerank"
SCOPE = "mem-v3"
MODEL_ID = "ollama:bge-m3"

TARGETS = {
    "F029": "c824f385",
    "F044": "07c4e212",
    "F055": "fbc096a3",
    "F060": "f8a7729f",
    "F069": "06f6414b",
}
COLLECTIONS = {"baseline": "gptr_memory_eval_v4", "expanded": "gptr_memory_eval_v4_expanded"}


def load_queries():
    d = json.loads((FROZEN / "frozen_set_v2.json").read_text(encoding="utf-8"))
    return {q["id"]: q["q"] for q in d["queries"] if q["id"] in TARGETS}


def retrieve(collection, query):
    with httpx.Client(trust_env=False, timeout=60.0) as c:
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
    for r, _ in snap.dense:
        recs.setdefault(r.id, r)
    kw = []
    for mid, raw in BM25Index(docs).scores(query).items():
        rec = recs.get(mid)
        if rec:
            kw.append((mid, raw * _freshness(rec, now)))
    kw.sort(key=lambda x: (-x[1], x[0]))
    kw = kw[:10]
    fused = [x.memory_id for x in rrf_fuse([m for m, _ in dense], [m for m, _ in kw], k=20)][:20]
    pairs = [{"id": mid, "text": query + " " + recs[mid].summary} for mid in fused if mid in recs]
    reranked = []
    if pairs:
        with httpx.Client(trust_env=False, timeout=60.0) as c:
            resp = c.post(RERANK_URL, json={"query": query, "candidates": pairs})
            resp.raise_for_status()
            scores = {row["id"]: row["score"] for row in resp.json()["scores"]}
        reranked = sorted(scores.items(), key=lambda x: (-x[1], x[0]))[:5]
    return {
        "dense_top10": [m[:8] for m, _ in dense],
        "keyword_top10": [m[:8] for m, _ in kw],
        "rrf_top20": [m[:8] for m in fused],
        "rerank_top5": [[m[:8], round(s, 4)] for m, s in reranked],
        "summaries": {m[:8]: recs[m].summary for m in fused if m in recs},
    }


def main():
    queries = load_queries()
    out = {"targets": TARGETS, "results": {}}
    for qid, q in queries.items():
        out["results"][qid] = {"query": q, "arms": {}}
        for arm, collection in COLLECTIONS.items():
            res = retrieve(collection, q)
            target = TARGETS[qid]
            res["target_in_dense"] = target in res["dense_top10"]
            res["target_in_rrf"] = target in res["rrf_top20"]
            res["target_rerank"] = dict(res["rerank_top5"]).get(target)
            res["target_summary"] = res["summaries"].get(target, "")
            out["results"][qid]["arms"][arm] = res
            print(qid, arm, "dense", res["target_in_dense"], "rrf", res["target_in_rrf"], "rerank", res["target_rerank"])
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "probe_report.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    md = ["# 5 条扩语料查询的检索验证（基线 50 vs 扩展 55）", "", "| 查询 | 集合 | 目标记忆 | dense 前10 | RRF 前20 | 重排前5 | 目标重排分 |", "|---|---|---|---|---|---:|---:|"]
    for qid, r in out["results"].items():
        for arm in ("baseline", "expanded"):
            a = r["arms"][arm]
            md.append(f"| {qid} | {arm} | {TARGETS[qid]} | {'是' if a['target_in_dense'] else '否'} | {'是' if a['target_in_rrf'] else '否'} | {'是' if a['target_rerank'] is not None else '否'} | {a['target_rerank'] if a['target_rerank'] is not None else '—'} |")
    md += ["", "## 扩展组目标摘要", ""]
    for qid, r in out["results"].items():
        md.append(f"### {qid} {r['query']}")
        md.append("")
        md.append(r["arms"]["expanded"]["target_summary"][:1200])
        md.append("")
    (OUT / "probe_report.md").write_text("\n".join(md), encoding="utf-8")
    print("written", OUT / "probe_report.md")


if __name__ == "__main__":
    main()
