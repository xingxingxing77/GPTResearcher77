# -*- coding: utf-8 -*-
"""补库第四批：Q3（电池法规碳足迹+CBAM）、Q22（BM25 vs 向量）、Q24（RWD 知情同意/敏感信息/人遗出境）。"""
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
        "key": "eu_battery_carbon_cbam",
        "query": "欧盟电池法规碳足迹申报与CBAM碳价如何叠加、绿电能抵消哪部分",
        "summary": (
            "欧盟电池法规（EU）2023/1542 第7条要求按全生命周期核算并申报碳足迹：电动汽车电池从2025年2月18日起、"
            "轻型交通工具电池从2026年2月18日起、容量超过2kWh的工业电池从2028年2月18日起；申报需第三方验证，"
            "后续还有碳足迹性能等级和最高阈值。CBAM目前覆盖水泥、铝、化肥、钢铁、氢和电力六类货物，电池本身不是CBAM货物；"
            "但电池中的铝、钢等材料若以CBAM货物进口，可能被征碳成本。绿电采购主要降低范围二用电排放，"
            "不能抵消范围一直接排放和上游材料排放，因此只能降低电池碳足迹的一部分，也不能直接抵消CBAM对材料嵌入排放的收费。"
        ),
        "quote": (
            "carbon footprint declaration ... 18 February 2025 for electric vehicle batteries ... "
            "CBAM sectors: cement, aluminium, fertilisers, iron and steel, hydrogen and electricity."
        ),
        "sources": [
            "https://eur-lex.europa.eu/EN/legal-content/summary/sustainability-rules-for-batteries-and-waste-batteries.html",
            "https://eur-lex.europa.eu/eli/reg/2023/1542/oj",
            "https://taxation-customs.ec.europa.eu/carbon-border-adjustment-mechanism/cbam-sectors_en",
            "https://ghgprotocol.org/corporate-standard",
        ],
    },
    {
        "key": "bm25_vs_vector_chinese",
        "query": "中文场景BM25与向量检索谁更强、有无公认评测、分词器和行业语料影响",
        "summary": (
            "中文检索没有单一公认的“BM25 vs 向量谁更强”评测。BEIR 的零样本结果显示 BM25 是稳健基线，"
            "神经重排/后交互模型平均更好，但在域外任务优势有限。BGE-M3 同时提供稠密、稀疏（learned sparse，不是 BM25）"
            "和多向量检索，官方建议混合检索以兼顾语义与词面匹配。中文嵌入基准 C-MTEB 主要给 embedding 模型排名，"
            "不是 BM25 与向量的头对头；行业语料、分词器（jieba/字符级）和长文档切分缺乏统一公开对照。"
            "经验上，型号、专有名词、精确短语查询 BM25 更稳，语义改写/同义表达向量更强，混合通常最稳，"
            "但权重需按语料调。"
        ),
        "quote": (
            "Our results show BM25 is a robust baseline ... "
            "BGE-M3 supports both embedding retrieval and sparse retrieval; hybrid ranking improves retrieval."
        ),
        "sources": [
            "https://arxiv.org/abs/2104.08663",
            "https://arxiv.org/abs/2402.03216",
            "https://huggingface.co/BAAI/bge-m3",
            "https://arxiv.org/abs/2309.07597",
        ],
    },
    {
        "key": "rwd_consent_sensitive_genetic",
        "query": "真实世界研究与注册临床试验的知情同意、敏感个人信息和人类遗传资源出境差异",
        "summary": (
            "真实世界研究（RWD/RWE）与注册临床试验的合规差异：RWD 可用去标识化数据，若无法找到受试者、"
            "不涉及个人隐私和商业利益等，可向伦理委员会申请免除知情同意；注册临床试验按 GCP 须逐一取得受试者书面知情同意。"
            "医疗健康数据属于《个人信息保护法》第28条的敏感个人信息，处理需取得单独同意（第29条），并告知必要性和影响。"
            "涉及人类遗传资源材料出境的，须经科技部审批；仅利用我国人类遗传资源开展国际合作临床试验、不涉及材料出境的，"
            "不需要审批但需备案。医院数据用于 RWE 报药监，还要满足真实世界证据指导原则的数据治理和可追溯要求。"
        ),
        "quote": (
            "处理敏感个人信息应当取得个人的单独同意；医疗健康属于敏感个人信息。"
            "人类遗传资源材料出境须经审批；不涉及材料出境的国际合作临床试验不需要审批但需备案。"
        ),
        "sources": [
            "https://www.nhc.gov.cn/wjw/c100375/202302/902b4a1dc3af4aba862a6387e6e376dc.shtml",
            "https://www.cac.gov.cn/2021-08/20/c_1631050028355286.htm",
            "https://www.most.gov.cn/xxgk/xinxifenlei/fdzdgknr/fgzc/flfg/201906/t20190612_147044.html",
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
    out = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded3/build_report_batch4.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[after] SQLite {n_after} / Qdrant {q_after} added={len(added)} skipped={len(skipped)} consistent={consistent}")
    if not consistent:
        raise SystemExit("inconsistent")


if __name__ == "__main__":
    main()
