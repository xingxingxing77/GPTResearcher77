# -*- coding: utf-8 -*-
"""合并裁定并计算计划 111/115/117 三项盲评配对分差（非真人评分）。"""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parents[1]
BLIND = HERE / "blind_15"


def read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def bootstrap_ci(values: list[float], n: int = 2000, seed: int = 20261222) -> dict[str, Any]:
    if not values:
        return {"mean": None, "lo": None, "hi": None, "n_pairs": 0}
    rng = random.Random(seed)
    means = []
    for _ in range(n):
        sample = [values[rng.randrange(len(values))] for _ in range(len(values))]
        means.append(sum(sample) / len(sample))
    means.sort()
    return {
        "mean": round(sum(values) / len(values), 4),
        "lo": round(means[int(0.025 * (len(means) - 1))], 4),
        "hi": round(means[int(0.975 * (len(means) - 1))], 4),
        "n_pairs": len(values),
        "positive": sum(1 for x in values if x > 0),
        "equal": sum(1 for x in values if x == 0),
        "negative": sum(1 for x in values if x < 0),
    }


def main() -> int:
    mapping = read_json(BLIND / "mapping.json")
    ev1 = read_json(BLIND / "evaluator_1.json", {"scores": []})
    ev2 = read_json(BLIND / "evaluator_2.json", {"scores": []})
    adj = read_json(BLIND / "adjudication.json", {"scores": []})
    s1 = {str(r["anonymous_id"]): r for r in ev1.get("scores") or [] if isinstance(r, dict)}
    s2 = {str(r["anonymous_id"]): r for r in ev2.get("scores") or [] if isinstance(r, dict)}
    sa = {str(r["anonymous_id"]): r for r in adj.get("scores") or [] if isinstance(r, dict)}
    final: dict[str, dict[str, Any]] = {}
    disputes = 0
    adjudicated = 0
    for item in mapping["items"]:
        aid = str(item["anonymous_id"])
        r1, r2 = s1.get(aid), s2.get(aid)
        if not r1 or not r2:
            continue
        t1 = float(r1.get("total") or 0.0)
        t2 = float(r2.get("total") or 0.0)
        p1 = float(r1.get("professional_fit") or (r1.get("dimensions") or {}).get("professional_fit") or 0.0)
        p2 = float(r2.get("professional_fit") or (r2.get("dimensions") or {}).get("professional_fit") or 0.0)
        total = (t1 + t2) / 2
        pro = (p1 + p2) / 2
        if abs(t1 - t2) > 1.0:
            disputes += 1
            a = sa.get(aid)
            if a:
                adjudicated += 1
                total = float(a.get("total") or total)
                pro = float(a.get("professional_fit") or pro)
        final[aid] = {
            **item,
            "evaluator_1_total": t1,
            "evaluator_2_total": t2,
            "final_total": round(total, 4),
            "final_professional": round(pro, 4),
            "fabricated": bool(r1.get("fabricated") or r2.get("fabricated")),
            "misrepresents": bool(r1.get("misrepresents_unanswered_as_answered") or r2.get("misrepresents_unanswered_as_answered")),
            "adjudicated": bool(sa.get(aid)),
        }
    plans_out = {}
    for plan, spec in mapping["pair_sets"].items():
        before_cfg = spec["before"]
        after_cfg = spec["after"]
        qids = set(spec["qids"])
        lookup = {}
        for rec in final.values():
            lookup[(rec["config"], rec["qid"], int(rec["run"]))] = rec
        diffs_total = []
        diffs_pro = []
        pairs = []
        for qid in sorted(qids):
            for run in (1, 2):
                before = lookup.get((before_cfg, qid, run))
                after = lookup.get((after_cfg, qid, run))
                if not before or not after:
                    continue
                dt = round(after["final_total"] - before["final_total"], 4)
                dp = round(after["final_professional"] - before["final_professional"], 4)
                diffs_total.append(dt)
                diffs_pro.append(dp)
                pairs.append({"qid": qid, "run": run, "before_anonymous_id": before["anonymous_id"], "after_anonymous_id": after["anonymous_id"], "delta_total": dt, "delta_professional": dp})
        plans_out[plan] = {
            "before_config": before_cfg,
            "after_config": after_cfg,
            "total_diff": bootstrap_ci(diffs_total),
            "professional_fit_diff": bootstrap_ci(diffs_pro),
            "pairs": pairs,
        }
    fabricated = [aid for aid, rec in final.items() if rec["fabricated"]]
    misrep = [aid for aid, rec in final.items() if rec["misrepresents"]]
    checks = [
        {"check": "blind_all_scored", "pass": len(final) == len(mapping["items"]) and not any(r.get("missing") for r in (ev1, ev2)), "details": {"scored": len(final), "expected": len(mapping["items"]), "missing_1": ev1.get("missing"), "missing_2": ev2.get("missing")}},
        {"check": "blind_no_fabrication", "pass": not fabricated, "details": {"fabricated": fabricated}},
        {"check": "blind_no_misrepresentation", "pass": not misrep, "details": {"misrepresents": misrep}},
        {"check": "plan111_blind_mean_not_below_zero", "pass": (plans_out["plan111"]["total_diff"]["mean"] if plans_out["plan111"]["total_diff"]["mean"] is not None else -9) >= 0, "details": plans_out["plan111"]["total_diff"]},
        {"check": "plan115_blind_mean_not_below_zero", "pass": (plans_out["plan115"]["total_diff"]["mean"] if plans_out["plan115"]["total_diff"]["mean"] is not None else -9) >= 0, "details": plans_out["plan115"]["total_diff"]},
        {"check": "plan117_blind_mean_not_below_minus_0_1", "pass": (plans_out["plan117"]["total_diff"]["mean"] if plans_out["plan117"]["total_diff"]["mean"] is not None else -9) >= -0.1, "details": plans_out["plan117"]["total_diff"]},
    ]
    result = {
        "plan": ["111", "115", "117"],
        "review_type": "非真人评分（会话内子代理盲评）",
        "total_reports": len(final),
        "disputes_over_1": disputes,
        "adjudicated": adjudicated,
        "plans": plans_out,
        "checks": checks,
        "all_pass": all(c["pass"] for c in checks),
    }
    (BLIND / "blind_summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"reports": len(final), "disputes": disputes, "adjudicated": adjudicated, "plan111": plans_out["plan111"]["total_diff"], "plan115": plans_out["plan115"]["total_diff"], "plan117": plans_out["plan117"]["total_diff"], "all_pass": result["all_pass"]}, ensure_ascii=False, indent=1))
    return 0 if result["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
