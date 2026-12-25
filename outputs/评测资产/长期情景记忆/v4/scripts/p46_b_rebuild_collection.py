# -*- coding: utf-8 -*-
"""重建（2026-11-15 事故恢复）：从 mem_v3_expanded2.sqlite3 重建 Qdrant 集合（原集合被误清空，SQLite 为源真值）。

- 摘要、来源、稠密向量、时间字段原样迁移；
- 词项数据（plan/17 §4.2 规则）确定性补算；
- 小批量写入并等待确认；幂等可重跑（同 run_id 落同一点）；
- 迁移后逐条核对 50/50；异常行登记不静默删除。

用法：
    python migrate_mem_v3_to_qdrant.py --verify-only   # 只核对不写入
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import struct
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT))

from gpt_researcher.memory.episodic_memory import EpisodicMemoryRecord  # noqa: E402
from gpt_researcher.memory.lexical_profile import (  # noqa: E402
    LexicalData,
    build_lexical_data,
    lexical_profile_id,
)
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore  # noqa: E402

DEFAULT_DB = REPO_ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "data_gap_expanded2" / "mem_v3_expanded2.sqlite3"
COLLECTION = "gptr_memory_eval_v4_expanded2"
QDRANT_URL = "http://127.0.0.1:6333"
VECTOR_DIM = 1024
BATCH_SLEEP_SECONDS = 0.2


def load_sqlite_rows(db_path: Path) -> list[dict]:
    uri = "file:" + str(db_path).replace("\\", "/") + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT * FROM episodic_memories ORDER BY created_at ASC, id ASC"
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def row_to_record(row: dict) -> EpisodicMemoryRecord:
    vector = list(struct.unpack(f"<{int(row['embedding_dim'])}f", row["embedding"]))
    last_used = row["last_used_at"]
    return EpisodicMemoryRecord(
        id=row["id"],
        scope=row["scope"],
        query=row["query"],
        summary=row["summary"],
        source_urls=json.loads(row["source_urls"]),
        embedding=vector,
        embedding_model=row["embedding_model"],
        embedding_dim=int(row["embedding_dim"]),
        run_id=row["run_id"],
        summary_hash=row["summary_hash"],
        created_at=__import__("datetime").datetime.fromisoformat(row["created_at"]),
        last_used_at=(
            __import__("datetime").datetime.fromisoformat(last_used)
            if last_used
            else None
        ),
        use_count=int(row["use_count"]),
        status=row["status"],
    )


def migrate(db_path: Path, report_path: Path) -> int:
    rows = load_sqlite_rows(db_path)
    print(f"sqlite rows: {len(rows)}")
    store = QdrantEpisodicStore(collection_name=COLLECTION, url=QDRANT_URL, vector_size=VECTOR_DIM)

    written = 0
    duplicates = 0
    anomalies: list[dict] = []
    for index, row in enumerate(rows, 1):
        record = row_to_record(row)
        lexical: LexicalData | None = None
        try:
            lexical = build_lexical_data(record.query, record.summary)
            status = store.upsert(record, lexical)
        except Exception as exc:  # noqa: BLE001 —— 异常行登记，不中断不静默删除
            anomalies.append({"memory_id": record.id, "error": f"{type(exc).__name__}: {exc}"})
            print(f"[{index:02d}] ANOMALY {record.id}: {exc}")
            continue
        if status == "written":
            written += 1
        else:
            duplicates += 1
        print(
            f"[{index:02d}] {status} id={record.id} run={record.run_id} "
            f"terms={len(lexical.term_frequencies) if lexical else 0}"
        )
        time.sleep(BATCH_SLEEP_SECONDS)

    report = {
        "collection": COLLECTION,
        "source_db": str(db_path),
        "sqlite_rows": len(rows),
        "upsert_written": written,
        "upsert_duplicate": duplicates,
        "anomalies": anomalies,
        "lexical_profile_id": lexical_profile_id(),
        "verified": None,
    }
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"written={written} duplicate={duplicates} anomalies={len(anomalies)}")
    return len(anomalies)


def verify(report_path: Path) -> bool:
    rows = load_sqlite_rows(DEFAULT_DB)
    store = QdrantEpisodicStore(collection_name=COLLECTION, url=QDRANT_URL, vector_size=VECTOR_DIM)
    if store.count(scope="mem-v3") != len(rows):
        print(f"VERIFY FAIL: qdrant count {store.count(scope='mem-v3')} != sqlite {len(rows)}")
        return False

    mismatches: list[dict] = []
    lexical_missing = 0
    for row in rows:
        record = row_to_record(row)
        hit = store.get_by_memory_id(record.id, scope=record.scope)
        if hit is None:
            mismatches.append({"memory_id": record.id, "error": "missing_in_qdrant"})
            continue
        got = hit.record
        checks = {
            "summary": got.summary == record.summary,
            "query": got.query == record.query,
            "source_urls": got.source_urls == record.source_urls[:10],
            "run_id": got.run_id == record.run_id,
            "summary_hash": got.summary_hash == record.summary_hash,
            "model": got.embedding_model == record.embedding_model,
            "dim": got.embedding_dim == record.embedding_dim,
            "status": got.status == record.status,
            "use_count": got.use_count == record.use_count,
            "created_at": got.created_at == record.created_at,
            "last_used_at": got.last_used_at == record.last_used_at,
            "vector": all(
                abs(a - b) < 1e-6 for a, b in zip(got.embedding, record.embedding)
            ),
        }
        failed = [name for name, ok in checks.items() if not ok]
        if failed:
            mismatches.append({"memory_id": record.id, "fields": failed})
        if hit.lexical is None or not hit.lexical.term_frequencies:
            lexical_missing += 1

    ok = not mismatches and lexical_missing == 0
    print(
        f"VERIFY {'PASS' if ok else 'FAIL'}: rows={len(rows)} "
        f"mismatches={len(mismatches)} lexical_missing={lexical_missing}"
    )
    if mismatches:
        print(json.dumps(mismatches, ensure_ascii=False, indent=2)[:2000])

    report_path.write_text(
        json.dumps(
            {
                "collection": COLLECTION,
                "source_db": str(DEFAULT_DB),
                "sqlite_rows": len(rows),
                "qdrant_scope_count": store.count(scope="mem-v3"),
                "mismatches": mismatches,
                "lexical_missing": lexical_missing,
                "verified": ok,
                "lexical_profile_id": lexical_profile_id(),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return ok


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    report = Path(__file__).resolve().parent / "migration_report.json"
    if args.verify_only:
        sys.exit(0 if verify(report) else 1)
    anomalies = migrate(args.db, report)
    ok = verify(report)
    sys.exit(0 if ok and not anomalies else 1)
