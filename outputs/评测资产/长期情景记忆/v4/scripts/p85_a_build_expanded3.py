# -*- coding: utf-8 -*-
"""plan/32 补库试点：复制 expanded2 → expanded3，追加 3 条带官方来源的记忆。

不改 expanded2（冻结基线）。新集合：gptr_memory_eval_v4_expanded3。
输入：手工核对过的 3 条事实（官方来源 + 原文引句）。
输出：data_gap_expanded3/mem_v3_expanded3.sqlite3、build_report.json
"""
import hashlib
import io
import json
import os
import re
import shutil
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

SRC_DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
DST_DIR = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded3"
DST_DB = DST_DIR / "mem_v3_expanded3.sqlite3"
SRC_COLL = "gptr_memory_eval_v4_expanded2"
DST_COLL = "gptr_memory_eval_v4_expanded3"
QDRANT = "http://127.0.0.1:6333"
OLLAMA = "http://127.0.0.1:11434"
VECTOR_DIM = 1024
SCOPE = "mem-v3"
EMBED_MODEL_ID = "ollama:bge-m3"

NEW_MEMORIES = [
    {
        "key": "eu_ev_tariff",
        "query": "欧盟2024年对中国纯电动车加征反补贴税的税率、期限和基础关税关系",
        "summary": (
            "2024年10月29日欧盟确认对自中国进口的纯电动乘用车征收最终反补贴税，自2024年10月30日起适用，期限5年："
            "比亚迪集团17.0%、吉利集团18.8%、上汽集团35.3%；特斯拉上海7.8%；其他合作企业20.7%，其他不合作企业35.3%。"
            "该反补贴税在欧盟原有10%标准进口关税之外加征，因此上汽等最高税率企业的综合税负约为45.3%。"
            "措施针对新的纯电动乘用车（含增程式），不包括L类车辆和摩托车。欧委会称调查认定中国纯电动车价值链受益于不公平补贴，"
            "并对欧盟产业造成损害威胁。2024年7月4日起征收的临时反补贴税不再追缴，进口商可凭证据申请退还已缴税款。"
        ),
        "quote": (
            "Chinese exporting producers are subject to the following countervailing duties for a period of five years: "
            "BYD Group: 17.0%. Geely Group: 18.8%. SAIC Group: 35.3%..."
        ),
        "sources": [
            "https://trade.ec.europa.eu/access-to-markets/en/news/eu-commission-imposes-countervailing-duties-imports-battery-electric-vehicles-bevs-china",
            "https://www.cer.eu/insights/eus-drive-china-what-ev-tariffs-mean-europe",
        ],
        "confidence": "高",
    },
    {
        "key": "us_export_controls_2024_12",
        "query": "美国2024年12月对华出口管制新规的HBM和实体清单内容",
        "summary": (
            "2024年12月2日，美国商务部工业与安全局（BIS）宣布一揽子对华出口管制新规：新增对24类半导体制造设备和3类软件开发/生产工具的管制；"
            "新增对高带宽内存（HBM）的管制，适用于美国原产HBM以及受先进计算外国直接产品规则约束的外国生产HBM；"
            "新增140家实体进入实体清单，并修改14家现有条目。新规当日生效，部分管制有延迟合规期至2024年12月31日。"
            "新规还包括对电子计算机辅助设计（ECAD）和计算机辅助设计（TCAD）软件及技术的限制，并明确软件密钥也受出口管制。"
            "BIS称此举旨在限制中国生产可用于军事用途的先进节点半导体和人工智能能力。"
        ),
        "quote": (
            "The rules include new controls on 24 types of semiconductor manufacturing equipment and 3 types of software tools ...; "
            "new controls on high-bandwidth memory (HBM); ... 140 Entity List additions and 14 modifications..."
        ),
        "sources": [
            "https://www.bis.gov/press-release/commerce-strengthens-export-controls-restrict-chinas-capability-produce-advanced-semiconductors-military",
            "https://public-inspection.federalregister.gov/2024-28270.pdf",
        ],
        "confidence": "高",
    },
    {
        "key": "cn_nev_tax_2026",
        "query": "中国2026—2027年新能源汽车车辆购置税减免政策",
        "summary": (
            "中国财政部、税务总局、工业和信息化部2023年6月发布公告：对购置日期在2024年1月1日至2025年12月31日期间的新能源汽车免征车辆购置税，"
            "每辆新能源乘用车免税额不超过3万元；对购置日期在2026年1月1日至2027年12月31日期间的新能源汽车减半征收车辆购置税，"
            "每辆新能源乘用车减税额不超过1.5万元。政策将减免力度分年度逐步退坡，2024年至2027年减免车辆购置税规模总额预计约5200亿元。"
            "2025年10月三部门又公告了2026—2027年享受减免政策的新能源汽车产品技术要求，2026年1月1日起列入减免税目录的车型需符合新要求。"
        ),
        "quote": (
            "对购置日期在2026年1月1日至2027年12月31日期间的新能源汽车减半征收车辆购置税，"
            "其中，每辆新能源乘用车减税额不超过1.5万元。"
        ),
        "sources": [
            "https://www.mof.gov.cn/zhengwuxinxi/caijingshidian/xinhuanet/202306/t20230625_3891974.htm",
            "http://finance.people.com.cn/n1/2025/1009/c1004-40578559.html",
        ],
        "confidence": "高",
    },
]


def embed(text: str) -> list[float]:
    with httpx.Client(trust_env=False, timeout=120.0) as client:
        r = client.post(f"{OLLAMA}/api/embed", json={"model": "bge-m3-cpu", "input": text})
        r.raise_for_status()
        return r.json()["embeddings"][0]


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s).lower()


