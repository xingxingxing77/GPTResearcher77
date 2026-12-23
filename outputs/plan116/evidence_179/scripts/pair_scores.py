# -*- coding: utf-8 -*-
"""计划 116 阶段一：配对分差、区间、专业贴合度与客观读数汇总（评测工装）。"""
from __future__ import annotations

import json
import math
import random
import re
import statistics
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parents[1]
RESULTS = HERE / "results"
BLIND = HERE / "blind"
FROZEN = HERE / "exam_frozen"


def read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def norm(text: str) -> str:
    return re.sub(r"\s+", "", str(text or "")).lower()


def bootstrap_ci(values: list[float], n: int = 2000, seed: int = 20261222) -> dict[str, Any]:
    if not values:
        return {"mean": None, "lo": None, "hi": None, "n_pairs": 0}
    rng = random.Random(seed)
    means = []
    for _ in range(n):
        sample = [values[rng.randrange(len(values))] for _ in range(len(values))]
        means.append(sum(sample) / len(sample))
    means.sort()
    lo = means[int(0.025 * (len(means) - 1))]
    hi = means[int(0.975 * (len(means) - 1))]
    return {"mean": round(sum(values) / len(values), 4), "lo": round(lo, 4), "hi": round(hi, 4), "n_pairs": len(values)}


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    vals = sorted(values)
    idx = min(len(vals) - 1, max(0, math.ceil(q * len(vals)) - 1))
    return round(vals[idx], 3)


