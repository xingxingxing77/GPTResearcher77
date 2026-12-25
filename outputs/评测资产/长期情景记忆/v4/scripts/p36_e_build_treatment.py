# -*- coding: utf-8 -*-
"""方向 A 第 4 步：6 条“来源页已有事实”的定向补写（处理组）。

原则：
- 不改原库 `outputs/评测资产/长期情景记忆/v3/mem_v3.sqlite3`；
- 只改 6 条记忆的摘要，采用“替换原摘要里的未解决问题尾巴”方式，不追加全局摘要；
- 事实句子来自本地来源页缓存，逐条记录来源；
- 重建独立 Qdrant 集合 `gptr_memory_eval_v4_datagap`，供后续 A/B。

输出：
- outputs/评测资产/长期情景记忆/v4/data_gap_treatment/mem_v3_datagap.sqlite3
- outputs/评测资产/长期情景记忆/v4/data_gap_treatment/build_report.json
"""
import json
import os
import shutil
import sqlite3
import struct
import sys
import time
from datetime import datetime
from pathlib import Path

# httpx 0.28 无法解析 NO_PROXY 中的 [::1]；本地服务不需要代理
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"

import httpx

ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

from gpt_researcher.memory.episodic_memory import EpisodicMemoryRecord  # noqa: E402
from gpt_researcher.memory.lexical_profile import build_lexical_data, lexical_profile_id  # noqa: E402
from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore  # noqa: E402

SRC_DB = ROOT / "outputs/评测资产/长期情景记忆/v3/mem_v3.sqlite3"
OUT_DIR = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_treatment"
OUT_DB = OUT_DIR / "mem_v3_datagap.sqlite3"
COLLECTION = "gptr_memory_eval_v4_datagap"
QDRANT_URL = "http://127.0.0.1:6333"
OLLAMA_URL = "http://127.0.0.1:11434"
EMBED_MODEL = "bge-m3-cpu"
VECTOR_DIM = 1024

# memory prefix -> (old tail, new tail, source evidence)
REPLACEMENTS = {
    "0254252e": (
        "未解决问题在于如何在保持性能的同时进一步降低成本，以及如何在不同硬件配置下实现最佳性能。",
        "关键事实：7B模型INT4约需4GB显存、FP16约14GB；DeepSeek-R1-7B推荐8GB+显存（RTX 3070/4060）。",
        "F008：本地部署大模型与配置知识库完整指南（博客园）；DeepSeek R1+RAG 配置表",
    ),
    "7a86cd9d": (
        "风电和太阳能发电合计装机规模占总装机容量比重为47.3%，比2024年提高5.3个百分点。",
        "风光合计占总装机47.3%。截至2025年12月，海上风电累计并网0.47亿千瓦。",
        "F023：国家能源局《2025年可再生能源并网运行情况》；中国能源大数据报告（2026）",
    ),
    "94212604": (
        "可以被视为一种“大型人工原子”，用于模拟其他量子系统，帮助人们理解它们的性质。",
        "实验在稀释制冷机中约30mK完成；温度降至37mK附近时逃逸温度不再变化。",
        "F036：四川大学物理学院《2025年诺贝尔物理学奖解读》",
    ),
    "056ab5eb": (
        "三星和英特尔在市场份额上有所提升，但无法完全替代台积电在先进制程规模、良率和封装执行能力方面的优势。",
        "三星和英特尔在市场份额上有所提升，但无法完全替代台积电在先进制程规模、良率和封装执行能力方面的优势。关键事实：三星2nm良率约55%（最终成品约40%），台积电2nm约60%–70%。",
        "D151：TradingKey《台积电 vs 三星 vs 英特尔：2nm 制程巅峰对决》",
    ),
    "39575602": (
        "未解决问题在于，尽管超导量子芯片在纠错技术上取得突破，但实现百万量子比特的商业化量子计算机仍面临诸多技术挑战；离子阱量子芯片在扩展性上存在瓶颈，需要解决多离子阵列的稳定性问题。",
        "中性原子路线扩展性最强（量子比特数最多），但读取效率难、仍属实验室阶段；离子阱相干时间长、保真度高但扩展性差；超导速度快但相干时间短、需极低温。",
        "D131：量旋科技《超导，离子阱？同为量子芯片究竟有何不同？》；新华网《哪把钥匙能打开未来大门》",
    ),
    "24d59f36": (
        "未解决问题在于如何准确判断开源模型是否完全豁免，以及在实际操作中如何确保合规。",
        "关键事实：训练数据摘要按数据源分级披露——许可数据仅需有限细节、私有数据集一般性描述、公开数据集全面披露；商业秘密按AI法案第78条保密处理。",
        "D054：HuggingFace/Mozilla/Linux 基金会《开源开发者须知》；欧盟 AI Office 训练数据摘要模板说明",
    ),
}