def ngrams(s: str, n: int = 3) -> set[str]:
    return {s[i:i + n] for i in range(max(0, len(s) - n + 1))} if len(s) >= n else {s}


def ensure_collection() -> None:
    with httpx.Client(trust_env=False, timeout=10.0) as client:
        r = client.get(f"{QDRANT}/collections/{DST_COLL}")
        if r.status_code == 200:
            return
        r = client.put(f"{QDRANT}/collections/{DST_COLL}", json={"vectors": {"size": VECTOR_DIM, "distance": "Cosine"}})
        r.raise_for_status()


def copy_points() -> int:
    copied = 0
    offset = None
    with httpx.Client(trust_env=False, timeout=60.0) as client:
        while True:
            body = {"limit": 100, "with_payload": True, "with_vector": True}
            if offset is not None:
                body["offset"] = offset
            r = client.post(f"{QDRANT}/collections/{SRC_COLL}/points/scroll", json=body)
            r.raise_for_status()
            result = r.json()["result"]
            points = result.get("points") or []
            if points:
                r = client.put(f"{QDRANT}/collections/{DST_COLL}/points?wait=true", json={"points": points})
                r.raise_for_status()
                copied += len(points)
            offset = result.get("next_page_offset")
            if not offset:
                break
    return copied


def main() -> None:
    DST_DIR.mkdir(parents=True, exist_ok=True)
    if not DST_DB.exists():
        shutil.copy2(SRC_DB, DST_DB)
    ensure_collection()
    conn = sqlite3.connect(DST_DB)
    conn.row_factory = sqlite3.Row
    n_before = conn.execute("SELECT COUNT(*) FROM episodic_memories").fetchone()[0]
    with httpx.Client(trust_env=False, timeout=10.0) as client:
        q_before = client.get(f"{QDRANT}/collections/{DST_COLL}").json()["result"]["points_count"]
    print(f"[before] SQLite {n_before} / Qdrant {q_before}")
    if q_before < n_before:
        copied = copy_points()
        with httpx.Client(trust_env=False, timeout=10.0) as client:
            q_before = client.get(f"{QDRANT}/collections/{DST_COLL}").json()["result"]["points_count"]
        print(f"[copy] {copied} points -> Qdrant {q_before}")
    assert n_before == q_before, (n_before, q_before)

    existing_hashes = {r["summary_hash"] for r in conn.execute("SELECT summary_hash FROM episodic_memories")}
    existing_summaries = [r["summary"] for r in conn.execute("SELECT summary FROM episodic_memories")]
    store = QdrantEpisodicStore(collection_name=DST_COLL, url=QDRANT, vector_size=VECTOR_DIM)
    added, skipped = [], []
    now = datetime.now(timezone.utc)
    for item in NEW_MEMORIES:
        fact = " ".join(item["summary"].split())
        if not (250 <= len(fact) <= 1200):
            skipped.append({"key": item["key"], "reason": f"len={len(fact)}"})
            continue
        s_hash = hashlib.sha256(fact.encode("utf-8")).hexdigest()
        if s_hash in existing_hashes:
            skipped.append({"key": item["key"], "reason": "duplicate"})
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
            skipped.append({"key": item["key"], "reason": f"near-duplicate: {dup}"})
            continue
        mid = uuid.uuid4().hex
        vector = embed(fact)
        assert len(vector) == VECTOR_DIM
        record = EpisodicMemoryRecord(
            id=mid, scope=SCOPE, query=item["query"], summary=fact,
            source_urls=item["sources"][:10], embedding=vector,
            embedding_model=EMBED_MODEL_ID, embedding_dim=VECTOR_DIM,
            run_id=uuid.uuid4().hex, summary_hash=s_hash, created_at=now,
        )
        lexical = build_lexical_data(record.query, record.summary)
        store.upsert(record, lexical)
        conn.execute(
            "INSERT INTO episodic_memories (id, scope, query, summary, source_urls, embedding, embedding_model, "
            "embedding_dim, run_id, summary_hash, created_at, last_used_at, use_count, status) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (mid, SCOPE, record.query, fact, json.dumps(record.source_urls, ensure_ascii=False),
             struct.pack(f"<{VECTOR_DIM}f", *vector), EMBED_MODEL_ID, VECTOR_DIM,
             record.run_id, s_hash, now.isoformat(), None, 0, "active"),
        )
        existing_hashes.add(s_hash)
        existing_summaries.append(fact)
        added.append({"key": item["key"], "memory_id": mid, "summary_len": len(fact),
                      "source": item["sources"][0], "quote": item["quote"]})
        print(f"[added] {item['key']} {mid[:8]} len={len(fact)}")
    conn.commit()
    n_after = conn.execute("SELECT COUNT(*) FROM episodic_memories").fetchone()[0]
    conn.close()
    with httpx.Client(trust_env=False, timeout=10.0) as client:
        q_after = client.get(f"{QDRANT}/collections/{DST_COLL}").json()["result"]["points_count"]
    consistent = n_after == q_after == n_before + len(added)
    report = {"src": SRC_COLL, "dst": DST_COLL, "n_before": n_before, "n_after": n_after,
              "qdrant_before": q_before, "qdrant_after": q_after, "added": added,
              "skipped": skipped, "consistent": consistent}
    (DST_DIR / "build_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[after] SQLite {n_after} / Qdrant {q_after} added={len(added)} skipped={len(skipped)} consistent={consistent}")
    if not consistent:
        raise SystemExit("build inconsistent")


if __name__ == "__main__":
    main()
