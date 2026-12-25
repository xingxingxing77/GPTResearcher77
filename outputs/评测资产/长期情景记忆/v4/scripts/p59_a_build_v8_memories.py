# -*- coding: utf-8 -*-
"""plan/27 §1：把 v8 的 8 主题研究事实建成新记忆，追加进 SQLite 与 Qdrant（123 → 123+N）。

输入：expansion_v8/themes/*.json（status 有数据 / fact_found / quote / url / confidence 高|中）
写入：data_gap_expanded2/mem_v3_expanded2.sqlite3（原地追加）+ Qdrant 集合 gptr_memory_eval_v4_expanded2
输出：expansion_v8/build_report.json
原则：只建有来源的事实；无来源/低置信不建；摘要 = fact_found；去重按 summary_hash + 近重复（3字 0.5）。
建库前后各校验 SQLite 条数与 Qdrant 点数一致。
"""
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

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

import httpx

from gpt_researcher.memory.episodic_memory import EpisodicMemoryRecord  # noqa: E402
from gpt_researcher.memory.lexical_profile import build_lexical_data  # noqa: E402
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore  # noqa: E402

DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
THEMES = ROOT / "outputs/评测资产/长期情景记忆/v4/expansion_v8/themes"
OUT_DIR = THEMES.parent
COLLECTION = "gptr_memory_eval_v4_expanded2"
QDRANT_URL = "http://127.0.0.1:6333"
OLLAMA_URL = "http://127.0.0.1:11434"
EMBED_MODEL = "bge-m3-cpu"
VECTOR_DIM = 1024
SCOPE = "mem-v3"
EMBED_MODEL_ID = "ollama:bge-m3"

store = QdrantEpisodicStore(collection_name=COLLECTION, url=QDRANT_URL, vector_size=VECTOR_DIM)


def embed(text):
    with httpx.Client(trust_env=False, timeout=120.0) as client:
        resp = client.post(f"{OLLAMA_URL}/api/embed", json={"model": EMBED_MODEL, "input": text})
        resp.raise_for_status()
        return resp.json()["embeddings"][0]


def norm(s):
    return re.sub(r"\s+", "", s).lower()


def ngrams(s, n=3):
    return {s[i:i + n] for i in range(max(0, len(s) - n + 1))} if len(s) >= n else {s}


def main():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    existing_hashes, existing_summaries = set(), []
    for r in conn.execute("SELECT summary_hash, summary FROM episodic_memories"):
        existing_hashes.add(r["summary_hash"])
        existing_summaries.append(r["summary"])
    n_before = len(existing_summaries)
    q_before = store.count(scope=SCOPE)
    print(f"[before] SQLite {n_before} 条 / Qdrant {q_before} 点")
    assert n_before == q_before, "建库前 SQLite 与 Qdrant 数量不一致，先核对"

    added, skipped = [], []
    now = datetime.now(timezone.utc)
    for f in sorted(THEMES.glob("*.json")):
        theme = f.stem
        try:
            arr = json.loads(f.read_text(encoding="utf-8"))
        except Exception as ex:
            skipped.append({"theme": theme, "reason": f"json parse: {ex}"})
            continue
        if not isinstance(arr, list):
            skipped.append({"theme": theme, "reason": "top-level not list"})
            continue
        for item in arr:
            fact_need = " ".join(str(item.get("fact_need", "")).split())
            status = str(item.get("status", "")).strip()
            fact = " ".join(str(item.get("fact_found") or "").split())
            quote = str(item.get("quote") or "").strip()
            url = str(item.get("url") or "").strip()
            conf = str(item.get("confidence", "")).strip()
            if status == "无数据":
                skipped.append({"theme": theme, "fact_need": fact_need[:60], "reason": "no data"})
                continue
            if conf not in ("高", "中"):
                skipped.append({"theme": theme, "fact_need": fact_need[:60], "reason": f"confidence={conf or '空'}"})
                continue
            if not fact or not quote or not url.startswith("http"):
                skipped.append({"theme": theme, "fact_need": fact_need[:60], "reason": "missing fact/quote/url"})
                continue
            if not (250 <= len(fact) <= 1200):
                skipped.append({"theme": theme, "fact_need": fact_need[:60], "reason": f"summary length {len(fact)}"})
                continue
            s_hash = hashlib.sha256(fact.encode("utf-8")).hexdigest()
            if s_hash in existing_hashes:
                skipped.append({"theme": theme, "fact_need": fact_need[:60], "reason": "duplicate"})
                continue
            g = ngrams(norm(fact))
            dup = None
            for old in existing_summaries:
                og = ngrams(norm(old))
                union = len(g | og)
                if union and len(g & og) / union >= 0.5:
                    dup = old[:50]
                    break
            if dup:
                skipped.append({"theme": theme, "fact_need": fact_need[:60],
                                "reason": f"near-duplicate: {dup}"})
                continue
            sources = item.get("source_urls") if isinstance(item.get("source_urls"), list) else [url]
            sources = [s for s in sources if str(s).startswith("http")]
            if not sources:
                skipped.append({"theme": theme, "fact_need": fact_need[:60], "reason": "no source_url"})
                continue
            mid = uuid.uuid4().hex
            vector = embed(fact)
            assert len(vector) == VECTOR_DIM
            record = EpisodicMemoryRecord(
                id=mid, scope=SCOPE, query=fact_need or item.get("topic", ""),
                summary=fact, source_urls=sources[:10], embedding=vector,
                embedding_model=EMBED_MODEL_ID, embedding_dim=VECTOR_DIM,
                run_id=uuid.uuid4().hex, summary_hash=s_hash, created_at=now,
            )
            lexical = build_lexical_data(record.query, record.summary)
            store.upsert(record, lexical)
            conn.execute(
                "INSERT INTO episodic_memories (id, scope, query, summary, source_urls, embedding, embedding_model, "
                "embedding_dim, run_id, summary_hash, created_at, last_used_at, use_count, status) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mid, SCOPE, record.query, fact, json.dumps(sources[:10], ensure_ascii=False),
                 struct.pack(f"<{VECTOR_DIM}f", *vector), EMBED_MODEL_ID, VECTOR_DIM,
                 record.run_id, s_hash, now.isoformat(), None, 0, "active"),
            )
            existing_hashes.add(s_hash)
            existing_summaries.append(fact)
            added.append({"theme": theme, "memory_id": mid, "confidence": conf,
                          "summary_len": len(fact), "source": item.get("source_name"),
                          "url": sources[0], "quote_len": len(quote),
                          "fact_need": fact_need})
            print(f"[added] {theme} {mid[:8]} conf={conf} len={len(fact)}")
    conn.commit()
    n_after = conn.execute("SELECT COUNT(*) FROM episodic_memories").fetchone()[0]
    conn.close()
    q_after = store.count(scope=SCOPE)
    print(f"[after] SQLite {n_after} 条 / Qdrant {q_after} 点，新增 {len(added)}，跳过 {len(skipped)}")

    report = {
        "n_before": n_before, "n_after": n_after, "qdrant_before": q_before, "qdrant_after": q_after,
        "added": len(added), "skipped_count": len(skipped),
        "added_detail": added, "skipped": skipped,
        "consistent": n_after == q_after == n_before + len(added),
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "build_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    if not report["consistent"]:
        raise SystemExit("[FAIL] 建库后 SQLite 与 Qdrant 数量不一致，按 SQLite 源真值重建")
    print(f"[done] 库 {n_before} -> {n_after} 条，一致 ✓，报告 expansion_v8/build_report.json")


if __name__ == "__main__":
    main()
