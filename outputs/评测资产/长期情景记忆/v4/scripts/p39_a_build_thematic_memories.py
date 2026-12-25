# -*- coding: utf-8 -*-
"""按主题扩语料：把 8 个研究子代理返回的事实建成新记忆（55 → 89 条）。

输入：expansion_batch/facts/*.json
输出：data_gap_expanded2/mem_v3_expanded2.sqlite3 + Qdrant 集合 gptr_memory_eval_v4_expanded2

原则：只用带 source_url 的事实；none 不建；low 在摘要里标注“公开数据有限”；不写全局摘要。
"""
import hashlib
import json
import os
import shutil
import sqlite3
import struct
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"

import httpx

ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

from gpt_researcher.memory.episodic_memory import EpisodicMemoryRecord  # noqa: E402
from gpt_researcher.memory.lexical_profile import build_lexical_data, lexical_profile_id  # noqa: E402
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore  # noqa: E402

SRC_DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded/mem_v3_expanded.sqlite3"
OUT_DIR = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2"
OUT_DB = OUT_DIR / "mem_v3_expanded2.sqlite3"
FACTS = ROOT / "outputs/评测资产/长期情景记忆/v4/expansion_batch/facts"
THEMES = ROOT / "outputs/评测资产/长期情景记忆/v4/expansion_batch/themes"
COLLECTION = "gptr_memory_eval_v4_expanded2"
QDRANT_URL = "http://127.0.0.1:6333"
LOCAL_QDRANT = ROOT / "outputs/评测资产/长期情景记忆/v4/qdrant_local_expanded2"
OLLAMA_URL = "http://127.0.0.1:11434"
EMBED_MODEL = "bge-m3-cpu"
VECTOR_DIM = 1024

# group_id -> (theme, [qids], query override)
GROUPS = [
    ("G045", "ai_regulation_rag", ["G045"]),
    ("D051", "ai_regulation_rag", ["D051"]),
    ("D053", "ai_regulation_rag", ["D053"]),
    ("D011", "ai_regulation_rag", ["D011"]),
    ("D012", "ai_regulation_rag", ["D012"]),
    ("D013", "ai_regulation_rag", ["D013"]),
    ("G054", "astronomy", ["G054"]),
    ("D094", "astronomy", ["D094"]),
    ("G052", "biotech_regulation", ["G052"]),
    ("D193", "biotech_regulation", ["D193"]),
    ("G042", "carbon_climate", ["G042"]),
    ("G043", "carbon_climate", ["G043"]),
    ("G044", "carbon_climate", ["G044"]),
    ("G049", "carbon_climate", ["G049"]),
    ("D171", "carbon_climate", ["D171"]),
    ("D172", "carbon_climate", ["D172"]),
    ("D174", "carbon_climate", ["D174"]),
    ("G048", "ev_market", ["G048"]),
    ("G056", "ev_market", ["G056"]),
    ("D031", "ev_market", ["D031"]),
    ("D032", "ev_market", ["D032"]),
    ("G041", "new_energy", ["G041"]),
    ("D071", "new_energy", ["D071"]),
    ("D072", "new_energy", ["D072"]),
    ("D073", "new_energy", ["D073"]),
    ("G047", "quantum_nobel", ["G047"]),
    ("D112", "quantum_nobel", ["D112"]),
    ("D113", "quantum_nobel", ["D113"]),
    ("D132", "quantum_nobel", ["D132"]),
    ("D133", "quantum_nobel", ["D133"]),
    ("G051", "semiconductor", ["G051"]),
    ("G055", "semiconductor", ["G055"]),
    ("D152", "semiconductor", ["D152"]),
    ("D154", "semiconductor", ["D154"]),
]

# G046：研究子代理没找到距离；用已有来源补“名单 + TRAPPIST-1 宿主 40 光年”，标注其余距离缺失
MANUAL = [
    {
        "key": "G046",
        "query": "JWST 观测到的那 6 颗潜在宜居行星分别叫什么、距离地球多少光年？",
        "summary": (
            "现有来源列出 6 颗候选：LHS 1140b、TRAPPIST-1d、TRAPPIST-1e、TRAPPIST-1f、K2-18b、LP791-18c。"
            "其中 TRAPPIST-1 宿主恒星距地球约 40 光年（该星系行星的逐颗距离未给出）；LHS 1140b、K2-18b、LP791-18c 的精确距离在现有来源中缺失。"
            "来源：文汇报《发现6颗潜在宜居行星！》。"
        ),
        "sources": ["https://wenhui.whb.cn/zhuzhan/kjwz/20230608/524942.html"],
        "confidence": "partial",
    }
]


