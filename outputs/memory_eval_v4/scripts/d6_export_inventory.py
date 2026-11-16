# -*- coding: utf-8 -*-
"""D6-1：导出 50 条评测记忆清单（编号/查询/摘要前段/来源数），用于主题划定。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore  # noqa: E402

STORE = QdrantEpisodicStore(
    collection_name="gptr_memory_eval_v4", url="http://127.0.0.1:6333", vector_size=1024
)


def main() -> None:
    hits = STORE.search_candidates(scope="mem-v3", embedding_model="ollama:bge-m3")
    rows = []
    for hit in hits:
        record = hit.record
        rows.append(
            {
                "memory_id": record.id[:8],
                "query": record.query,
                "summary_head": record.summary[:80],
                "sources": len(record.source_urls),
                "created_at": record.created_at.isoformat(),
            }
        )
    out = Path(__file__).resolve().parent / "memory_inventory.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"exported {len(rows)} memories -> {out}")
    for row in rows:
        print(f"{row['memory_id']} | {row['query'][:44]} | {row['summary_head'][:40]}")


if __name__ == "__main__":
    main()
