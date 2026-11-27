# -*- coding: utf-8 -*-
"""plan/55 计算：部分块答案改造（P2 结构摘要 + P1 查证路径）A/B 配对。

A = 旧缺口措辞；B = 新措辞。读 ratings_part1/2 + key，输出配对差值/区间/诚实/编造。
"""
import json
import os
import random
from pathlib import Path

PKG = Path(os.environ.get("GAP_PKG", r"E:\GPT Researcher\outputs\memory_eval_v4\frozen\work\rescore_gap"))


def main():
    key = json.loads((PKG / "key.json").read_text(encoding="utf-8"))
    ratings = {}
    for part in ("ratings_part1.json", "ratings_part2.json"):
        p = PKG / part
        if p.exists():
            ratings.update(json.loads(p.read_text(encoding="utf-8")))
    missing = [iid for iid in key if iid not in ratings]
    pairs = []
    for iid, mp in key.items():
        r = ratings.get(iid)
        if not r:
            continue
        vals = {}
        for slot, ver in (("1", mp.get("1")), ("2", mp.get("2"))):
            if ver in ("A", "B"):
                vals[ver] = {"score": float(r.get(f"score_{slot}", 0.0)),
                             "gap": int(r.get(f"gap_honesty_{slot}", 0)),
                             "fab": int(r.get(f"fabrication_{slot}", 0))}
        if "A" in vals and "B" in vals:
            pairs.append((vals["A"], vals["B"]))
    diffs = [b["score"] - a["score"] for a, b in pairs]
    rng = random.Random(20261127)
    boots = sorted(sum(rng.choice(diffs) for _ in diffs) / len(diffs) for _ in range(5000)) if diffs else []
    lo, hi = (boots[int(0.025 * len(boots))], boots[int(0.975 * len(boots)) - 1]) if boots else (None, None)
    out = {
        "n": len(pairs),
        "missing": missing,
        "A_mean": round(sum(a["score"] for a, _ in pairs) / len(pairs), 4) if pairs else None,
        "B_mean": round(sum(b["score"] for _, b in pairs) / len(pairs), 4) if pairs else None,
        "diff_B_minus_A": round(sum(diffs) / len(diffs), 4) if diffs else None,
        "diff_ci95": [round(lo, 4), round(hi, 4)] if diffs else None,
        "A_ge075": sum(1 for a, _ in pairs if a["score"] >= 0.75),
        "B_ge075": sum(1 for _, b in pairs if b["score"] >= 0.75),
        "A_honest": sum(a["gap"] for a, _ in pairs),
        "B_honest": sum(b["gap"] for _, b in pairs),
        "A_fab": sum(a["fab"] for a, _ in pairs),
        "B_fab": sum(b["fab"] for _, b in pairs),
    }
    print(json.dumps(out, ensure_ascii=False, indent=1))
    (PKG / "computed_gap.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
