# -*- coding: utf-8 -*-
"""人工题材料包（plan/26 §4）：从 SQLite 导出 123 条记忆摘要（含来源链接）供真人出题。

输出：human_questions/记忆摘要包-123条-2026-11-15.json
真人出题说明与模板由独立文件交付（不在此脚本生成，便于人工直接编辑）。
"""
import hashlib
import io
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
DB = ROOT / "outputs/memory_eval_v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
OUT = ROOT / "outputs/memory_eval_v4/human_questions/记忆摘要包-123条-2026-11-15.json"

con = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
con.row_factory = sqlite3.Row
rows = con.execute("SELECT id, query, summary, source_urls, status, created_at FROM episodic_memories ORDER BY created_at, id").fetchall()
con.close()

memories = []
for r in rows:
    urls = r["source_urls"]
    try:
        urls = json.loads(urls) if isinstance(urls, str) and urls.strip() else []
    except Exception:
        urls = [urls] if urls else []
    if isinstance(urls, str):
        urls = [urls]
    memories.append({
        "memory_id": r["id"][:8],
        "own_query": r["query"],
        "summary": r["summary"],
        "source_urls": urls,
    })

assert len(memories) == 123, len(memories)
doc = {
    "comment": "人工出题材料包（plan/26）：123 条记忆摘要 + 来源链接。出题者建议先读出题说明，只依据本包内容出题，不要查看评测报告/计划/冻结集文件。",
    "exported_at": datetime.now(timezone.utc).isoformat(),
    "source_db_sha256": hashlib.sha256(DB.read_bytes()).hexdigest(),
    "memories": memories,
}
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"[OK] 导出 {len(memories)} 条 → {OUT}")
