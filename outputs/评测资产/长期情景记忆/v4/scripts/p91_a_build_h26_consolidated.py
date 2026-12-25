# -*- coding: utf-8 -*-
"""H26 合并记忆：把“两家机构 + 生效日 + 资本/储备门槛”装进同一条，补机构上下文缺口。"""
import hashlib
import io
import json
import os
import re
import sqlite3
import struct
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

import httpx

from gpt_researcher.memory.episodic_memory import EpisodicMemoryRecord
from gpt_researcher.memory.lexical_profile import build_lexical_data
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore

DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded3/mem_v3_expanded3.sqlite3"
COLL = "gptr_memory_eval_v4_expanded3"
QDRANT = "http://127.0.0.1:6333"
OLLAMA = "http://127.0.0.1:11434"
DIM = 1024
SCOPE = "mem-v3"
SUMMARY = (
    "香港《稳定币条例》（第656章）于2025年8月1日生效，金管局负责发牌和监管。"
    "2026年4月10日，金管局向 Anchorpoint Financial Limited 与香港上海汇丰银行有限公司发出香港首批法币参考稳定币发行人牌照，"
    "牌照当日生效。持牌非银行发行人的最低实缴股本不少于2500万港元，或等值可自由兑换货币，"
    "或金管局认可的其他财务资源达到等值；储备资产按每种稳定币分池隔离，市值在任何时候不得低于该种稳定币流通面值，"
    "应保持适当超额抵押，托管人为持牌银行或金管局认可的合格托管人。条例和生效公告未列出具体门槛数字，"
    "门槛来自金管局发牌说明及监管指引。"
)
SOURCES = [
    "https://www.info.gov.hk/gia/general/202506/06/P2025060600275.htm",
    "https://www.hkma.gov.hk/eng/news-and-media/press-releases/2026/04/20260410-4/",
    "https://www.hkma.gov.hk/media/eng/doc/key-functions/ifc/stablecoin-issuers/Explanatory_Notes_on_Licensing_of_Stablecoin_Issuers_eng.pdf",
]


def embed(text):
    with httpx.Client(trust_env=False, timeout=120.0) as c:
        r = c.post(f"{OLLAMA}/api/embed", json={"model": "bge-m3-cpu", "input": text})
        r.raise_for_status()
        return r.json()["embeddings"][0]


def main():
    fact = " ".join(SUMMARY.split())
    assert 250 <= len(fact) <= 1200, len(fact)
    conn = sqlite3.connect(DB); conn.row_factory = sqlite3.Row
    n_before = conn.execute("SELECT COUNT(*) FROM episodic_memories").fetchone()[0]
    with httpx.Client(trust_env=False, timeout=10) as c:
        q_before = c.get(f"{QDRANT}/collections/{COLL}").json()["result"]["points_count"]
    assert n_before == q_before, (n_before, q_before)
    h = hashlib.sha256(fact.encode("utf-8")).hexdigest()
    if conn.execute("SELECT 1 FROM episodic_memories WHERE summary_hash=?", (h,)).fetchone():
        print("exact duplicate, skip")
        return
    mid = uuid.uuid4().hex
    vec = embed(fact)
    rec = EpisodicMemoryRecord(
        id=mid, scope=SCOPE, query="香港稳定币首批牌照机构、生效日与最低资本/储备要求",
        summary=fact, source_urls=SOURCES, embedding=vec,
        embedding_model="ollama:bge-m3", embedding_dim=DIM,
        run_id=uuid.uuid4().hex, summary_hash=h, created_at=datetime.now(timezone.utc),
    )
    store = QdrantEpisodicStore(collection_name=COLL, url=QDRANT, vector_size=DIM)
    store.upsert(rec, build_lexical_data(rec.query, rec.summary))
    conn.execute(
        "INSERT INTO episodic_memories (id, scope, query, summary, source_urls, embedding, embedding_model, "
        "embedding_dim, run_id, summary_hash, created_at, last_used_at, use_count, status) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (mid, SCOPE, rec.query, fact, json.dumps(SOURCES, ensure_ascii=False),
         struct.pack(f"<{DIM}f", *vec), "ollama:bge-m3", DIM,
         rec.run_id, h, datetime.now(timezone.utc).isoformat(), None, 0, "active"),
    )
    conn.commit()
    n_after = conn.execute("SELECT COUNT(*) FROM episodic_memories").fetchone()[0]
    conn.close()
    with httpx.Client(trust_env=False, timeout=10) as c:
        q_after = c.get(f"{QDRANT}/collections/{COLL}").json()["result"]["points_count"]
    report = {"key": "hk_stablecoin_consolidated", "memory_id": mid, "summary_len": len(fact),
              "n_before": n_before, "n_after": n_after, "qdrant_after": q_after,
              "consistent": n_after == q_after == n_before + 1}
    out = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded3/build_report_h26_consolidated.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
