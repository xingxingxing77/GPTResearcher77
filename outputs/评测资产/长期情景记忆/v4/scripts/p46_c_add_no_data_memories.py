# -*- coding: utf-8 -*-
"""plan/24 修订 1：把 5 条"无数据"记录的可核实内容（查证结论/估算口径）补成记忆。

摘要逐字基于研究记录的 fact_found/notes 已核实内容，以口径标注开头；置信度记"中"。
写入：mem_v3_expanded2.sqlite3（追加）+ Qdrant 集合（118 → 123）。
输出：expansion_batch_v7/nodata_build_report.json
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

# 5 条手工撰写的查证结论/估算口径记忆（内容逐字基于研究记录已核实字段，口径标注开头）
MANUAL = [
    {
        "theme": "quantum",
        "query": "制药企业每年投入量子计算约2500万美元，能把新药研发周期缩短多少？",
        "summary": (
            "（查证结论：截至2026-11-15检索日，公开权威来源没有“年投约2500万美元→研发周期缩短X%”的量化测算）"
            "L.E.K. Consulting 2025年5月报告确认了投入量级——原话为 annual investments potentially reaching "
            "approximately $25 million for some pharmaceutical sponsors in the next five years，但全文没有任何缩短百分比；"
            "BCG 2019年报告同样无百分比。最接近的已实现量化对比是IonQ与阿斯利康、AWS、英伟达2025年6月宣布的"
            "量子加速计算化学工作流：预期运行时间从几个月缩短到几天。"
        ),
        "urls": [
            "https://www.lek.com/insights/life-sciences-pharma/quantum-computing-biopharma-future-prospects-and-strategic-insights",
            "https://investors.ionq.com/news/news-details/2025/IonQ-Speeds-Quantum-Accelerated-Drug-Development-Application-With-AstraZeneca-AWS-and-NVIDIA/default.aspx",
        ],
    },
    {
        "theme": "retrieval_tech",
        "query": "BGE-M3 微调需要多少训练数据才能看到明显提升？",
        "summary": (
            "（查证结论：截至2026-11-15检索日，权威公开来源没有“需要多少训练数据”的量化阈值）"
            "查过 FlagEmbedding 官方仓库 issues #1074 与 #1346、官方 README 与微调文档、HuggingFace 上 BAAI/bge-m3 讨论区、"
            "arXiv 2412.17364、Qdrant 合成数据微调指南与社区教程，均未给出最低数据量数字；"
            "官方定性原则是“数据集越小，学习率越小”（issue #1074 维护者回复）。"
            "官方微调示例参数（学习率1e-5、train_group_size 8、温度0.02、512词元上限、统一微调+自蒸馏）另有记忆。"
        ),
        "urls": [
            "https://github.com/FlagOpen/FlagEmbedding/issues/1074",
            "https://github.com/FlagOpen/FlagEmbedding/blob/master/examples/finetune/embedder/encoder_only/m3.sh",
        ],
    },
    {
        "theme": "semi_bio_energy",
        "query": "英特尔在晶圆代工市场的份额是多少？",
        "summary": (
            "（口径说明：TrendForce、Counterpoint 等机构季度晶圆代工营收榜均为纯代工厂口径，前十名不含英特尔——"
            "英特尔是 IDM 模式即自己设计并制造芯片，其“代工”收入绝大部分来自为自家芯片生产的内部结算，"
            "因此没有机构发布的标准“英特尔代工市场份额”百分比）可核实的英特尔官方财报数字："
            "2025年第二季度 Intel Foundry 业务收入44.17亿美元、同比增长3%，外部客户收入占比很小。"
        ),
        "urls": [
            "https://www.intc.com/news-events/press-releases/detail/1745/intel-reports-second-quarter-2025-financial-results",
        ],
    },
    {
        "theme": "semi_bio_energy",
        "query": "“非法植入基因编辑、克隆胚胎罪”设立以来有多少起执法案例、典型判决是什么？",
        "summary": (
            "（查证结论：截至2026-11-15检索日，未检索到任何以该罪名定罪量刑的公开判决、检察机关起诉通报或权威媒体案例报道，"
            "无法给出案件数字；学术文献（2024-2025）指出司法实践尚缺成熟判例）"
            "该罪名出自《刑法修正案（十一）》新增的刑法第三百三十六条之一（2021年3月1日施行）："
            "将基因编辑、克隆的人类胚胎植入人体或者动物体内，或者将基因编辑、克隆的动物胚胎植入人体内，情节严重的，"
            "处三年以下有期徒刑或者拘役，并处罚金；情节特别严重的，处三年以上七年以下有期徒刑，并处罚金。"
            "公开渠道可见的典型基因编辑刑事案件是贺建奎“基因编辑婴儿”案（2019年12月30日深圳市南山区法院一审宣判），"
            "案发在罪名生效之前，以非法行医罪判处有期徒刑三年、罚金300万元。"
        ),
        "urls": [
            "https://yjt.hunan.gov.cn/yjt/xxgk/zcfg/gjfg/202101/t20210126_14278916.html",
        ],
    },
    {
        "theme": "semi_bio_energy",
        "query": "2025 年新疆风电新增装机和光伏新增装机分别是多少？",
        "summary": (
            "（口径说明：官方未单列新疆2025年全年风电新增与光伏新增分项数字，也未检索到机构分项估算；以下为相邻官方数字）"
            "国家能源局分省表：新疆2025年前三季度光伏新增并网2327.7万千瓦（集中式2315.4、分布式12.2、户用1.6），"
            "截至2025年9月底累计并网7996.0万千瓦；新华社（引国网新疆电力）：截至2025年底新疆新能源（风电加光伏）装机"
            "超1.6亿千瓦、占电力总装机64%，2025年新能源发电量1467亿千瓦时。估算：按年末累计差额口径，"
            "2025年新疆风电加光伏合计新增约6000万千瓦上下。"
        ),
        "urls": [
            "https://www.nea.gov.cn/20260212/742b8c6a0783470b39de676c05c5d58/c.html",
            "http://www.xinhuanet.com/20260326/7275140039d04234b5aa964b51660fd6/c.html",
        ],
    },
]


def embed(text):
    with httpx.Client(trust_env=False, timeout=60.0) as client:
        resp = client.post(f"{OLLAMA_URL}/api/embed", json={"model": EMBED_MODEL, "input": text})
        resp.raise_for_status()
        return resp.json()["embeddings"][0]


def main():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    existing_hashes = {r["summary_hash"] for r in conn.execute("SELECT summary_hash FROM episodic_memories")}
    existing_count = conn.execute("SELECT COUNT(*) FROM episodic_memories").fetchone()[0]
    print(f"[db] 现有 {existing_count} 条记忆")

    now = datetime.now(timezone.utc)
    added = []
    for item in MANUAL:
        summary = " ".join(item["summary"].split())
        s_hash = hashlib.sha256(summary.encode("utf-8")).hexdigest()
        if s_hash in existing_hashes:
            print(f"[skip duplicate] {item['query'][:30]}")
            continue
        mid = uuid.uuid4().hex
        vector = embed(summary)
        assert len(vector) == VECTOR_DIM
        record = EpisodicMemoryRecord(
            id=mid,
            scope=SCOPE,
            query=item["query"],
            summary=summary,
            source_urls=item["urls"],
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
            (mid, SCOPE, record.query, summary, json.dumps(item["urls"], ensure_ascii=False),
             struct.pack(f"<{VECTOR_DIM}f", *vector), EMBED_MODEL_ID, VECTOR_DIM,
             record.run_id, s_hash, now.isoformat(), None, 0, "active"),
        )
        existing_hashes.add(s_hash)
        added.append({"theme": item["theme"], "memory_id": mid, "confidence": "中",
                      "summary_len": len(summary), "query": item["query"]})
        print(f"[added] {item['theme']} {mid[:8]} len={len(summary)}")
    conn.commit()
    total = conn.execute("SELECT COUNT(*) FROM episodic_memories").fetchone()[0]
    conn.close()

    report = {"total_after": total, "added": added, "note": "plan/24 修订 1：无数据记录的查证结论/估算口径补入库"}
    (ROOT / "outputs/评测资产/长期情景记忆/v4/expansion_batch_v7/nodata_build_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[done] 新增 {len(added)} 条，库总量 {total} 条")


if __name__ == "__main__":
    main()
