# -*- coding: utf-8 -*-
"""把 89 条 expanded2 记忆同步到服务端 Qdrant 集合。"""
import json, os, sqlite3, struct, sys
from datetime import datetime
from pathlib import Path
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
sys.path.insert(0, r"E:\GPT Researcher")
from gpt_researcher.memory.episodic_memory import EpisodicMemoryRecord
from gpt_researcher.memory.lexical_profile import build_lexical_data
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore

ROOT = Path(r"E:\GPT Researcher")
DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
COLLECTION = "gptr_memory_eval_v4_expanded2"
store = QdrantEpisodicStore(collection_name=COLLECTION, url="http://127.0.0.1:6333", vector_size=1024)
try:
    store._client.delete_collection(collection_name=COLLECTION)
except Exception:
    pass
conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
rows = [dict(r) for r in conn.execute("SELECT * FROM episodic_memories ORDER BY created_at, id")]
conn.close()
n = 0
for row in rows:
    rec = EpisodicMemoryRecord(
        id=row["id"], scope=row["scope"], query=row["query"], summary=row["summary"],
        source_urls=json.loads(row["source_urls"]),
        embedding=list(struct.unpack(f"<{int(row['embedding_dim'])}f", row["embedding"])),
        embedding_model=row["embedding_model"], embedding_dim=int(row["embedding_dim"]),
        run_id=row["run_id"], summary_hash=row["summary_hash"],
        created_at=datetime.fromisoformat(row["created_at"]),
        last_used_at=datetime.fromisoformat(row["last_used_at"]) if row["last_used_at"] else None,
        use_count=int(row["use_count"]), status=row["status"],
    )
    assert store.upsert(rec, build_lexical_data(rec.query, rec.summary)) == "written"
    n += 1
print("upserted", n, "count", store.count(scope="mem-v3"))
