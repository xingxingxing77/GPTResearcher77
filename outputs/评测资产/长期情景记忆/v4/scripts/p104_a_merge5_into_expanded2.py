# -*- coding: utf-8 -*-
"""plan/38 Part B：5 条补卡（batch5）expanded3→expanded2，向量+载荷原样复制。

用户 2026-11-22 裁决同意并入。前置断言：expanded2=238 点、5 个点 ID 均不在
expanded2；合并后 expanded2=243、载荷逐字段与 expanded3 一致。
回滚：按 5 个点 ID 从 expanded2 删除（记录在报告 JSON 里）。
"""
import io
import json
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
ROOT = Path(r"E:\GPT Researcher")

import httpx

QDRANT = "http://127.0.0.1:6333"
SRC = "gptr_memory_eval_v4_expanded3"
DST = "gptr_memory_eval_v4_expanded2"
TARGET_PREFIXES = ["863c4e1d", "f66569c2", "509113ed", "f96a6063", "4d59faa1"]
OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/expanded2_merge5_report.json"

c = httpx.Client(trust_env=False, timeout=60)


def count(coll):
    return c.get(f"{QDRANT}/collections/{coll}").json()["result"]["points_count"]


def scroll_all(coll, with_vector):
    points, offset = [], None
    while True:
        body = {"limit": 100, "with_payload": True, "with_vector": with_vector}
        if offset is not None:
            body["offset"] = offset
        r = c.post(f"{QDRANT}/collections/{coll}/points/scroll", json=body).json()["result"]
        points.extend(r["points"])
        offset = r.get("next_page_offset")
        if offset is None:
            return points


pre_dst_count = count(DST)
assert pre_dst_count == 238, f"expanded2 预期 238 点，实际 {pre_dst_count}，先核查再合并"

src_points = scroll_all(SRC, with_vector=True)
picked = {}
for p in src_points:
    mid = str((p.get("payload") or {}).get("memory_id") or "")
    for pref in TARGET_PREFIXES:
        if mid.startswith(pref):
            picked[pref] = p
assert len(picked) == 5, f"只找到 {len(picked)}/5，缺：{set(TARGET_PREFIXES) - set(picked)}"

dst_ids = {p["id"] for p in scroll_all(DST, with_vector=False)}
collisions = [str(p["id"]) for p in picked.values() if p["id"] in dst_ids]
assert not collisions, f"点 ID 冲突：{collisions}"

c.put(f"{QDRANT}/collections/{DST}/points",
      json={"points": [{"id": p["id"], "vector": p["vector"], "payload": p["payload"]}
                       for p in picked.values()]})
c.post(f"{QDRANT}/collections/{DST}/points",
       json={"points": [{"id": p["id"]} for p in picked.values()], "wait": True})
# upsert 即写；再强制刷一次 wait 确认可见

post_count = count(DST)
dst_all = {p["id"]: p for p in scroll_all(DST, with_vector=False)}
report = {"pre_points": pre_dst_count, "post_points": post_count,
          "cards": [], "all_payload_match": True}
FIELDS = ["memory_id", "run_id", "query", "summary", "source_urls", "scope",
          "embedding_model", "embedding_dim", "status", "created_at", "summary_hash"]
for pref, p in sorted(picked.items()):
    dst_p = dst_all.get(p["id"])
    assert dst_p is not None, f"{pref} 合并后不可见"
    diffs = {f: (p["payload"].get(f), dst_p["payload"].get(f))
             for f in FIELDS if p["payload"].get(f) != dst_p["payload"].get(f)}
    ok = not diffs
    report["all_payload_match"] = report["all_payload_match"] and ok
    report["cards"].append({
        "prefix": pref, "point_id": str(p["id"]),
        "memory_id": p["payload"].get("memory_id"),
        "query": p["payload"].get("query"),
        "payload_match": ok, "payload_diffs": {k: v for k, v in diffs.items()} if diffs else {},
        "vector_dims_src": len(p["vector"]) if isinstance(p["vector"], list) else None,
        "rollback_hint": f"DELETE {DST} points [{p['id']}]",
    })
assert post_count == 243, f"合并后应为 243 点，实际 {post_count}"
OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({k: report[k] for k in ("pre_points", "post_points", "all_payload_match")},
                 ensure_ascii=False), flush=True)
for card in report["cards"]:
    print(card["prefix"], card["memory_id"][:8], "payload_match=", card["payload_match"], flush=True)
