# -*- coding: utf-8 -*-
"""任务3：构建扩写版评测集合 gptr_memory_eval_v4_enriched。

7 条目标记忆换用扩写文本，其余 43 条原样；全部重嵌入；写入新集合（原集合不动，可 A/B）。
输出：frozen/work/p26_enriched_texts.json（留档：哪些记忆换了文本）。
"""
import json
import sys
import io
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

from gpt_researcher.memory.memory_models import EpisodicMemoryRecord  # noqa: E402
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore  # noqa: E402

sys.path.insert(0, str(ROOT / "outputs/评测资产/长期情景记忆/v4/scripts"))
import sqlite3  # noqa: E402

DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
OLLAMA_URL = "http://127.0.0.1:11434"
NEW_COLLECTION = "gptr_memory_eval_v4_enriched"

# 7 条目标记忆与文本来源
EXISTING = ["f3b4dbaf", "20854a68", "6393ca22", "e9e148da", "7083fa28"]
DRAFTED = ["b9400a90", "4c54a77d"]

em = {r["memory_id"][:8]: r["enriched_text"] for r in
      json.loads((DEV / "handoff/enriched_memories.json").read_text(encoding="utf-8"))["records"]}
drafts = {r["memory_id"]: r["enriched_text"] for r in
          json.loads((DEV / "p24_fix_work/enrich_drafts.json").read_text(encoding="utf-8"))["records"]}

new_texts = {}
for mid in EXISTING:
    new_texts[mid] = em[mid]
for mid in DRAFTED:
    assert mid in drafts, mid
    new_texts[mid] = drafts[mid]
print("扩写文本字数:", {k: len(v) for k, v in new_texts.items()})

conn = sqlite3.connect(ROOT / "outputs/评测资产/长期情景记忆/v4/scripts/rebuilt_mem_v3_from_qdrant.sqlite3")
rows = conn.execute(
    "SELECT id, scope, query, summary, source_urls, run_id, created_at, last_used_at, use_count, status "
    "FROM episodic_memories").fetchall()
assert len(rows) == 50

records = []
changed = []
for (mid, scope, query, summary, source_urls, run_id, created_at, last_used_at, use_count, status) in rows:
    text = summary
    if mid[:8] in new_texts:
        text = new_texts[mid[:8]]
        changed.append({"memory_id": mid[:8], "old_len": len(summary), "new_len": len(text)})
    records.append(EpisodicMemoryRecord(
        id=mid, scope=scope, query=query, summary=text,
        source_urls=json.loads(source_urls),
        embedding=[0.0] * 1024, embedding_model="ollama:bge-m3",
        embedding_dim=1024, run_id=run_id, summary_hash="pending",
        created_at=datetime.fromisoformat(created_at),
    ))

(WORK / "p26_enriched_texts.json").write_text(json.dumps({
    "note": "任务3扩写：7 条记忆换用扩写文本（5 条复用 p18_g 既有盲扩写、2 条新起草），其余 43 条原样。",
    "targets": {"existing_reuse": EXISTING, "new_draft": DRAFTED},
    "changed": changed,
    "texts": new_texts,
}, ensure_ascii=False, indent=1), encoding="utf-8")
print("换文本记忆:", [(c["memory_id"], c["old_len"], "->", c["new_len"]) for c in changed])

# 重嵌入
t0 = time.perf_counter()
vectors = {}
for i, rec in enumerate(records, 1):
    resp = httpx.post(f"{OLLAMA_URL}/api/embed", json={"model": "bge-m3-cpu", "input": rec.summary}, timeout=60.0)
    resp.raise_for_status()
    vectors[rec.id] = resp.json()["embeddings"][0]
    if i % 10 == 0:
        print(f"[embed] {i}/50 elapsed={time.perf_counter()-t0:.0f}s", flush=True)

store = QdrantEpisodicStore(collection_name=NEW_COLLECTION, url="http://127.0.0.1:6333", vector_size=1024)
for rec in records:
    rec.embedding = vectors[rec.id]
    rec.summary_hash = __import__("hashlib").sha256(rec.summary.encode("utf-8")).hexdigest()
    out = store.upsert(rec)
    if out != "written":
        print("[warn] upsert 返回:", rec.id[:8], out)
print("[done] 新集合写入完成:", NEW_COLLECTION)
count = __import__("httpx").get("http://127.0.0.1:6333/collections/" + NEW_COLLECTION).json()["result"]["points_count"]
print("集合点数:", count)
