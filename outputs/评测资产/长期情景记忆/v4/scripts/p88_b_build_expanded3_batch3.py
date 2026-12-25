# -*- coding: utf-8 -*-
"""补库第三批：向 expanded3 追加 Q39（Robotaxi 数据）与 Q32（GDPR 域外+中国出境）两条官方来源记忆。"""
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

NEW = [
    {
        "key": "robotaxi_geo_data",
        "query": "Robotaxi车队高精地图与道路影像的境内存储和出境要求",
        "summary": (
            "按《汽车数据安全管理若干规定（试行）》第十一条，汽车数据处理者处理的重要数据应当依法在境内存储；"
            "因业务需要确需向境外提供的，应当通过国家网信部门会同国务院有关部门组织的安全评估。"
            "高精地图和道路环境信息通常按重要数据或测绘成果管理：导航电子地图制作甲级测绘资质的审批和管理由自然资源部负责，"
            "未经依法审批不得向外国组织或个人提供涉密测绘成果；测绘成果出境还要经测绘地理信息主管部门审批或安全评估。"
            "Robotaxi 车队采集的高精地图、道路影像若属于重要数据，原则上应境内存储，出境评估是硬门槛；"
            "一般道路影像是否属于重要数据，要按《规定》的重要数据范围和车企的年度报送口径判断。"
        ),
        "quote": (
            "第十一条 重要数据应当依法在境内存储，因业务需要确需向境外提供的，应当通过国家网信部门会同国务院有关部门组织的安全评估。"
            "导航电子地图制作甲级测绘资质的审批和管理，由自然资源部负责。"
        ),
        "sources": [
            "https://www.cac.gov.cn/2021-08/20/c_1631049984897667.htm",
            "https://zrzyhgh.wuhan.gov.cn/zwgk_18/zcfgyjd/gtzyl/202106/t20210611_1719086.shtml",
        ],
    },
    {
        "key": "gdpr_extraterritorial_cn_export",
        "query": "GDPR域外适用与中国数据出境规则的并行义务",
        "summary": (
            "GDPR 第3(2)条规定，在欧盟没有设立机构的外国企业，只要向欧盟境内个人提供商品或服务，或监控其在欧盟内的行为，就受 GDPR 域外适用。"
            "触发后须按第27条书面指定欧盟代表；按第30条维护处理活动记录；核心活动涉及大规模系统监控或敏感数据时，"
            "按第37条指定数据保护官；发生个人数据泄露须按第33条在72小时内通知监管机构。"
            "中国侧，向境外提供个人信息达到《促进和规范数据跨境流动规定》门槛（非敏感个人信息累计100万人以上、"
            "或敏感个人信息1万人以上）须申报数据出境安全评估；10万至100万非敏感、或1万人以下敏感，"
            "应订立标准合同或通过个人信息保护认证。两套规则并行：一家在华运营的欧洲 SaaS 公司可能同时触发 "
            "GDPR 域外义务和中国出境申报/本地代表要求，不能只按其中一套合规。"
        ),
        "quote": (
            "This Regulation applies to the processing of personal data of data subjects who are in the Union by a controller "
            "or processor not established in the Union ... the offering of goods or services ... or the monitoring of their behaviour. "
            "the controller shall ... not later than 72 hours after having become aware of it, notify the personal data breach."
        ),
        "sources": [
            "https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:02016R0679-20160504",
            "https://www.cac.gov.cn/2024-03/22/c_1712776611775634.htm",
        ],
    },
]


def embed(text):
    with httpx.Client(trust_env=False, timeout=120.0) as c:
        r = c.post(f"{OLLAMA}/api/embed", json={"model": "bge-m3-cpu", "input": text})
        r.raise_for_status()
        return r.json()["embeddings"][0]


def norm(s):
    return re.sub(r"\s+", "", s).lower()


def ngrams(s, n=3):
    return {s[i:i+n] for i in range(max(0, len(s) - n + 1))} if len(s) >= n else {s}


def main():
    conn = sqlite3.connect(DB); conn.row_factory = sqlite3.Row
    n_before = conn.execute("SELECT COUNT(*) FROM episodic_memories").fetchone()[0]
    with httpx.Client(trust_env=False, timeout=10) as c:
        q_before = c.get(f"{QDRANT}/collections/{COLL}").json()["result"]["points_count"]
    print(f"[before] SQLite {n_before} / Qdrant {q_before}")
    assert n_before == q_before, (n_before, q_before)
    hashes = {r["summary_hash"] for r in conn.execute("SELECT summary_hash FROM episodic_memories")}
    summaries = [r["summary"] for r in conn.execute("SELECT summary FROM episodic_memories")]
    store = QdrantEpisodicStore(collection_name=COLL, url=QDRANT, vector_size=DIM)
    added, skipped = [], []
    now = datetime.now(timezone.utc)
    for item in NEW:
        fact = " ".join(item["summary"].split())
        if not (250 <= len(fact) <= 1200):
            skipped.append({"key": item["key"], "reason": f"len={len(fact)}"})
            continue
        h = hashlib.sha256(fact.encode("utf-8")).hexdigest()
        if h in hashes:
            skipped.append({"key": item["key"], "reason": "duplicate"})
            continue
        g = ngrams(norm(fact)); dup = None
        for old in summaries:
            og = ngrams(norm(old)); u = len(g | og)
            if u and len(g & og) / u >= 0.5:
                dup = old[:50]; break
        if dup:
            skipped.append({"key": item["key"], "reason": f"near-duplicate: {dup}"})
            continue
        mid = uuid.uuid4().hex
        vec = embed(fact)
        rec = EpisodicMemoryRecord(
            id=mid, scope=SCOPE, query=item["query"], summary=fact,
            source_urls=item["sources"][:10], embedding=vec,
            embedding_model="ollama:bge-m3", embedding_dim=DIM,
            run_id=uuid.uuid4().hex, summary_hash=h, created_at=now,
        )
        store.upsert(rec, build_lexical_data(rec.query, rec.summary))
        conn.execute(
            "INSERT INTO episodic_memories (id, scope, query, summary, source_urls, embedding, embedding_model, "
            "embedding_dim, run_id, summary_hash, created_at, last_used_at, use_count, status) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (mid, SCOPE, rec.query, fact, json.dumps(rec.source_urls, ensure_ascii=False),
             struct.pack(f"<{DIM}f", *vec), "ollama:bge-m3", DIM,
             rec.run_id, h, now.isoformat(), None, 0, "active"),
        )
        hashes.add(h); summaries.append(fact)
        added.append({"key": item["key"], "memory_id": mid, "summary_len": len(fact),
                      "source": item["sources"][0], "quote": item["quote"]})
        print(f"[added] {item['key']} {mid[:8]} len={len(fact)}")
    conn.commit()
    n_after = conn.execute("SELECT COUNT(*) FROM episodic_memories").fetchone()[0]
    conn.close()
    with httpx.Client(trust_env=False, timeout=10) as c:
        q_after = c.get(f"{QDRANT}/collections/{COLL}").json()["result"]["points_count"]
    consistent = n_after == q_after == n_before + len(added)
    report = {"n_before": n_before, "n_after": n_after, "qdrant_before": q_before,
              "qdrant_after": q_after, "added": added, "skipped": skipped, "consistent": consistent}
    out = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded3/build_report_batch3.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[after] SQLite {n_after} / Qdrant {q_after} added={len(added)} skipped={len(skipped)} consistent={consistent}")
    if not consistent:
        raise SystemExit("inconsistent")


if __name__ == "__main__":
    main()
