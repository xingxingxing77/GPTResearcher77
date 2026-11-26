# -*- coding: utf-8 -*-
"""plan/54 全量重评计算：合并三批评分 → 按分块出新基线。

输入：rescore_full/ratings_part{1,2,3}.json、key.json、answers.json（仅取 label）
输出：rescore_full/computed_full.json
"""
import json
from pathlib import Path

PKG = Path(r"E:\GPT Researcher\outputs\memory_eval_v4\frozen\work\rescore_full")


def main():
    key = json.loads((PKG / "key.json").read_text(encoding="utf-8"))
    answers = json.loads((PKG / "answers.json").read_text(encoding="utf-8"))
    ratings = {}
    for part in ("ratings_part1.json", "ratings_part2.json", "ratings_part3.json"):
        p = PKG / part
        if p.exists():
            ratings.update(json.loads(p.read_text(encoding="utf-8")))
    missing = [qid for qid in key if qid not in ratings]
    blocks = {}
    for item_id, qid in key.items():
        row = ratings.get(item_id)
        if not row:
            continue
        label = answers.get(qid, {}).get("label", "?")
        b = blocks.setdefault(label, {"n": 0, "scores": [], "ge075": 0, "gap": 0, "fab": 0, "failed_low": []})
        s = float(row.get("score_1", 0.0))
        b["n"] += 1
        b["scores"].append(s)
        if s >= 0.75:
            b["ge075"] += 1
        b["gap"] += int(row.get("gap_honesty_1", 0))
        b["fab"] += int(row.get("fabrication_1", 0))
        if s < 0.5:
            b["failed_low"].append(qid)
    out = {"n_rated": len(ratings), "missing": missing, "blocks": {}}
    for label, b in blocks.items():
        n = b["n"]
        out["blocks"][label] = {
            "n": n,
            "mean": round(sum(b["scores"]) / n, 4) if n else None,
            "ge_0.75": f"{b['ge075']}/{n}",
            "honest": f"{b['gap']}/{n}",
            "fabrication": b["fab"],
            "low_lt_0.5": b["failed_low"],
        }
    print(json.dumps(out, ensure_ascii=False, indent=1))
    (PKG / "computed_full.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