def load_rows(db_path):
    conn = sqlite3.connect("file:" + str(db_path).replace("\\", "/") + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute("SELECT * FROM episodic_memories ORDER BY created_at ASC, id ASC")]
    conn.close()
    return rows


def embed(text):
    with httpx.Client(trust_env=False, timeout=60.0) as client:
        resp = client.post(f"{OLLAMA_URL}/api/embed", json={"model": EMBED_MODEL, "input": text})
        resp.raise_for_status()
        return resp.json()["embeddings"][0]


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if OUT_DB.exists():
        OUT_DB.unlink()
    shutil.copy2(SRC_DB, OUT_DB)

    rows = load_rows(OUT_DB)
    assert len(rows) == 50, len(rows)

    conn = sqlite3.connect(OUT_DB)
    conn.row_factory = sqlite3.Row
    applied = []
    for row in rows:
        mid = row["id"][:8]
        if mid not in REPLACEMENTS:
            continue
        old_tail, new_tail, evidence = REPLACEMENTS[mid]
        summary = row["summary"]
        assert old_tail in summary, f"{mid} 未找到待替换尾巴"
        new_summary = summary.replace(old_tail, new_tail)
        assert new_summary != summary
        vector = embed(new_summary)
        assert len(vector) == VECTOR_DIM
        summary_hash = __import__("hashlib").sha256(" ".join(new_summary.split()).encode("utf-8")).hexdigest()
        conn.execute(
            "UPDATE episodic_memories SET summary=?, embedding=?, summary_hash=? WHERE id=?",
            (new_summary, struct.pack(f"<{VECTOR_DIM}f", *vector), summary_hash, row["id"]),
        )
        applied.append(
            {
                "memory_id": row["id"],
                "prefix": mid,
                "old_len": len(summary),
                "new_len": len(new_summary),
                "evidence": evidence,
                "new_summary": new_summary,
            }
        )
        print(f"updated {mid} {len(summary)} -> {len(new_summary)}")
        time.sleep(0.2)
    conn.commit()
    conn.close()
    assert len(applied) == 6, len(applied)

    # 重建独立 Qdrant 集合
    if QdrantEpisodicStore is None:
        raise RuntimeError("qdrant store unavailable")
    store = QdrantEpisodicStore(collection_name=COLLECTION, url=QDRANT_URL, vector_size=VECTOR_DIM)
    # 删除旧集合（只删本处理组集合）
    try:
        store._client.delete_collection(collection_name=COLLECTION)
    except Exception:
        pass

    rows = load_rows(OUT_DB)
    written = 0
    for row in rows:
        vector = list(struct.unpack(f"<{int(row['embedding_dim'])}f", row["embedding"]))
        record = EpisodicMemoryRecord(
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
            created_at=datetime.fromisoformat(row["created_at"]),
            last_used_at=datetime.fromisoformat(row["last_used_at"]) if row["last_used_at"] else None,
            use_count=int(row["use_count"]),
            status=row["status"],
        )
        lexical = build_lexical_data(record.query, record.summary)
        status = store.upsert(record, lexical)
        assert status == "written", (row["id"], status)
        written += 1
    count = store.count(scope="mem-v3")
    assert count == 50, count

    report = {
        "collection": COLLECTION,
        "source_db": str(SRC_DB),
        "treatment_db": str(OUT_DB),
        "lexical_profile_id": lexical_profile_id(),
        "applied": applied,
        "qdrant_count": count,
        "written": written,
    }
    (OUT_DIR / "build_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("collection", COLLECTION, "count", count, "written", written)


if __name__ == "__main__":
    main()
