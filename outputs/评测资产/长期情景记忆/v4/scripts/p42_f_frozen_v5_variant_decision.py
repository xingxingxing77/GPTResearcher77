# -*- coding: utf-8 -*-
"""设计实验配对评分汇总 + 预注册决策规则（plan/21 §3）应用。"""
import io
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
HANDOFF = ROOT / "outputs/评测资产/长期情景记忆/v4/dev/handoff"

key = json.loads((WORK / "frozen_v5_variant_key.json").read_text(encoding="utf-8"))
kmap = {k["entry_id"]: k for k in key["key"]}
scores = {}
for p in (1, 2):
    for r in json.loads((HANDOFF / f"v5_variant_scores_part{p}.json").read_text(encoding="utf-8")):
        scores[r["entry_id"]] = r["score"]
assert len(scores) == 82, len(scores)

# 配对汇总：variant × qid → (A 分, V 分)
pair = defaultdict(dict)
for eid, sc in scores.items():
    k = kmap[eid]
    pair[(k["variant"], k["qid"])]["A" if k["arm"] == "A" else "V"] = sc

v5 = json.loads((WORK / "frozen_set_v5.json").read_text(encoding="utf-8"))
v5q = {q["id"]: q for q in v5["queries"]}

summary = {}
for variant in ("B1", "B2", "B3"):
    rows = []
    for (v, qid), arms in pair.items():
        if v != variant:
            continue
        rows.append((qid, arms["A"], arms["V"]))
    n = len(rows)
    up = sum(1 for _q, a, vv in rows if vv > a)
    flat = sum(1 for _q, a, vv in rows if vv == a)
    down = sum(1 for _q, a, vv in rows if vv < a)
    mean_a = statistics.mean(a for _q, a, _vv in rows)
    mean_v = statistics.mean(vv for _q, _a, vv in rows)
    ge75_a = sum(1 for _q, a, _vv in rows if a >= 0.75)
    ge75_v = sum(1 for _q, _a, vv in rows if vv >= 0.75)
    detail = [(qid, a, vv, v5q[qid]["label"]) for qid, a, vv in rows if vv != a]
    summary[variant] = {
        "pairs": n, "up": up, "flat": flat, "down": down,
        "mean_A": round(mean_a, 4), "mean_V": round(mean_v, 4),
        "ge0.75_A": ge75_a, "ge0.75_V": ge75_v,
        "changed_pairs": detail,
    }
    print(f"[{variant}] 配对 {n}: {up} 升 / {flat} 平 / {down} 降 | 均值 {mean_a:.4f} -> {mean_v:.4f} | ≥0.75 {ge75_a} -> {ge75_v}")
    for qid, a, vv, label in detail:
        print(f"    {qid} ({label}): {a} -> {vv}")

print()
print("skipped pairs:", key["skipped_pairs"])
(WORK / "frozen_v5_variant_paired_scores.json").write_text(json.dumps({
    "note": "设计实验配对评分汇总（A=现状交付，V=变体交付；评分包匿名）。",
    "summary": summary,
}, ensure_ascii=False, indent=1), encoding="utf-8")
