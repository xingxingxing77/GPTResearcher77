# -*- coding: utf-8 -*-
"""plan/36：给 expanded3 补 5 条缺口记忆（评分样本补足 17 条用）。来源均为官方/权威页。"""
import hashlib
import io
import json
import os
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

MEMORIES = [
    {
        "key": "willow_105q",
        "query": "谷歌 Willow 量子芯片的物理量子比特数和随机电路采样基准",
        "summary": (
            "2024年12月9日，谷歌发布Willow超导量子芯片，含105个物理量子比特，是Sycamore的继任者。"
            "谷歌称在随机电路采样（RCS）基准上，Willow用不到5分钟完成的一项计算，当前最快超级计算机需约10^25年（10 septillion年）；"
            "芯片还展示了随着比特数增加、错误率下降的量子纠错进展。Willow在量子纠错和性能上较前代显著提升，"
            "谷歌称其为构建有用的大规模量子计算机铺路。该基准衡量量子处理器在特定随机线路上的计算能力，不等同于通用计算优势。"
            "来源：Google官方博客（2024-12-09）。"
        ),
        "sources": ["https://blog.google/innovation-and-ai/technology/research/google-willow-quantum-chip/"],
    },
    {
        "key": "storage_2024",
        "query": "截至2024年底中国新型储能累计装机与锂离子电池占比",
        "summary": (
            "国家能源局2025年1月23日发布会及《中国新型储能发展报告（2025）》：截至2024年底，"
            "全国已建成投运新型储能项目累计装机7376万千瓦/1.68亿千瓦时，约为“十三五”末的20倍，"
            "较2023年底增长超过130%，平均储能时长2.3小时。技术路线中锂离子电池储能占主导，"
            "约占已投产装机的96.4%；压缩空气储能、液流电池等为其他路线。分地域看，内蒙古、新疆、山东等省区装机领先，"
            "新型储能调度运用水平持续提升。2024年新型储能等效利用小时数约1000小时；"
            "10万千瓦及以上大型项目装机占比62.3%，4小时及以上长时项目占比15.4%。"
        ),
        "sources": [
            "https://www.nea.gov.cn/20250123/3e5379eb74b94d94bcdaf556268ad466/c.html",
            "http://www.nea.gov.cn/20250731/1d40d09f75714280a9218d5bea178fbd/202507311d40d09f75714280a9218d5bea178fbd_453d9a0609da1d4456a8b12d843bd256cf.pdf",
        ],
    },
    {
        "key": "wind_solar_util_2024",
        "query": "2024年全国风电、光伏发电利用率及口径",
        "summary": (
            "国家能源局《2024年可再生能源并网运行情况》：2024年全国风电平均利用率95.9%，"
            "光伏发电利用率96.8%（同比降低1.1个百分点）；风电发电量9916亿千瓦时、光伏发电量8341亿千瓦时。"
            "2024年光伏新增装机2.78亿千瓦、风电新增7982万千瓦；截至2024年底光伏装机8.86亿千瓦、风电5.21亿千瓦。"
            "利用率通常按实际发电量与理论可发电量之比计算；官方公开口径未逐项说明是否扣除跨省外送与市场化交易让利，"
            "分省限电损失电量也未系统公布。2024年全国可再生能源发电量3.46万亿千瓦时，约占全部发电量35%；"
            "风电太阳能发电量合计1.83万亿千瓦时，同比增长27%。"
        ),
        "sources": [
            "https://www.nea.gov.cn/20250221/e10f363cabe3458aaf78ba4558970054/c.html",
            "https://www.nea.gov.cn/20251113/cc1fb0298a2944f8bd5441f67c9be9b3/20251113cc1fb0298a2944f8bd5441f67c9be9b3_54b6e6c1674e9c4bdca1cdfb4cbb16b477.doc",
        ],
    },
    {
        "key": "cbam_phasein",
        "query": "CBAM 2026-2030 免费配额退出与隐含排放付费比例",
        "summary": (
            "欧盟CBAM与EU ETS免费配额退出挂钩：CBAM factor 2026年97.5%、2027年95%、2028年90%、2029年77.5%、2030年51.5%；"
            "对应实际付费比例为2.5%、5%、10%、22.5%、48.5%（2031年61%、2032年73.5%、2033年86%，2034年100%）。"
            "CBAM覆盖水泥、钢铁、铝、化肥、电力和氢；2034年起完全取消免费配额。"
            "CBAM证书价格与EU ETS配额价格挂钩，进口商须申报内含排放并接受核查；"
            "原产国已缴碳价可抵扣，但抵扣系数、能源间接成本补偿与出口退税细则尚未明确。"
        ),
        "sources": [
            "https://climat.be/cbam-en/cbam-certificates/gradual-cbam-phase-in",
            "https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX%3A32023R0956",
        ],
    },
    {
        "key": "bd_license_out",
        "query": "中国创新药对外授权总额与首付款比例",
        "summary": (
            "医药魔方NextPharma数据：2025年中国创新药BD出海授权全年交易总金额1356.55亿美元、首付款70亿美元、交易157起；"
            "首付款约占总金额5.2%，其余多为里程碑付款。里程碑触发条件、销售分成比例与退款条款多未披露，"
            "新设公司（NewCo）结构下实际现金流入难以核验，因此仅凭“总额数十亿美元”难判断交易真实价值。"
            "单笔交易总额通常包含尚未触发的里程碑，首付款才是当期确定性较高的现金；"
            "2025年首付款70亿美元，首付款占比约5.2%，单笔常见“首付+里程碑+销售分成”结构；"
            "2024–2025年多笔中国创新药对外授权交易总额超过10亿美元。"
        ),
        "sources": [
            "https://www.pharmcube.com/newsLibrary/detail?id=aca4b90c9c543997b4c35b3e133acdcf",
            "https://www.21jingji.com/article/20251223/herald/102d905a6d2a7190ad9f5da54d124a1d.html",
        ],
    },
]


