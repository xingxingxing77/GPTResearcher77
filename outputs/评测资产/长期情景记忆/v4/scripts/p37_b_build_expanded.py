# -*- coding: utf-8 -*-
"""方向 A 第 6 步：把 5 条纯缺口的新来源建成 5 条新记忆，扩成 55 条记忆库。

- 输入：data_gap_treatment/mem_v3_datagap.sqlite3（50 条，含 6 条定向补写）
- 新增：F029/F044/F055/F060/F069 五条事实记忆
- 输出：data_gap_expanded/mem_v3_expanded.sqlite3 + Qdrant 集合 gptr_memory_eval_v4_expanded

原则：摘要只写缺的那条事实，不写全局研究摘要；来源 URL 逐条保留。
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

SRC_DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_treatment/mem_v3_datagap.sqlite3"
OUT_DIR = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded"
OUT_DB = OUT_DIR / "mem_v3_expanded.sqlite3"
COLLECTION = "gptr_memory_eval_v4_expanded"
QDRANT_URL = "http://127.0.0.1:6333"
OLLAMA_URL = "http://127.0.0.1:11434"
EMBED_MODEL = "bge-m3-cpu"
VECTOR_DIM = 1024

MARCH_42 = [
    "Zibo Topred International Trading Company Limited",
    "Scikro (Hong Kong) Instruments Limited",
    "Scikro (Shanghai) Instrument Co., Ltd.",
    "Anhui Kehua Sci-Tech Trading Co., Ltd.",
    "Associated Opto-electronics (Chongqing) Co., Ltd.",
    "Chongqing Southwest Integrated Circuit Design Co., Ltd.",
    "ORICAS Import and Export (Beijing) Corporation",
    "Physike Technology Co., Ltd.",
    "Singleton (Suzhou) Electronics Technology Co., Ltd.",
    "Suzhou SIP Hi-Tech Precision Electronics Co., Ltd.",
    "Aeronautics Computing Technique Research Institute",
    "Aerospace Star Technology Application Co., Ltd.",
    "Air Force Engineering University",
    "Beijing Guoke Tianxun Technology Co., Ltd.",
    "Beijing Graphene Institute Co., Ltd",
    "Chinese Academy of Sciences Technology and Engineering Center for Space Utilization",
    "Chengdu Aircraft Design and Research Institute",
    "China Academy of Launch Vehicle Technology Beijing Institute of Precision Mechatronics Control Equipment",
    "China Aeronautical Radio Electronics Research Institute",
    "Harbin Aerospace Star Data System Technology Co., Ltd.",
    "Jiangxi Hongdu Aviation Industry Group Co., Ltd.",
    "Nanjing Chunhui Technology Industry Co., Ltd.",
    "Nanjing Fiberglass Research and Design Institute",
    "Nanjing Panda Handa Technology Co., Ltd.",
    "National Inspection and Testing Holding Group Nanjing National Materials Testing Co., Ltd.",
    "Ningbo Institute of Materials Technology and Engineering",
    "Shaanxi Aerospace Science and Technology Co., Ltd.",
    "Shanghai Aviation Electronic Co., Ltd.",
    "Space Star Technology Co., Ltd.",
    "Suzhou Changfeng Avionics Co., Ltd.",
    "Tianjin Aerospace Zhongwei Data System Technology Co., Ltd.",
    "Xi’an Aerospace Automation Co., Ltd.",
    "Xi’an Aerospace Tianhui Data Technology Co., Ltd.",
    "Xi’an Sunward Aeromat Co., Ltd.",
    "Xi’an Xiangteng Microelectronics Technology Co., Ltd.",
    "Xi’an Xiangxun Technology Co., Ltd.",
    "Zhejiang Aerospace Hengjia Data Technology Co., Ltd.",
    "Beijing Foundfresh Technology Co., Ltd.",
    "Gyro Technology Co., Ltd.",
    "Stratum FT Limited",
    "Mohammad Reza Rajabi",
    "Silk Road Trading Company Ltd.",
]
SEP_23 = [
    "Chinese Academy of Sciences, National Time Service Center",
    "Beijing Fudan Microelectronics Technology Co., Ltd.",
    "Shanghai Fudan Microelectronics Co., Ltd.",
    "Shenzhen Fudan Microelectronics Co., Ltd.",
    "Shanghai Fukong Hualong Microsystem Technology Co., Ltd.",
    "Shanghai Fuwei Xunjie Digital Technology Co., Ltd.",
    "Sino IC Technology Co., Ltd.",
    "Shanghai Fudan Microelectronics (HK) Co., Ltd.",
    "Hua Ke Supply Chain (HK) Limited",
    "Hua Ke Logistics (HK) Limited",
    "Shenzhen Xinlikang Supply Chain Management Co., Limited",
    "Aerospace Information Research Institute, Chinese Academy of Sciences",
    "GMC Semiconductor Technology (Wuxi) Co., Ltd.",
    "Jicun Semiconductor Technology (Shanghai) Co., Ltd.",
    "Beijing Tianyi Huiyuan Biotechnology Co., Ltd.",
    "Beijing Tsingke Biotech Co., Ltd.",
    "Sangon Biotech (Shanghai) Co., Ltd.",
    "Shanghai Suochen Information Technology Co., Ltd.",
    "Hong Kong DEMX Co., Ltd.",
    "Changsha NetForward Electronic Technology Co., Ltd.",
    "Changzhou NetForward Microelectronics Co., Ltd.",
    "Chengdu NetForward Microelectronics Co., Ltd.",
    "Shenzhen NetForward Microelectronics Co., Ltd.",
]
assert len(MARCH_42) == 42 and len(SEP_23) == 23

NEW_MEMORIES = [
    {
        "key": "F029",
        "query": "台大团队发现的120亿光年外寂静星系，恒星质量约为多少倍太阳质量？",
        "summary": (
            "台大吴柏锋团队在 z=4（宇宙年龄约15亿年，约120亿光年外）发现一个最近淬灭的寂静星系。"
            "恒星质量：狭缝光谱拟合得到 M*=6×10^10 太阳质量；按质量-光度比外推到整个星系，总恒星质量约 M*=1.2×10^11 太阳质量"
            "（约1200亿倍太阳质量）。该星系恒星形成率从约130太阳质量/年快速降到约3太阳质量/年。"
            "来源：Po-Feng Wu 2025, ApJ 978, 131（DOI 10.3847/1538-4357/ad98ef）；台大新闻稿。"
        ),
        "sources": [
            "https://iopscience.iop.org/article/10.3847/1538-4357/ad98ef",
            "https://www.ntu.edu.tw/spotlight/2025/2342_20250122.html",
        ],
    },
    {
        "key": "F044",
        "query": "欧盟AI法案要求公开的训练数据摘要要写到什么颗粒度？包含哪些字段、大概多长？",
        "summary": (
            "欧盟AI Office 2025年7月24日发布《训练数据公开摘要模板》，分三大部分："
            "1）一般信息：提供者与模型标识、模态、各模态规模区间、训练数据的一般特征；"
            "2）数据来源清单：2.1 公开可用数据集；2.2.1 许可数据；2.2.2 私有数据集；2.3 网络抓取数据，需列出抓取内容量前10%的域名"
            "（中小企业为前5%或前1000个域名）；3）相关数据处理：3.1 文本与数据挖掘权利保留的遵守措施；3.2 移除非法内容的措施；可选补充信息。"
            "要求“总体全面但不技术细节”的简明叙述，没有固定字数；许可数据只需有限信息，私有数据集一般性描述，公开数据集需更详细披露。"
        ),
        "sources": [
            "https://digital-strategy.ec.europa.eu/en/library/explanatory-notice-and-template-public-summary-training-content-general-purpose-ai-models",
            "https://ec.europa.eu/newsroom/dae/redirection/document/118480",
            "https://digital-strategy.ec.europa.eu/en/faqs/template-general-purpose-ai-model-providers-summarise-their-training-content",
        ],
    },
    {
        "key": "F055",
        "query": "制药企业每年约2500万美元的量子投入，能把新药研发周期缩短多少？",
        "summary": (
            "现有来源（L.E.K. 生物制药量子计算报告、McKinsey、DDW）只给出定性判断：量子计算可缩短新药研发周期、降低成本、提高成功率；"
            "L.E.K. 估算每个新分子实体从发现到上市的研发投入约15亿–35亿美元，未来五年部分制药企业的量子年投入可达约2500万美元。"
            "但没有来源给出“缩短多少年/多少百分比”的量化数字。也就是说，2500万美元投入对应的研发周期缩短幅度，目前没有可引用的量化结论；"
            "只能回答方向（会缩短）而不能回答幅度。"
        ),
        "sources": [
            "https://www.lek.com/sites/default/files/insights/pdf-attachments/quantum-computing-biopharma.pdf",
            "https://www.ddw-online.com/how-quantum-computing-is-revolutionising-drug-development-34423-202504/",
            "https://arxiv.org/html/2408.13479v1",
        ],
    },
    {
        "key": "F060",
        "query": "2025年被新增进美国实体清单的65家中国实体具体是哪些公司？",
        "summary": (
            "2025年BIS分两批新增65家中国实体：3月28日42家、9月16日23家。"
            "3月28日42家：" + "；".join(MARCH_42) + "。"
            "9月16日23家：" + "；".join(SEP_23) + "。"
            "来源：美国联邦公报 2025-05426（2025-03-28）、2025-17893（2025-09-16）。"
        ),
        "sources": [
            "https://www.federalregister.gov/documents/2025/03/28/2025-05426/additions-and-modifications-to-the-entity-list",
            "https://www.federalregister.gov/documents/2025/09/16/2025-17893/additions-and-revisions-to-the-entity-list",
            "https://www.bis.gov/press-release/commerce-further-restricts-chinas-artificial-intelligence-advanced-computing-capabilities",
        ],
    },
    {
        "key": "F069",
        "query": "全国碳市场扩容后碳价具体涨了多少？",
        "summary": (
            "2025年全国碳市场实际扩围的是钢铁、水泥、铝冶炼三个行业（不是八个部门；化工、石化、民航、造纸计划到2027年纳入）。"
            "2025年全年配额成交量2.35亿吨、成交额146.30亿元；年底收盘价74.63元/吨，全年交易均价62.36元/吨。"
            "2024年综合价格收盘价区间69–106元/吨，年末收盘价97.49元/吨，较2023年末上涨22.75%。"
            "按同口径，2025年末74.63元/吨较2024年末97.49元/吨下降约23.4%，2025年碳价并未单边上涨；"
            "2025年8月底收盘价为69.30元/吨。来源：新华网2026-01-01、生态环境部《全国碳市场发展报告(2025)》。"
        ),
        "sources": [
            "http://www.news.cn/fortune/20260101/f1a3e548d93c4fc7bcf00efc409daaed/c.html",
            "https://www.mee.gov.cn/ywgz/ydqhbh/wsqtkz/202509/W020250927515316322073.pdf",
        ],
    },
]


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
    assert len(rows) == 50, len(rows)

    conn = sqlite3.connect(OUT_DB)
    now = datetime.now(timezone.utc)
    added = []
    for item in NEW_MEMORIES:
        mid = uuid.uuid4().hex
        vector = embed(item["summary"])
        assert len(vector) == VECTOR_DIM
        summary_hash = hashlib.sha256(" ".join(item["summary"].split()).encode("utf-8")).hexdigest()
        conn.execute(
            "INSERT INTO episodic_memories (id, scope, query, summary, source_urls, embedding, embedding_model, "
            "embedding_dim, run_id, summary_hash, created_at, last_used_at, use_count, status) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                mid,
                "mem-v3",
                item["query"],
                item["summary"],
                json.dumps(item["sources"], ensure_ascii=False),
                struct.pack(f"<{VECTOR_DIM}f", *vector),
                "ollama:bge-m3",
                VECTOR_DIM,
                uuid.uuid4().hex,
                summary_hash,
                now.isoformat(),
                None,
                0,
                "active",
            ),
        )
        added.append({"key": item["key"], "memory_id": mid, "summary_len": len(item["summary"]), "sources": item["sources"]})
        print("added", item["key"], mid[:8], len(item["summary"]))
        time.sleep(0.2)
    conn.commit()
    conn.close()

    rows = load_rows(OUT_DB)
    assert len(rows) == 55, len(rows)
    store = QdrantEpisodicStore(collection_name=COLLECTION, url=QDRANT_URL, vector_size=VECTOR_DIM)
    try:
        store._client.delete_collection(collection_name=COLLECTION)
    except Exception:
        pass
    written = 0
    for row in rows:
        record = EpisodicMemoryRecord(
            id=row["id"],
            scope=row["scope"],
            query=row["query"],
            summary=row["summary"],
            source_urls=json.loads(row["source_urls"]),
            embedding=list(struct.unpack(f"<{int(row['embedding_dim'])}f", row["embedding"])),
            embedding_model=row["embedding_model"],
            embedding_dim=int(row["embedding_dim"]),
            run_id=row["run_id"],
            summary_hash=row["summary_hash"],
            created_at=datetime.fromisoformat(row["created_at"]),
            last_used_at=datetime.fromisoformat(row["last_used_at"]) if row["last_used_at"] else None,
            use_count=int(row["use_count"]),
            status=row["status"],
        )
        status = store.upsert(record, build_lexical_data(record.query, record.summary))
        assert status == "written", (row["id"], status)
        written += 1
    count = store.count(scope="mem-v3")
    assert count == 55, count

    report = {
        "collection": COLLECTION,
        "sqlite": str(OUT_DB),
        "source_db": str(SRC_DB),
        "total": count,
        "written": written,
        "added": added,
        "lexical_profile_id": lexical_profile_id(),
    }
    (OUT_DIR / "build_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("expanded", count, "written", written)


if __name__ == "__main__":
    main()
