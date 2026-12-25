# -*- coding: utf-8 -*-
"""第3步：用通用写入流程产出的 50 条重写摘要重建评测集合。

- 只改摘要文本；记忆 ID/来源 URL/scope/run_id/created_at 保持原样。
- 重新嵌入；写入词法 payload（build_lexical_data），与产品写入路径一致。
- 新集合 gptr_memory_eval_v4_crossmem；原集合不动。
"""
import json
import sys
import io
import time
from datetime import datetime
from pathlib import Path

import httpx

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

from gpt_researcher.memory.memory_models import EpisodicMemoryRecord  # noqa: E402
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore  # noqa: E402
from gpt_researcher.memory.lexical_profile import build_lexical_data, lexical_profile_id  # noqa: E402

import sqlite3  # noqa: E402

DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
OLLAMA_URL = "http://127.0.0.1:11434"
NEW_COLLECTION = "gptr_memory_eval_v4_crossmem"

cons = json.loads((WORK / "write_side_salience.json").read_text(encoding="utf-8"))
records = {r["memory_id"]: r for r in cons["records"]}
assert len(records) == 50, len(records)

conn = sqlite3.connect(ROOT / "outputs/评测资产/长期情景记忆/v4/scripts/rebuilt_mem_v3_from_qdrant.sqlite3")
rows = conn.execute(
    "SELECT id, scope, query, summary, source_urls, run_id, created_at FROM episodic_memories").fetchall()
assert len(rows) == 50

summary_out = []
mem_records = []
changed = 0
fallback = 0
for (mid, scope, query, old_summary, source_urls, run_id, created_at) in rows:
    rec = records[mid[:8]]
    new_summary = rec.get("new_summary")
    if rec.get("status") != "ok" or not new_summary or not new_summary.strip():
        new_summary = old_summary
        fallback += 1
    if new_summary != old_summary:
        changed += 1
    summary_out.append({"memory_id": mid[:8], "summary": new_summary})
    mem_records.append((mid, scope, query, new_summary, source_urls, run_id, created_at))

(WORK / "write_side_crossmem_summary.json").write_text(json.dumps(summary_out, ensure_ascii=False, indent=1),
                                              encoding="utf-8")
print(f"[summary] 50 条：changed={changed} fallback={fallback}")

# 重嵌入
vectors = {}
for i, (mid, scope, query, summary, source_urls, run_id, created_at) in enumerate(mem_records, 1):
    resp = httpx.post(f"{OLLAMA_URL}/api/embed", json={"model": "bge-m3-cpu", "input": summary}, timeout=120.0)
    resp.raise_for_status()
    vectors[mid] = resp.json()["embeddings"][0]
    if i % 10 == 0:
        print(f"[embed] {i}/50", flush=True)

store = QdrantEpisodicStore(collection_name=NEW_COLLECTION, url="http://127.0.0.1:6333", vector_size=1024)
for (mid, scope, query, summary, source_urls, run_id, created_at) in mem_records:
    lexical = build_lexical_data(query, summary)
    rec = EpisodicMemoryRecord(
        id=mid, scope=scope, query=query, summary=summary,
        source_urls=json.loads(source_urls),
        embedding=vectors[mid], embedding_model="ollama:bge-m3",
        embedding_dim=1024, run_id=run_id,
        summary_hash=__import__("hashlib").sha256(summary.encode("utf-8")).hexdigest(),
        created_at=datetime.fromisoformat(created_at),
    )
    out = store.upsert(rec, lexical)
    if out != "written":
        print("[warn] upsert:", mid[:8], out)
count = httpx.get(f"http://127.0.0.1:6333/collections/{NEW_COLLECTION}").json()["result"]["points_count"]
print(f"[done] {NEW_COLLECTION} points={count} profile={lexical_profile_id()}")
