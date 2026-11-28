# -*- coding: utf-8 -*-
"""全量重评·子代理盲评汇总：新旧两包在同一评估员（会话子代理）下的分块统计与配对差。

输入：rescore_subagent_eval/{blind_map.json, ratings_chunk_01..10.json}
输出：rescore_subagent_eval/computed_subagent.json
"""
import json
from pathlib import Path

W = Path(r"E:\GPT Researcher\outputs\memory_eval_v4\frozen\work")
D = W / "rescore_subagent_eval"
COLL_LABEL = "direct_single", "direct_double", "partial", "irrelevant"

v8 = json.loads((W / "frozen_set_v8.json").read_text(encoding="utf-8"))["queries"]
LABEL = {q["id"]: q.get("label") for q in v8}
mapping = json.loads((D / "blind_map.json").read_text(encoding="utf-8"))

ratings = {}
for i in range(1, 11):
    ratings.update(json.loads((D / f"ratings_chunk_{i:02d}.json").read_text(encoding="utf-8")))
valid = {k: v for k, v in ratings.items() if isinstance(v, dict) and "score_1" in v}
print(f"ratings: {len(valid)}/600 有效", flush=True)
missing = [e for e in mapping if e not in valid]
if missing:
    print("缺失:", missing[:20], flush=True)

def block_stats(pkg):
    blocks = {}
    for eid, m in mapping.items():
        if m["pkg"] != pkg or eid not in valid:
            continue
        b = blocks.setdefault(LABEL.get(m["qid"], "?"), {"n": 0, "scores": [], "ge": 0, "gap": 0, "fab": 0, "low": []})
        s = float(valid[eid]["score_1"])
        b["n"] += 1
        b["scores"].append(s)
        b["ge"] += int(s >= 0.75)
        b["gap"] += int(valid[eid].get("gap_honesty_1", 0))
        b["fab"] += int(valid[eid].get("fabrication_1", 0))
        if s < 0.5:
            b["low"].append(m["qid"])
    return {k: {"n": v["n"], "mean": round(sum(v["scores"]) / v["n"], 4) if v["n"] else None,
                "ge_0.75": f"{v['ge']}/{v['n']}", "honest": f"{v['gap']}/{v['n']}",
                "fabrication": v["fab"], "low_lt_0.5": v["low"]}
            for k, v in blocks.items()}

new_stats = block_stats("new")
old_stats = block_stats("old")

# 同一评估员下的逐题配对（同 qid 新旧答案）
by_pkg = {}
for eid, m in mapping.items():
    if eid in valid:
        by_pkg.setdefault(m["qid"], {})[m["pkg"]] = float(valid[eid]["score_1"])
paired = {}
for qid, d in by_pkg.items():
    if "new" in d and "old" in d:
        paired.setdefault(LABEL.get(qid, "?"), []).append((d["new"] - d["old"], qid))
paired_out = {}
for blk, diffs in paired.items():
    diffs.sort()
    paired_out[blk] = {
        "n": len(diffs),
        "mean_diff": round(sum(d for d, _ in diffs) / len(diffs), 4),
        "up": sum(1 for d, _ in diffs if d > 0),
        "same": sum(1 for d, _ in diffs if d == 0),
        "down": sum(1 for d, _ in diffs if d < 0),
        "top_up": [{"qid": q, "diff": round(d, 2)} for d, q in sorted(diffs, reverse=True)[:5]],
        "top_down": [{"qid": q, "diff": round(d, 2)} for d, q in diffs[:5]],
    }

out = {"n_rated": len(valid), "new_blocks": new_stats, "old_blocks_same_evaluator": old_stats,
       "paired_same_evaluator": paired_out}
(D / "computed_subagent.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({"new_blocks": new_stats, "old_blocks_same_evaluator": old_stats,
                  "paired": paired_out}, ensure_ascii=False, indent=1))
