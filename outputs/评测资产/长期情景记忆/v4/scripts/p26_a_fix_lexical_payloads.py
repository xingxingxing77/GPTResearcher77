# -*- coding: utf-8 -*-
"""修复 gptr_memory_eval_v4_enriched 的缺失词法 payload。

背景：p26_a 构建时 store.upsert(rec) 未传 lexical，50 个点的
lexical_profile_id/term_frequencies/document_length 全为空，导致 BM25 无候选。
本脚本只补 payload，不改正记忆文本、不改向量。
"""
import json
import sys
from pathlib import Path

import httpx

ROOT = Path(r"E:\GPT Researcher")
sys.path.insert(0, str(ROOT))

from gpt_researcher.memory.lexical_profile import build_lexical_data, lexical_profile_id  # noqa: E402

QDRANT_URL = "http://127.0.0.1:6333"
COLLECTION = "gptr_memory_eval_v4_enriched"
EXPECTED_PROFILE = lexical_profile_id()


def scroll_all(client):
    points = []
    offset = None
    while True:
        body = {"limit": 64, "with_payload": True, "with_vector": False}
        if offset is not None:
            body["offset"] = offset
        resp = client.post(f"{QDRANT_URL}/collections/{COLLECTION}/points/scroll", json=body)
        resp.raise_for_status()
        result = resp.json()["result"]
        points.extend(result["points"])
        offset = result.get("next_page_offset")
        if offset is None:
            return points


with httpx.Client(timeout=30.0, trust_env=False) as client:
    points = scroll_all(client)
    assert len(points) == 50, len(points)
    payloads = []
    for point in points:
        p = point["payload"]
        lexical = build_lexical_data(p["query"], p["summary"])
        payloads.append({
            "id": point["id"],
            "payload": {
                "lexical_profile_id": lexical.profile_id,
                "term_frequencies": dict(lexical.term_frequencies),
                "document_length": int(lexical.document_length),
            },
        })
    # 逐点写入：payload 不同，不能用一次批量
    for item in payloads:
        r = client.post(f"{QDRANT_URL}/collections/{COLLECTION}/points/payload",
                        json={"payload": item["payload"], "points": [item["id"]]})
        r.raise_for_status()

    check = scroll_all(client)
    bad = [p["payload"].get("memory_id") for p in check
           if p["payload"].get("lexical_profile_id") != EXPECTED_PROFILE
           or p["payload"].get("document_length", 0) <= 0]
    print(f"[done] patched {len(payloads)} points, profile={EXPECTED_PROFILE}, bad={len(bad)}")
    print("sample:", json.dumps({
        "memory_id": check[0]["payload"]["memory_id"][:8],
        "profile": check[0]["payload"]["lexical_profile_id"],
        "doc_len": check[0]["payload"]["document_length"],
        "terms": len(check[0]["payload"]["term_frequencies"]),
    }, ensure_ascii=True))
    assert not bad, bad[:5]
