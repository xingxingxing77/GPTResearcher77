# -*- coding: utf-8 -*-
"""补库第二批：向 expanded3 追加 3 条官方来源记忆（H26 / Q28+Q36 / Q27）。"""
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
        "key": "hk_stablecoin_capital_reserve",
        "query": "香港稳定币持牌发行人的最低资本和储备资产要求",
        "summary": (
            "香港《稳定币条例》下的持牌稳定币发行人须满足：非银行申请人的最低实缴股本不少于2500万港元，"
            "或等值的可自由兑换货币，或金管局认可的其他财务资源达到等值；储备资产按每种稳定币分池隔离，"
            "市值在任何时候不得低于该种稳定币流通面值，并应结合风险状况保持适当的超额抵押；"
            "储备资产须与稳定币锚定资产一致，托管人为持牌银行或金管局认可的合格托管人。"
            "条例于2025年8月1日生效，由香港金管局负责发牌和监管。储备资产须接受独立第三方定期鉴证和审计，"
            "发行人须维持足够流动资金并处理有效赎回请求。上述门槛来自金管局发牌说明及监管指引，"
            "条例本身和生效公告未列出具体数字。"
        ),
        "quote": (
            "The paid-up share capital of the applicant is not less than HKD25,000,000 ... "
            "the market value of the specified reserve assets pool ... must be at all times at least "
            "equal to the par value of the outstanding specified stablecoins..."
        ),
        "sources": [
            "https://www.hkma.gov.hk/media/eng/doc/key-functions/ifc/stablecoin-issuers/Explanatory_Notes_on_Licensing_of_Stablecoin_Issuers_eng.pdf",
            "https://www.hkma.gov.hk/eng/key-functions/international-financial-centre/stablecoin-issuers/",
        ],
    },
    {
        "key": "cn_grain_gmo_pilot",
        "query": "2024年中国粮食产量与转基因玉米大豆商业化试点范围",
        "summary": (
            "2024年中国粮食产量首次突破1.4万亿斤，达到1.413万亿斤（国家统计局/农业农村部）；"
            "国家统计局公告显示2024年全国粮食播种面积119319千公顷。"
            "转基因玉米大豆商业化试点：2022年在内蒙古、云南个别县旗的农户大田开展；"
            "2023年扩至河北、内蒙古、吉林、四川、云南5省20个县，并在甘肃开展制种；"
            "2024年中央一号文件要求“推动生物育种产业化扩面提速”；2025年中央一号文件提出“继续推进生物育种产业化”。"
            "全国实际种植面积没有官方统一公布，媒体口径的2024年约1000万亩、8省区只能作参考，不能当官方统计。"
        ),
        "quote": (
            "2024年，我国粮食产量首次突破1.4万亿斤，达到1.413万亿斤。"
            "2023年，试点范围进一步又扩展到河北、内蒙古、吉林、四川、云南5个省份20个县，并在甘肃开展制种。"
            "继续推进生物育种产业化。"
        ),
        "sources": [
            "https://www.news.cn/politics/20250120/a74efc54f5184126921b9810c52c503c/c.html",
            "https://www.saas.pku.edu.cn/xwzx/zhxw/afc2e642be0d4bcab91764beea12a1b4.htm",
            "https://m.12371.gov.cn/content/2025-02/23/content_484970.html",
            "https://www.stats.gov.cn/sj/zxfb/202412/t20241213_1957744.html",
        ],
    },
    {
        "key": "cn_nuclear_cop28",
        "query": "2022—2024年中国核准核电机组数量与COP28三倍核电目标",
        "summary": (
            "中国2022年、2023年各核准10台核电机组，2024年核准11台（分布在5个项目，包括江苏徐圩一期、"
            "广东陆丰一期、山东招远一期、浙江三澳二期等），连续多年保持每年10台以上的核准节奏。"
            "2021年核准5台，2025年核准10台，2022—2025连续四年每年10台及以上。"
            "COP28于2023年12月发布《三倍核能宣言》，"
            "提出到2050年将全球核能装机容量在2020年基础上提高两倍（即三倍），多方解读对应约1200 GW；"
            "该目标不具法律约束力，由签约国自愿推进。中国2024年11台的核准规模与全球三倍目标的对应关系，"
            "主要是节奏上的延续，而不是对某一具体年度装机的承诺。"
        ),
        "quote": (
            "从2019年至目前，我国核准核电机组数量分别为6台、4台、5台、10台、10台、11台、10台。"
            "Working together to advance a goal of tripling nuclear energy capacity globally by 2050."
        ),
        "sources": [
            "https://paper.people.com.cn/zgnyb/pc/content/202505/05/content_30072184.html",
            "https://www.china-nea.cn/site/content/46849.html",
            "https://www.energy.gov/articles/cop28-countries-launch-declaration-triple-nuclear-energy-capacity-2050-recognizing-key",
            "https://oecd-nea.org/jcms/pl_88702/countries-launch-joint-declaration-to-triple-nuclear-energy-capacity-by-2050-at-cop28",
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
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    n_before = conn.execute("SELECT COUNT(*) FROM episodic_memories").fetchone()[0]
    with httpx.Client(trust_env=False, timeout=10) as c:
        q_before = c.get(f"{QDRANT}/collections/{COLL}").json()["result"]["points_count"]
    print(f"[before] SQLite {n_before} / Qdrant {q_before}")
    assert n_before == q_before == 241, (n_before, q_before)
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
    out = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded3/build_report_batch2.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[after] SQLite {n_after} / Qdrant {q_after} added={len(added)} skipped={len(skipped)} consistent={consistent}")
    if not consistent:
        raise SystemExit("inconsistent")


if __name__ == "__main__":
    main()