def main() -> int:
    exp = read_json(FROZEN / "expectations.json")
    questions = {str(q["qid"]): q for q in exp["questions"]}
    rows = {}
    for qid in questions:
        for run in (1, 2):
            for group in ("current", "fixed"):
                p = RESULTS / f"{qid}_p{run}_{group}.json"
                if p.is_file():
                    rows[(qid, run, group)] = read_json(p)

    # 客观读数
    current_runs = [r for (q, run, g), r in rows.items() if g == "current"]
    fixed_runs = [r for (q, run, g), r in rows.items() if g == "fixed"]
    fallback = [f"{q}-p{run}" for (q, run, g), r in rows.items() if g == "current" and r.get("is_default_role")]
    role_times = []
    for r in current_runs:
        for item in (r.get("timeline") or {}).get("model") or []:
            if item.get("step") == "agent.select_role":
                role_times.append(float(item.get("total_seconds") or 0.0))
    roles = []
    for r in current_runs:
        roles.append((r.get("case_id"), r.get("agent"), r.get("role")))
    unique_roles = {}
    for _, agent, role in roles:
        key = str(role or "")
        unique_roles[key] = unique_roles.get(key, 0) + 1
    def _bigrams(text: str) -> set[str]:
        s = re.sub(r"\s+", "", str(text or ""))
        return {s[i:i+2] for i in range(max(0, len(s)-1))}
    first_roles = [r for (q, run, g), r in rows.items() if g == "current" and run == 1]
    pair_sims = []
    for i in range(len(first_roles)):
        for j in range(i+1, len(first_roles)):
            a = _bigrams(first_roles[i].get("role"))
            b = _bigrams(first_roles[j].get("role"))
            sim = round(len(a & b) / len(a | b), 4) if (a or b) else 0.0
            pair_sims.append(sim)
    pairwise_role_similarity = {
        "pairs": len(pair_sims),
        "mean_bigram_jaccard": round(sum(pair_sims)/len(pair_sims), 4) if pair_sims else None,
        "min": min(pair_sims) if pair_sims else None,
        "max": max(pair_sims) if pair_sims else None,
        "distinct_agents": sorted({str(r.get("agent") or "") for r in first_roles}),
        "distinct_role_texts": len({str(r.get("role") or "") for r in first_roles}),
    }

    # 编造与引用链接
    url_re = re.compile(r"https?://[^\s)\]>\"']+")
    citation_bad = []
    for (qid, run, group), r in rows.items():
        allowed_prefix = f"http://127.0.0.1:8790/doc/{qid}/"
        urls = set(url_re.findall(r.get("report") or ""))
        bad_urls = sorted(u for u in urls if not u.startswith(allowed_prefix))
        if bad_urls:
            citation_bad.append({"qid": qid, "run": run, "group": group, "bad_urls": bad_urls[:5]})

    # 回答完整不退步
    complete_regress = []
    for qid in questions:
        for run in (1, 2):
            c = rows.get((qid, run, "current"))
            f = rows.get((qid, run, "fixed"))
            if not c or not f:
                continue
            ca = int((c.get("facet_counts") or {}).get("answered") or 0)
            fa = int((f.get("facet_counts") or {}).get("answered") or 0)
            if fa < ca:
                complete_regress.append({"qid": qid, "run": run, "current": ca, "fixed": fa})

    # 盲评分数
    ev1 = read_json(BLIND / "evaluator_1.json", {})
    ev2 = read_json(BLIND / "evaluator_2.json", {})
    adj = read_json(BLIND / "adjudication.json", {})
    mapping = read_json(BLIND / "mapping.json", {})
    scores = {}
    disagreements = []
    adjudicated = {}

    def collect_scores(doc: dict[str, Any], key: str) -> dict[str, dict[str, Any]]:
        out = {}
        for item in doc.get("scores") or []:
            if isinstance(item, dict) and item.get("anonymous_id"):
                out[str(item["anonymous_id"])] = item
        return out

    s1 = collect_scores(ev1, "evaluator_1")
    s2 = collect_scores(ev2, "evaluator_2")
    for item in adj.get("scores") or []:
        if isinstance(item, dict) and item.get("anonymous_id"):
            adjudicated[str(item["anonymous_id"])] = item
    for row in mapping.get("items") or []:
        aid = str(row.get("anonymous_id"))
        r1 = s1.get(aid)
        r2 = s2.get(aid)
        if not r1 or not r2:
            continue
        t1 = float(r1.get("total") or r1.get("total_score") or 0.0)
        t2 = float(r2.get("total") or r2.get("total_score") or 0.0)
        p1 = float(r1.get("professional_fit") or (r1.get("dimensions") or {}).get("professional_fit") or 0.0)
        p2 = float(r2.get("professional_fit") or (r2.get("dimensions") or {}).get("professional_fit") or 0.0)
        final_total = (t1 + t2) / 2
        final_pro = (p1 + p2) / 2
        if abs(t1 - t2) > 1.0:
            disagreements.append({"anonymous_id": aid, "e1": t1, "e2": t2})
            a = adjudicated.get(aid)
            if a:
                final_total = float(a.get("total") or a.get("total_score") or final_total)
                final_pro = float(a.get("professional_fit") or final_total)
        scores[aid] = {
            **row,
            "evaluator_1_total": t1,
            "evaluator_2_total": t2,
            "evaluator_1_professional": p1,
            "evaluator_2_professional": p2,
            "final_total": round(final_total, 4),
            "final_professional": round(final_pro, 4),
            "fabricated": bool(r1.get("fabricated") or r2.get("fabricated")),
        }

    pairs = []
    for aid, rec in scores.items():
        if rec.get("group") not in ("current", "fixed"):
            continue
        qid = rec.get("qid")
        run = rec.get("run")
        other_group = "current" if rec["group"] == "fixed" else "fixed"
        pairs.append((qid, run, rec["group"], rec))
    by_pair: dict[tuple[str, int], dict[str, dict[str, Any]]] = {}
    for qid, run, group, rec in pairs:
        by_pair.setdefault((str(qid), int(run)), {})[group] = rec
    diffs_total = []
    diffs_pro = []
    pair_rows = []
    for (qid, run), groups in sorted(by_pair.items()):
        if "current" not in groups or "fixed" not in groups:
            continue
        c = groups["current"]
        f = groups["fixed"]
        dt = round(f["final_total"] - c["final_total"], 4)
        dp = round(f["final_professional"] - c["final_professional"], 4)
        diffs_total.append(dt)
        diffs_pro.append(dp)
        pair_rows.append({"qid": qid, "run": run, "fixed_minus_current_total": dt, "fixed_minus_current_professional": dp, "wiki": None})

    ci_total = bootstrap_ci(diffs_total)
    ci_pro = bootstrap_ci(diffs_pro)

    def verdict(ci: dict[str, Any]) -> str:
        if ci["n_pairs"] == 0:
            return "pending"
        if ci["mean"] >= -0.1 and ci["lo"] >= -0.25:
            return "remove"
        if ci["mean"] < -0.25 and ci["hi"] < 0:
            return "keep"
        return "no_difference"

    v_total = verdict(ci_total)
    v_pro = verdict(ci_pro)
    if v_total == "remove" and v_pro == "remove":
        decision = "可以去掉"
    elif v_total == "keep" or v_pro == "keep":
        decision = "保留"
    elif v_total == "pending" or v_pro == "pending":
        decision = "待盲评"
    else:
        decision = "分不出差别"

    fab_count = sum(1 for rec in scores.values() if rec.get("fabricated"))
    result = {
        "plan": "116",
        "date": "2026-12-22",
        "model": read_json(HERE / "run_manifest.json", {}).get("model"),
        "runs": {
            "expected": 40,
            "present": len(rows),
            "current": len(current_runs),
            "fixed": len(fixed_runs),
            "errors": [k for k, r in rows.items() if not r.get("ok")],
        },
        "current_group_role_selection": {
            "fallback_default_count": len(fallback),
            "fallback_default_runs": fallback,
            "passed_at_most_4": len(fallback) <= 4,
            "role_select_seconds_median": round(statistics.median(role_times), 3) if role_times else None,
            "role_select_seconds_p90": percentile(role_times, 0.9),
            "role_calls": len(role_times),
        },
        "role_texts": {
            "unique_count": len(unique_roles),
            "first_run_pairwise": pairwise_role_similarity,
            "distinct": [{"agent": a, "chars": len(str(r or "")), "head": str(r or "")[:60]} for _, a, r in roles[:20]],
        },
        "costs": {
            "current_total_usd": round(sum(float(r.get("research_costs") or 0.0) for r in current_runs), 4),
            "fixed_total_usd": round(sum(float(r.get("research_costs") or 0.0) for r in fixed_runs), 4),
            "current_wall_median": round(statistics.median([float(r.get("wall_seconds") or 0.0) for r in current_runs]), 1) if current_runs else None,
            "fixed_wall_median": round(statistics.median([float(r.get("wall_seconds") or 0.0) for r in fixed_runs]), 1) if fixed_runs else None,
        },
        "citation_links_outside_dossier": citation_bad,
        "answer_completeness_regressions": complete_regress,
        "blind": {
            "evaluated_reports": len(scores),
            "fabricated_count": fab_count,
            "disagreement_count": len(disagreements),
            "disagreement_rate": round(len(disagreements) / len(scores), 3) if scores else None,
            "disagreement_valid": (len(disagreements) / len(scores) <= 0.3) if scores else None,
            "total_score_paired_diff": ci_total,
            "professional_fit_paired_diff": ci_pro,
            "pairs": pair_rows,
        },
        "decision": decision,
        "decision_detail": {
            "total": v_total,
            "professional_fit": v_pro,
            "rule": "固定角色减现状；总分与专业贴合度均值都不低于 -0.1 且区间下端不低于 -0.25 才可去掉；均值低于 -0.25 且区间上端低于 0 为现状更好；其余分不出差别",
        },
    }
    (HERE / "pair_scores_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({
        "runs": result["runs"],
        "fallback": result["current_group_role_selection"],
        "blind": {k: result["blind"][k] for k in ("evaluated_reports", "fabricated_count", "disagreement_count", "disagreement_rate", "total_score_paired_diff", "professional_fit_paired_diff")},
        "decision": decision,
        "decision_detail": result["decision_detail"],
        "citation_bad": len(citation_bad),
        "complete_regress": len(complete_regress),
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
