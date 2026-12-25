# -*- coding: utf-8 -*-
"""plan/24：把 6 个研究子代理的事实（28 条有来源）建成新记忆，追加到 90 条库。

输入：expansion_batch_v7/themes/*.json（status != 无数据 且有 fact_found 的记录）
写入：data_gap_expanded2/mem_v3_expanded2.sqlite3（原地追加）+ Qdrant 集合 gptr_memory_eval_v4_expanded2
输出：expansion_batch_v7/build_report.json
原则：只建有来源的事实；无来源不建；摘要 = fact_found（不含全局摘要）；去重按 summary_hash。
"""
import hashlib
import io
import json
import os
import sqlite3
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

import httpx

from gpt_researcher.memory.episodic_memory import EpisodicMemoryRecord  # noqa: E402
from gpt_researcher.memory.lexical_profile import build_lexical_data  # noqa: E402
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore  # noqa: E402

DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
THEMES = ROOT / "outputs/评测资产/长期情景记忆/v4/expansion_batch_v7/themes"
COLLECTION = "gptr_memory_eval_v4_expanded2"
QDRANT_URL = "http://127.0.0.1:6333"
OLLAMA_URL = "http://127.0.0.1:11434"
EMBED_MODEL = "bge-m3-cpu"
VECTOR_DIM = 1024
SCOPE = "mem-v3"
EMBED_MODEL_ID = "ollama:bge-m3"

store = QdrantEpisodicStore(collection_name=COLLECTION, url=QDRANT_URL, vector_size=VECTOR_DIM)


def embed(text):
    with httpx.Client(trust_env=False, timeout=60.0) as client:
        resp = client.post(f"{OLLAMA_URL}/api/embed", json={"model": EMBED_MODEL, "input": text})
        resp.raise_for_status()
        return resp.json()["embeddings"][0]


def main():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    existing_hashes = set()
    existing_count = 0
    for r in conn.execute("SELECT summary_hash FROM episodic_memories"):
        existing_hashes.add(r["summary_hash"])
        existing_count += 1
    print(f"[db] 现有 {existing_count} 条记忆")

    added, skipped = [], []
    now = datetime.now(timezone.utc)
    for f in sorted(THEMES.glob("*.json")):
        theme = f.stem
        arr = json.loads(f.read_text(encoding="utf-8"))
        for item in arr:
            if item.get("status") == "无数据" or not item.get("fact_found"):
                skipped.append({"theme": theme, "fact_need": item.get("fact_need", "")[:40], "reason": "no data"})
                continue
            fact = " ".join(str(item["fact_found"]).split())
            s_hash = hashlib.sha256(fact.encode("utf-8")).hexdigest()
            if s_hash in existing_hashes:
                skipped.append({"theme": theme, "fact_need": item.get("fact_need", "")[:40], "reason": "duplicate"})
                continue
            sources = [item.get("url", "")] if item.get("url", "").startswith("http") else []
            if not sources:
                skipped.append({"theme": theme, "fact_need": item.get("fact_need", "")[:40], "reason": "no source_url"})
                continue
            mid = uuid.uuid4().hex
            vector = embed(fact)
            assert len(vector) == VECTOR_DIM
            record = EpisodicMemoryRecord(
                id=mid,
                scope=SCOPE,
                query=item.get("fact_need", ""),
                summary=fact,
                source_urls=sources[:10],
                embedding=vector,
                embedding_model=EMBED_MODEL_ID,
                embedding_dim=VECTOR_DIM,
                run_id=uuid.uuid4().hex,
                summary_hash=s_hash,
                created_at=now,
            )
            lexical = build_lexical_data(record.query, record.summary)
            store.upsert(record, lexical)
            conn.execute(
                "INSERT INTO episodic_memories (id, scope, query, summary, source_urls, embedding, embedding_model, "
                "embedding_dim, run_id, summary_hash, created_at, last_used_at, use_count, status) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, SCOPE, record.query, fact, json.dumps(sources, ensure_ascii=False),
                 __import__("struct").pack(f"<{VECTOR_DIM}f", *vector), EMBED_MODEL_ID, VECTOR_DIM,
                 record.run_id, s_hash, now.isoformat(), None, 0, "active"),
            )
            existing_hashes.add(s_hash)
            added.append({"theme": theme, "memory_id": mid, "confidence": item.get("confidence"),
                          "summary_len": len(fact), "source": item.get("source_name")})
            print(f"[added] {theme} {mid[:8]} conf={item.get('confidence')} len={len(fact)}")
    conn.commit()
    total = conn.execute("SELECT COUNT(*) FROM episodic_memories").fetchone()[0]
    conn.close()
    report = {"total_after": total, "added": len(added), "skipped": skipped, "added_detail": added}
    (ROOT / "outputs/评测资产/长期情景记忆/v4/expansion_batch_v7/build_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[done] 新增 {len(added)} 条，跳过 {len(skipped)} 条，库总量 {total} 条")


if __name__ == "__main__":
    main()