def embed(text):
    with httpx.Client(trust_env=False, timeout=120.0) as c:
        r = c.post(f"{OLLAMA}/api/embed", json={"model": "bge-m3-cpu", "input": text})
        r.raise_for_status()
        return r.json()["embeddings"][0]


def main():
    conn = sqlite3.connect(DB)
    n_before = conn.execute("SELECT COUNT(*) FROM episodic_memories").fetchone()[0]
    with httpx.Client(trust_env=False, timeout=10) as c:
        q_before = c.get(f"{QDRANT}/collections/{COLL}").json()["result"]["points_count"]
    assert n_before == q_before, (n_before, q_before)
    store = QdrantEpisodicStore(collection_name=COLL, url=QDRANT, vector_size=DIM)
    added = []
    for mem in MEMORIES:
        fact = " ".join(mem["summary"].split())
        assert 250 <= len(fact) <= 1200, (mem["key"], len(fact))
        h = hashlib.sha256(fact.encode("utf-8")).hexdigest()
        if conn.execute("SELECT 1 FROM episodic_memories WHERE summary_hash=?", (h,)).fetchone():
            print("duplicate, skip", mem["key"], flush=True)
            continue
        mid = uuid.uuid4().hex
        vec = embed(fact)
        rec = EpisodicMemoryRecord(
            id=mid, scope=SCOPE, query=mem["query"], summary=fact,
            source_urls=mem["sources"], embedding=vec, embedding_model="ollama:bge-m3",
            embedding_dim=DIM, run_id=uuid.uuid4().hex, summary_hash=h,
            created_at=datetime.now(timezone.utc),
        )
        store.upsert(rec, build_lexical_data(rec.query, rec.summary))
        conn.execute(
            "INSERT INTO episodic_memories (id, scope, query, summary, source_urls, embedding, embedding_model, "
            "embedding_dim, run_id, summary_hash, created_at, last_used_at, use_count, status) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (mid, SCOPE, rec.query, fact, json.dumps(mem["sources"], ensure_ascii=False),
             struct.pack(f"<{DIM}f", *vec), "ollama:bge-m3", DIM,
             rec.run_id, h, datetime.now(timezone.utc).isoformat(), None, 0, "active"),
        )
        conn.commit()
        added.append({"key": mem["key"], "memory_id": mid, "summary_len": len(fact)})
        print("added", mem["key"], mid, len(fact), flush=True)
    n_after = conn.execute("SELECT COUNT(*) FROM episodic_memories").fetchone()[0]
    conn.close()
    with httpx.Client(trust_env=False, timeout=10) as c:
        q_after = c.get(f"{QDRANT}/collections/{COLL}").json()["result"]["points_count"]
    report = {"n_before": n_before, "n_after": n_after, "qdrant_after": q_after,
              "consistent": n_after == q_after, "added": added}
    out = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded3/build_report_batch5.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("n_before", "n_after", "qdrant_after", "consistent")},
                     ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
