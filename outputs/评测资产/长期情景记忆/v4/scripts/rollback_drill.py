# -*- coding: utf-8 -*-
"""D3 回滚演练：从 Qdrant 全量导出重建 SQLite 副本，并验证删除/新增可回放。

Part A：导出 gptr_memory_eval_v4 全量 50 点 → 重建 SQLite → 与 mem_v3 逐字段比对；
Part B：在一次性测试集合上演示删除与新增的回放（不触碰评测与正式数据）。

注意：回滚只恢复"当时导出的状态"。若导出后 Qdrant 又有新写入，必须重新导出
（plan/17 §6.4：回滚必须包括迁移后的新数据，不能只开旧备份）。
"""

from __future__ import annotations

import json
import sqlite3
import struct
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT))

from qdrant_client import QdrantClient  # noqa: E402
from qdrant_client.http import models as rest  # noqa: E402

from gpt_researcher.memory.episodic_memory import EpisodicMemoryRecord  # noqa: E402
from gpt_researcher.memory.qdrant_store import (  # noqa: E402
    QdrantEpisodicStore,
    deterministic_point_id,
)

QDRANT_URL = "http://127.0.0.1:6333"
EVAL_COLLECTION = "gptr_memory_eval_v4"
MEM_V3_DB = REPO_ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v3" / "mem_v3.sqlite3"
SCHEMA = """
CREATE TABLE IF NOT EXISTS episodic_memories (
    id              TEXT PRIMARY KEY,
    scope           TEXT NOT NULL,
    query           TEXT NOT NULL,
    summary         TEXT NOT NULL,
    source_urls     TEXT NOT NULL,
    embedding       BLOB NOT NULL,
    embedding_model TEXT NOT NULL,
    embedding_dim   INTEGER NOT NULL,
    run_id          TEXT NOT NULL,
    summary_hash    TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    last_used_at    TEXT,
    use_count       INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'active',
    UNIQUE(scope, run_id),
    UNIQUE(scope, summary_hash)
);
"""


def export_scope(collection: str, scope: str) -> list[dict]:
    client = QdrantClient(url=QDRANT_URL, timeout=5.0)
    rows: list[dict] = []
    offset = None
    while True:
        points, offset = client.scroll(
            collection_name=collection,
            scroll_filter=rest.Filter(
                must=[rest.FieldCondition(key="scope", match=rest.MatchValue(value=scope))]
            ),
            limit=100,
            offset=offset,
            with_payload=True,
            with_vectors=True,
        )
        for point in points:
            payload = dict(point.payload or {})
            rows.append(payload | {"__vector": list(point.vector or [])})
        if offset is None:
            break
    rows.sort(key=lambda row: (row["created_at"], row["memory_id"]))
    return rows


def rebuild_sqlite(rows: list[dict], target_path: Path, vector_size: int) -> None:
    if target_path.exists():
        target_path.unlink()
    conn = sqlite3.connect(target_path)
    try:
        conn.executescript(SCHEMA)
        for row in rows:
            conn.execute(
                "INSERT INTO episodic_memories (id, scope, query, summary, source_urls,"
                " embedding, embedding_model, embedding_dim, run_id, summary_hash,"
                " created_at, last_used_at, use_count, status)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    row["memory_id"],
                    row["scope"],
                    row["query"],
                    row["summary"],
                    json.dumps(row["source_urls"], ensure_ascii=False),
                    struct.pack(f"<{vector_size}f", *row["__vector"]),
                    row["embedding_model"],
                    row["embedding_dim"],
                    row["run_id"],
                    row["summary_hash"],
                    row["created_at"],
                    row["last_used_at"],
                    row["use_count"],
                    row["status"],
                ),
            )
        conn.commit()
    finally:
        conn.close()


def compare_with_mem_v3(rebuilt_path: Path) -> list[dict]:
    def load(path: Path) -> dict[str, dict]:
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        try:
            return {
                row["id"]: dict(row)
                for row in conn.execute("SELECT * FROM episodic_memories")
            }
        finally:
            conn.close()

    src = load(MEM_V3_DB)
    rebuilt = load(rebuilt_path)
    problems: list[dict] = []
    for memory_id, old in src.items():
        if memory_id not in rebuilt:
            problems.append({"memory_id": memory_id, "error": "missing_in_rebuilt"})
            continue
        new = rebuilt[memory_id]
        for field in ("scope", "query", "summary", "source_urls", "embedding_model",
                      "embedding_dim", "run_id", "summary_hash", "created_at",
                      "last_used_at", "use_count", "status"):
            if old[field] != new[field]:
                problems.append({"memory_id": memory_id, "field": field})
        if old["embedding"] != new["embedding"]:
            problems.append({"memory_id": memory_id, "field": "embedding_bytes"})
    return problems


def part_a() -> bool:
    out_dir = Path(__file__).resolve().parent
    rows = export_scope(EVAL_COLLECTION, "mem-v3")
    print(f"part A: exported {len(rows)} points from {EVAL_COLLECTION}")
    rebuilt = out_dir / "rebuilt_mem_v3_from_qdrant.sqlite3"
    rebuild_sqlite(rows, rebuilt, 1024)
    problems = compare_with_mem_v3(rebuilt)
    print(f"part A: field comparison problems = {len(problems)}")
    return len(rows) == 50 and not problems


def part_b() -> bool:
    store = QdrantEpisodicStore(
        collection_name="gptr-test-replay-drill", url=QDRANT_URL, vector_size=4
    )
    scope = "replay-drill"

    def record(memory_id: str, run_id: str, values: list[float]) -> EpisodicMemoryRecord:
        return EpisodicMemoryRecord(
            id=memory_id, scope=scope, query=f"q-{memory_id}", summary=f"s-{memory_id}",
            source_urls=[f"https://example.com/{memory_id}"], embedding=values,
            embedding_model="test:vec", embedding_dim=4, run_id=run_id,
            summary_hash=f"h-{memory_id}", created_at=datetime.now(),
        )

    store.delete_scope(scope)
    store.upsert(record("A", "r-a", [1.0, 0.0, 0.0, 0.0]))
    store.upsert(record("B", "r-b", [0.0, 1.0, 0.0, 0.0]))
    rows1 = export_scope("gptr-test-replay-drill", scope)
    assert len(rows1) == 2, f"expect 2, got {len(rows1)}"

    store.delete_scope(scope)  # 删除 A、B
    store.upsert(record("B", "r-b", [0.0, 1.0, 0.0, 0.0]))  # 回放：B 重新写入
    store.upsert(record("C", "r-c", [0.0, 0.0, 1.0, 0.0]))  # 回放：新增 C
    rows2 = export_scope("gptr-test-replay-drill", scope)
    ids2 = sorted(row["memory_id"] for row in rows2)
    store.delete_scope(scope)  # 清理一次性集合数据
    print(f"part B: replay after delete+add -> {ids2}")
    return ids2 == ["B", "C"]


if __name__ == "__main__":
    ok_a = part_a()
    ok_b = part_b()
    print(f"ROLLBACK DRILL {'PASS' if ok_a and ok_b else 'FAIL'} (partA={ok_a} partB={ok_b})")
    sys.exit(0 if ok_a and ok_b else 1)
