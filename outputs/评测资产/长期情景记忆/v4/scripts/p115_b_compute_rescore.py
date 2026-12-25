# -*- coding: utf-8 -*-
"""plan/49 重评计算：读独立评估员的 ratings.json + key.json，出配对与基线数字。

用法：python p115_b_compute_rescore.py <path_to_ratings.json>
- 部分可答：B（缺口注入）- A（仅记忆）的配对差值（score）、gap_honesty 与 fabrication 计数。
- 单/双：B 版均值（新基线）。
- 区间：配对差值的 bootstrap 95% 区间（种子固定）。
"""
import json
import random
import sys
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
PKG = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work/rescore_package"


def main():
    ratings_path = Path(sys.argv[1]) if len(sys.argv) > 1 else PKG / "ratings.json"
    ratings = json.loads(ratings_path.read_text(encoding="utf-8"))
    key = json.loads((PKG / "key.json").read_text(encoding="utf-8"))
    blind = json.loads((PKG / "blind.json").read_text(encoding="utf-8"))
    by_section = {item["item_id"]: item["section"] for item in blind}

    pairs = []  # (A_score, B_score, A_gap, B_gap, A_fab, B_fab)
    baseline = {"single": [], "double": []}
    missing = []
    for item_id, mapping in key.items():
        row = ratings.get(item_id)
        if row is None:
            missing.append(item_id)
            continue
        vals = {}
        for slot, version in mapping.items():
            vals[version] = {
                "score": float(row.get(f"score_{slot}", 0.0)),
                "gap": int(row.get(f"gap_honesty_{slot}", 0)),
                "fab": int(row.get(f"fabrication_{slot}", 0)),
            }
        section = by_section.get(item_id)
        if section == "partial" and "A" in vals and "B" in vals:
            pairs.append((vals["A"], vals["B"]))
        elif section in baseline and "B" in vals:
            baseline[section].append(vals["B"])

    def mean(xs):
        return round(sum(xs) / len(xs), 4) if xs else None

    out = {"n_partial": len(pairs), "missing": missing}
    if pairs:
        diffs = [b["score"] - a["score"] for a, b in pairs]
        rng = random.Random(20261125)
        boots = sorted(
            sum(rng.choice(diffs) for _ in diffs) / len(diffs) for _ in range(5000)
        )
        lo, hi = boots[int(0.025 * len(boots))], boots[int(0.975 * len(boots)) - 1]
        out["partial"] = {
            "A_mean": mean([a["score"] for a, _b in pairs]),
            "B_mean": mean([b["score"] for _a, b in pairs]),
            "diff_mean_B_minus_A": round(sum(diffs) / len(diffs), 4),
            "diff_ci95": [round(lo, 4), round(hi, 4)],
            "gap_honesty_A": sum(a["gap"] for a, _b in pairs),
            "gap_honesty_B": sum(b["gap"] for _a, b in pairs),
            "fabrication_A": sum(a["fab"] for a, _b in pairs),
            "fabrication_B": sum(b["fab"] for _a, b in pairs),
        }
    for section in ("single", "double"):
        vals = baseline[section]
        if vals:
            out[section] = {
                "n": len(vals),
                "score_mean": mean([v["score"] for v in vals]),
                "gap_honesty": sum(v["gap"] for v in vals),
                "fabrication": sum(v["fab"] for v in vals),
            }
    print(json.dumps(out, ensure_ascii=False, indent=1))
    (PKG / "computed.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