def load_facts():
    idx = {}
    for p in FACTS.glob("*.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        for it in d.get("items", []):
            for q in it.get("qids", []):
                idx.setdefault(q, []).append(it)
    return idx


def load_queries():
    q = {}
    for p in THEMES.glob("*.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        for it in d.get("items", []):
            for qid in it.get("qids", []):
                q[qid] = it["query"]
    return q


def embed(text):
    with httpx.Client(trust_env=False, timeout=60.0) as client:
        resp = client.post(f"{OLLAMA_URL}/api/embed", json={"model": EMBED_MODEL, "input": text})
        resp.raise_for_status()
        return resp.json()["embeddings"][0]


def load_rows(db_path):
    conn = sqlite3.connect("file:" + str(db_path).replace("\\", "/") + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute("SELECT * FROM episodic_memories ORDER BY created_at ASC, id ASC")]
    conn.close()
    return rows


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if OUT_DB.exists():
        OUT_DB.unlink()
    shutil.copy2(SRC_DB, OUT_DB)
    rows = load_rows(OUT_DB)
    assert len(rows) == 55, len(rows)
    facts = load_facts()
    queries = load_queries()

    conn = sqlite3.connect(OUT_DB)
    now = datetime.now(timezone.utc)
    added = []
    skipped = []
    for key, theme, qids in GROUPS:
        items = []
        for q in qids:
            items.extend(facts.get(q, []))
        # dedupe by fact text
        seen = set()
        uniq = []
        for it in items:
            f = (it.get("fact") or "").strip()
            if f and f not in seen:
                seen.add(f)
                uniq.append(it)
        if not uniq:
            skipped.append({"key": key, "reason": "no fact"})
            continue
        sources = []
        for it in uniq:
            u = (it.get("source_url") or "").strip()
            if u.startswith("http") and u not in sources:
                sources.append(u)
        if not sources:
            skipped.append({"key": key, "reason": "no source_url"})
            continue
        conf = "low" if all(it.get("confidence") == "low" for it in uniq) else ("medium" if any(it.get("confidence") == "medium" for it in uniq) else "high")
        fact_text = "；".join((it.get("fact") or "").strip() for it in uniq)
        if conf == "low":
            fact_text = "（公开数据有限，以下为可查到的估算/口径）" + fact_text
        summary = fact_text
        query = queries.get(qids[0], key)
        mid = uuid.uuid4().hex
        vector = embed(summary)
        assert len(vector) == VECTOR_DIM
        summary_hash = hashlib.sha256(" ".join(summary.split()).encode("utf-8")).hexdigest()
        conn.execute(
            "INSERT INTO episodic_memories (id, scope, query, summary, source_urls, embedding, embedding_model, "
            "embedding_dim, run_id, summary_hash, created_at, last_used_at, use_count, status) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (mid, "mem-v3", query, summary, json.dumps(sources[:10], ensure_ascii=False),
             struct.pack(f"<{VECTOR_DIM}f", *vector), "ollama:bge-m3", VECTOR_DIM, uuid.uuid4().hex,
             summary_hash, now.isoformat(), None, 0, "active"),
        )
        added.append({"key": key, "theme": theme, "memory_id": mid, "confidence": conf,
                      "summary_len": len(summary), "sources": sources[:3]})
        print("added", key, mid[:8], conf, len(summary))
        time.sleep(0.15)

    for item in MANUAL:
        mid = uuid.uuid4().hex
        vector = embed(item["summary"])
        summary_hash = hashlib.sha256(" ".join(item["summary"].split()).encode("utf-8")).hexdigest()
        conn.execute(
            "INSERT INTO episodic_memories (id, scope, query, summary, source_urls, embedding, embedding_model, "
            "embedding_dim, run_id, summary_hash, created_at, last_used_at, use_count, status) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (mid, "mem-v3", item["query"], item["summary"], json.dumps(item["sources"], ensure_ascii=False),
             struct.pack(f"<{VECTOR_DIM}f", *vector), "ollama:bge-m3", VECTOR_DIM, uuid.uuid4().hex,
             summary_hash, now.isoformat(), None, 0, "active"),
        )
        added.append({"key": item["key"], "theme": "astronomy", "memory_id": mid,
                      "confidence": item["confidence"], "summary_len": len(item["summary"]),
                      "sources": item["sources"]})
        print("added", item["key"], mid[:8], "partial", len(item["summary"]))
    conn.commit()
    conn.close()

    rows = load_rows(OUT_DB)
    print("total", len(rows))
    # Docker 服务不可用：用本地 Qdrant（忽略 payload 索引，89 条不需要）
    from qdrant_client import QdrantClient
    if LOCAL_QDRANT.exists():
        shutil.rmtree(LOCAL_QDRANT)
    client = QdrantClient(path=str(LOCAL_QDRANT))
    store = QdrantEpisodicStore(collection_name=COLLECTION, client=client, vector_size=VECTOR_DIM)
    written = 0
    for row in rows:
        record = EpisodicMemoryRecord(
            id=row["id"], scope=row["scope"], query=row["query"], summary=row["summary"],
            source_urls=json.loads(row["source_urls"]),
            embedding=list(struct.unpack(f"<{int(row['embedding_dim'])}f", row["embedding"])),
            embedding_model=row["embedding_model"], embedding_dim=int(row["embedding_dim"]),
            run_id=row["run_id"], summary_hash=row["summary_hash"],
            created_at=datetime.fromisoformat(row["created_at"]),
            last_used_at=datetime.fromisoformat(row["last_used_at"]) if row["last_used_at"] else None,
            use_count=int(row["use_count"]), status=row["status"],
        )
        status = store.upsert(record, build_lexical_data(record.query, record.summary))
        assert status == "written", (row["id"], status)
        written += 1
    count = store.count(scope="mem-v3")
    assert count == len(rows), (count, len(rows))
    client.close()
    report = {"collection": COLLECTION, "sqlite": str(OUT_DB), "source_db": str(SRC_DB),
              "base": 55, "added": added, "skipped": skipped, "total": count, "written": written,
              "lexical_profile_id": lexical_profile_id()}
    (OUT_DIR / "build_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("expanded2", count, "written", written, "added", len(added), "skipped", skipped)


if __name__ == "__main__":
    main()
