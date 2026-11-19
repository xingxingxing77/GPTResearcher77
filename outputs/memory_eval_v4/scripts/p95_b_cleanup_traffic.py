# -*- coding: utf-8 -*-
"""plan/33 收尾：只删除本批新增、且不在精选库 SQLite 的 Qdrant 点。"""
import json
import sqlite3
from pathlib import Path

import httpx

ROOT = Path(r"E:\GPT Researcher")
OUT = ROOT / "outputs/memory_eval_v4/prod_traffic_2026-11-19"
COLLECTION = "gptr_memory_eval_v4_expanded2"
SQLITE = ROOT / "outputs/memory_eval_v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
BASELINE = OUT / "baseline_points.json"


def main():
    baseline = set(map(str, json.loads(BASELINE.read_text(encoding="utf-8"))["point_ids"]))
    con = sqlite3.connect(f"file:{SQLITE.as_posix()}?mode=ro", uri=True)
    lib_ids = {str(r[0]) for r in con.execute("select id from episodic_memories")}
    con.close()

    c = httpx.Client(trust_env=False, timeout=30)
    points, offset = [], None
    while True:
        r = c.post(f"http://127.0.0.1:6333/collections/{COLLECTION}/points/scroll",
                   json={"limit": 256, "offset": offset,
                         "with_payload": True, "with_vector": False})
        r.raise_for_status()
        d = r.json()["result"]
        points.extend(d["points"])
        offset = d.get("next_page_offset")
        if offset is None:
            break

    to_delete, kept_dupes = [], []
    for p in points:
        pid = str(p["id"])
        mid = str(p["payload"].get("memory_id", ""))
        if pid in baseline:
            continue
        if mid in lib_ids:
            kept_dupes.append({"point_id": pid, "memory_id": mid})
            continue
        to_delete.append({"point_id": pid, "memory_id": mid,
                          "query": str(p["payload"].get("own_query", ""))[:80]})

    if to_delete:
        r = c.post(f"http://127.0.0.1:6333/collections/{COLLECTION}/points/delete",
                   json={"points": [x["point_id"] for x in to_delete]})
        r.raise_for_status()

    after = c.get(f"http://127.0.0.1:6333/collections/{COLLECTION}").json()["result"]["points_count"]
    report = {
        "baseline_points": len(baseline),
        "scanned_points": len(points),
        "deleted": len(to_delete),
        "kept_because_in_sqlite": kept_dupes,
        "deleted_items": to_delete,
        "points_after": after,
    }
    (OUT / "cleanup.json").write_text(json.dumps(report, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
    print(json.dumps({k: report[k] for k in
                      ("baseline_points", "scanned_points", "deleted", "points_after")},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
