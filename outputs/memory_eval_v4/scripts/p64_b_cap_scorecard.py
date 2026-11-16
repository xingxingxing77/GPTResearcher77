# -*- coding: utf-8 -*-
"""步骤 4：把"核心缺失"的部分-数据缺口题上限压到 0.5，算 capped 敏感性读数。

官方 frozen_v8_scorecard.json 不动；本脚本只产出 frozen_v8_scorecard_capped.json。
"""
import io
import json
import statistics
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
W = Path(r"E:\GPT Researcher\outputs\memory_eval_v4\frozen\work")
finals = json.loads((W / "frozen_v8_final_scores.json").read_text(encoding="utf-8"))["rows"]
group = json.loads((W / "frozen_w8_partial_grouping.json").read_text(encoding="utf-8"))
core = set(json.loads((W / "frozen_v8_core_missing.json").read_text(encoding="utf-8"))["core"])
official = json.loads((W / "frozen_v8_scorecard.json").read_text(encoding="utf-8"))

gap_rows = [r for r in finals if r["qid"] in set(group["data_gap"])]


def stats(scores):
    n = len(scores)
    return {"n": n, "mean": round(statistics.mean(scores), 4),
            "ge_0.5": sum(1 for s in scores if s >= 0.5),
            "ge_0.75": sum(1 for s in scores if s >= 0.75),
            "eq_1.0": sum(1 for s in scores if s >= 1.0)}


official_scores = [r["final_score"] for r in gap_rows]
capped_scores = [min(r["final_score"], 0.5) if r["qid"] in core else r["final_score"] for r in gap_rows]
changed = [(r["qid"], r["final_score"], 0.5) for r in gap_rows if r["qid"] in core and r["final_score"] > 0.5]

out = {
    "note": "部分-数据缺口块的评分口径敏感性：core-missing 题的答案上限压到 0.5；官方分不变。",
    "official_block": official["blocks"]["部分-数据缺口"],
    "official_recomputed": stats(official_scores),
    "capped_block": stats(capped_scores),
    "core_qids": sorted(core),
    "capped_changes": changed,
    "delta_ge0.75": stats(capped_scores)["ge_0.75"] - stats(official_scores)["ge_0.75"],
    "delta_mean": round(stats(capped_scores)["mean"] - stats(official_scores)["mean"], 4),
}
(W / "frozen_v8_scorecard_capped.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False, indent=1))
