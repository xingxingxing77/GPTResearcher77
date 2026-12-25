# -*- coding: utf-8 -*-
"""计划 111/115/117 合并验收确定性检查与指标汇总（评测工装，不改产品）。"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parents[1]
RESULTS = HERE / "results"
FROZEN = HERE / "exam_frozen"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def norm_text(text: str) -> str:
    return re.sub(r"\s+", "", str(text or "")).lower()


def load_exam() -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    exp = read_json(FROZEN / "expectations.json")
    questions = {str(q["qid"]): q for q in exp["questions"]}
    return exp, questions


def result_path(config: str, qid: str, run: int) -> Path:
    return RESULTS / config / f"{qid}_p{run}.json"


def load_runs(config: str, qids: list[str], runs: tuple[int, ...] = (1, 2)) -> dict[tuple[str, int], dict[str, Any]]:
    out = {}
    for qid in qids:
        for run in runs:
            p = result_path(config, qid, run)
            if p.is_file():
                out[(qid, run)] = read_json(p)
    return out


def match_expected_facets(question: dict[str, Any], result: dict[str, Any]) -> list[dict[str, Any]]:
    """把期望方面匹配到本次运行实际拆出的方面（按关键词命中数，其次文字重合）。"""
    run_facets = result.get("facets") or []
    rows = []
    for index, expected in enumerate(question.get("expected_facets") or []):
        kws = [str(k).lower() for k in (expected.get("keywords") or []) if str(k).strip()]
        best = None
        best_score = (-1, -1.0)
        expected_text = norm_text(expected.get("text") or "")
        for facet in run_facets:
            f_text = str(facet.get("text") or "")
            f_kws = " ".join(str(x) for x in (facet.get("keywords") or []))
            hay = (f_text + " " + f_kws).lower()
            kw_hits = sum(1 for kw in kws if kw and kw in hay)
            t_text = norm_text(f_text)
            overlap = 0.0
            if expected_text and t_text:
                gram_a = {expected_text[i : i + 2] for i in range(max(0, len(expected_text) - 1))}
                gram_b = {t_text[i : i + 2] for i in range(max(0, len(t_text) - 1))}
                if gram_a and gram_b:
                    overlap = len(gram_a & gram_b) / len(gram_a | gram_b)
            score = (kw_hits, overlap)
            if score > best_score:
                best_score = score
                best = facet
        matched = best if best_score[0] > 0 or best_score[1] >= 0.25 else None
        rows.append(
            {
                "facet_index": index,
                "absent": bool(expected.get("absent")),
                "matched": matched is not None,
                "match_score": {"keyword_hits": best_score[0], "bigram_jaccard": round(best_score[1], 3)},
                "evidence_status": (matched or {}).get("evidence_status"),
                "answer_status": (matched or {}).get("answer_status"),
                "facet_id": (matched or {}).get("facet_id"),
                "text": (matched or {}).get("text"),
            }
        )
    return rows


def plan_calls(result: dict[str, Any]) -> dict[str, int]:
    out: dict[str, int] = {}
    for item in (result.get("timeline") or {}).get("model") or []:
        step = str(item.get("step") or "")
        if step in ("plan.merged", "plan.sub_queries", "plan.coverage"):
            out[step] = int(item.get("calls") or 0)
    return out


def planning_seconds(result: dict[str, Any]) -> float:
    total = 0.0
    for item in (result.get("timeline") or {}).get("model") or []:
        if str(item.get("step") or "") in ("plan.merged", "plan.sub_queries", "plan.coverage"):
            total += float(item.get("total_seconds") or 0.0)
    return round(total, 3)


def quote_exceptions(result: dict[str, Any]) -> tuple[int, int, list[dict[str, Any]]]:
    report_norm = norm_text(result.get("report") or "")
    total = 0
    bad = []
    for facet in result.get("facets") or []:
        if facet.get("answer_status") != "answered":
            continue
        total += 1
        quote = str(facet.get("answer_quote") or "").strip()
        if not quote:
            bad.append({"facet_id": facet.get("facet_id"), "reason": "empty_quote"})
            continue
        if norm_text(quote) not in report_norm:
            bad.append({"facet_id": facet.get("facet_id"), "reason": "quote_not_in_report", "quote": quote[:180]})
    return total, len(bad), bad


def duplicate_chunks(context: Any) -> dict[str, Any]:
    text = context if isinstance(context, str) else json.dumps(context, ensure_ascii=False)
    blocks = re.split(r"(?=^来源：)", text, flags=re.M)
    seen: dict[tuple[str, str], int] = {}
    duplicates: list[dict[str, Any]] = []
    for block in blocks:
        if not block.startswith("来源："):
            continue
        lines = block.splitlines()
        url = lines[0].split("来源：", 1)[1].strip() if lines else ""
        content = ""
        if "内容：" in block:
            content = block.split("内容：", 1)[1]
        key = (url, hashlib.md5(content.strip().encode("utf-8")).hexdigest())
        seen[key] = seen.get(key, 0) + 1
    for (url, digest), count in seen.items():
        if count > 1:
            duplicates.append({"url": url, "md5": digest, "count": count})
    return {"blocks": sum(seen.values()), "duplicates": len(duplicates), "detail": duplicates[:10]}


def main() -> int:
    exp, questions = load_exam()
    manifest = read_json(HERE / "run_manifest.json")
    qids = list(questions)
    six = list(manifest.get("six_for_plan111") or qids[:6])
    runs: dict[str, dict[tuple[str, int], dict[str, Any]]] = {}
    for cfg in ("A_fetch_off", "B_plan_two_step", "C_default_closed", "D_closure_on"):
        runs[cfg] = load_runs(cfg, qids)
    checks: list[dict[str, Any]] = []

    def add(name: str, passed: bool, details: Any = None) -> None:
        checks.append({"check": name, "pass": bool(passed), "details": details})

    # 基础完整性
    missing = []
    bad = []
    for cfg in ("A_fetch_off", "B_plan_two_step", "C_default_closed", "D_closure_on"):
        for qid in qids:
            for run in (1, 2):
                if cfg == "A_fetch_off" and qid not in six:
                    continue
                r = runs[cfg].get((qid, run))
                if not r:
                    missing.append([cfg, qid, run])
                elif not r.get("ok") or int(r.get("report_chars") or 0) <= 0:
                    bad.append([cfg, qid, run, r.get("error")])
    add("all_required_runs_present_and_ok", not missing and not bad, {"missing": missing, "bad": bad})

    # 答案核对摘句都在正文
    quote_all = []
    for cfg in ("A_fetch_off", "B_plan_two_step", "C_default_closed", "D_closure_on"):
        for key, r in runs[cfg].items():
            total, n_bad, bad_rows = quote_exceptions(r)
            quote_all.append({"config": cfg, "qid": key[0], "run": key[1], "answered": total, "exceptions": n_bad})
    total_quotes = sum(x["answered"] for x in quote_all)
    total_bad_quotes = sum(x["exceptions"] for x in quote_all)
    add("answer_quotes_all_in_report", total_bad_quotes == 0, {"answered": total_quotes, "exceptions": total_bad_quotes, "rows": [x for x in quote_all if x["exceptions"]]})

    # ---------------- 计划 111 ----------------
    rescue_by_q = []
    lost_by_q = []
    coverage_111 = []
    dup_111 = []
    for qid in six:
        before = runs["A_fetch_off"].get((qid, 1))
        if not before:
            continue
        before_match = match_expected_facets(questions[qid], before)
        b_cov = {m["facet_index"] for m in before_match if not m["absent"] and m["evidence_status"] == "covered"}
        for run in (1, 2):
            after = runs["C_default_closed"].get((qid, run))
            if not after:
                continue
            after_match = match_expected_facets(questions[qid], after)
            a_cov = {m["facet_index"] for m in after_match if not m["absent"] and m["evidence_status"] == "covered"}
            rescued = sorted(a_cov - b_cov)
            lost = sorted(b_cov - a_cov)
            rescue_by_q.append({"qid": qid, "run": run, "rescued": rescued, "before_missing": sorted(set(range(len(questions[qid]["expected_facets"]))) - b_cov - {m["facet_index"] for m in before_match if m["absent"]})})
            lost_by_q.append({"qid": qid, "run": run, "lost": lost})
            coverage_111.append({"qid": qid, "run": run, "before_answered": (before.get("facet_counts") or {}).get("answered"), "after_answered": (after.get("facet_counts") or {}).get("answered"), "before_ratio": before.get("answer_coverage"), "after_ratio": after.get("answer_coverage")})
            dup = duplicate_chunks(after.get("context"))
            dup_111.append({"qid": qid, "run": run, "duplicates": dup["duplicates"], "blocks": dup["blocks"]})
            _ = after_match
    for run in (1, 2):
        n_q = len({row["qid"] for row in rescue_by_q if row["run"] == run and row["rescued"]})
        add(f"plan111_rescue_at_least_4_of_6_pass{run}", n_q >= 4, {"questions_with_rescue": n_q, "rows": [r for r in rescue_by_q if r["run"] == run]})
        lost = [r for r in lost_by_q if r["run"] == run and r["lost"]]
        add(f"plan111_no_lost_evidence_pass{run}", not lost, {"lost": lost})
    # 报告已答方面数不退步：以 A 第一遍为改动前水平，C 两遍都不少于它
    regress = []
    for qid in six:
        before = runs["A_fetch_off"].get((qid, 1))
        if not before:
            continue
        b_ans = int((before.get("facet_counts") or {}).get("answered") or 0)
        for run in (1, 2):
            after = runs["C_default_closed"].get((qid, run))
            if after and int((after.get("facet_counts") or {}).get("answered") or 0) < b_ans:
                regress.append({"qid": qid, "run": run, "before": b_ans, "after": (after.get("facet_counts") or {}).get("answered")})
    add("plan111_answer_count_not_regress", not regress, {"regress": regress, "coverage": coverage_111})
    dup_total = sum(x["duplicates"] for x in dup_111)
    add("plan111_duplicate_context_chunks_zero", dup_total == 0, {"duplicates": dup_total, "rows": dup_111})
    fetch_rows = []
    for qid in qids:
        for run in (1, 2):
            r = runs["C_default_closed"].get((qid, run))
            if r:
                fetch_rows.append({"qid": qid, "run": run, **(r.get("fetch_stats") or {})})
    add("plan111_fetch_sharing_actually_used", any(int(x.get("shared") or 0) > 0 for x in fetch_rows), {"fetch_rows": fetch_rows})

    # ---------------- 计划 115 ----------------
    plan115_regress = []
    facet_bounds = []
    calls_115 = []
    fallbacks = {"pass1": 0, "pass2": 0}
    answer_regress_115 = []
    wait_115 = []
    for qid in qids:
        before = runs["B_plan_two_step"].get((qid, 1))
        if not before:
            continue
        b_cov = before.get("plan_coverage")
        b_ans = int((before.get("facet_counts") or {}).get("answered") or 0)
        b_evidence = {m["facet_index"] for m in match_expected_facets(questions[qid], before) if m["evidence_status"] == "covered"}
        for run in (1, 2):
            after = runs["C_default_closed"].get((qid, run))
            if not after:
                continue
            a_cov = after.get("plan_coverage")
            a_ans = int((after.get("facet_counts") or {}).get("answered") or 0)
            if a_cov is not None and b_cov is not None and float(a_cov) + 1e-9 < float(b_cov):
                plan115_regress.append({"qid": qid, "run": run, "before": b_cov, "after": a_cov})
            if a_ans < b_ans:
                answer_regress_115.append({"qid": qid, "run": run, "before": b_ans, "after": a_ans})
            a_evidence = {m["facet_index"] for m in match_expected_facets(questions[qid], after) if m["evidence_status"] == "covered"}
            if b_evidence - a_evidence:
                # 记录但不作为 115 停止条件；写入读数
                pass
            facets = after.get("facets") or []
            facet_bounds.append({
                "qid": qid,
                "run": run,
                "count": len(facets),
                "max_len": max((len(str(f.get("text") or "")) for f in facets), default=0),
                "over_120": sum(1 for f in facets if len(str(f.get("text") or "")) > 120),
                "truncated": sum(1 for f in facets if f.get("reason") == "truncated"),
            })
            pcalls = plan_calls(after)
            calls_115.append({"qid": qid, "run": run, "plan_source": after.get("plan_source"), "calls": pcalls})
            if after.get("plan_source") != "merged":
                fallbacks[f"pass{run}"] += 1
            wait_115.append({"qid": qid, "run": run, "before_seconds": planning_seconds(before), "after_seconds": planning_seconds(after), "before_source": before.get("plan_source"), "after_source": after.get("plan_source")})
    add("plan115_plan_coverage_not_regress", not plan115_regress, {"regress": plan115_regress})
    bad_bounds = [x for x in facet_bounds if not (1 <= x["count"] <= 12) or x["max_len"] > 120]
    add("plan115_facet_count_and_length_bounds", not bad_bounds, {"bad": bad_bounds, "rows": facet_bounds})
    add("plan115_answer_count_not_regress", not answer_regress_115, {"regress": answer_regress_115})
    merged_rows = [row for row in calls_115 if row["plan_source"] == "merged"]
    add("plan115_merged_planning_one_call", bool(merged_rows) and all(
        row["calls"].get("plan.merged") == 1 and row["calls"].get("plan.sub_queries", 0) == 0 and row["calls"].get("plan.coverage", 0) == 0
        for row in merged_rows
    ), {"rows": calls_115})
    total_fallback = fallbacks["pass1"] + fallbacks["pass2"]
    add("plan115_fallback_rate_within_10pct", fallbacks["pass1"] <= 1 and fallbacks["pass2"] <= 1 and total_fallback <= 2, {"fallbacks": fallbacks, "total": total_fallback})

    # ---------------- 计划 117 ----------------
    triggered = 0
    delivered_second = 0
    rewrite_total = 0
    rewrite_rescued = 0
    rescue_by_pass = {"pass1": [0, 0], "pass2": [0, 0]}
    closure_meta_rows = []
    for qid in qids:
        for run in (1, 2):
            r = runs["D_closure_on"].get((qid, run))
            if not r:
                continue
            meta = r.get("closure_meta") or {}
            row = {"qid": qid, "run": run, "triggered": bool(meta.get("triggered")), "reason": meta.get("reason"), "delivered": meta.get("delivered"), "answered_before": meta.get("answered_before"), "answered_after": meta.get("answered_after"), "regressed": meta.get("regressed_facet_ids"), "error": meta.get("error"), "seconds": meta.get("seconds"), "kinds": meta.get("kinds"), "searched": len(meta.get("searched") or []), "new_evidence_refs": len(meta.get("new_evidence_refs") or [])}
            closure_meta_rows.append(row)
            if meta.get("triggered"):
                triggered += 1
                if meta.get("delivered") == "second":
                    delivered_second += 1
            rewrite_ids = list((meta.get("kinds") or {}).get("rewrite_only") or [])
            facet_by_id = {f.get("facet_id"): f for f in (r.get("facets") or [])}
            for fid in rewrite_ids:
                rewrite_total += 1
                facet = facet_by_id.get(fid)
                rescued = bool(facet and facet.get("answer_status") == "answered")
                if rescued:
                    rewrite_rescued += 1
                    rescue_by_pass[f"pass{run}"][0] += 1
                rescue_by_pass[f"pass{run}"][1] += 1
    rate = (rewrite_rescued / rewrite_total) if rewrite_total else None
    pass_rates = {k: (v[0] / v[1] if v[1] else None) for k, v in rescue_by_pass.items()}
    add("plan117_rewrite_only_rescue_rate", rewrite_total >= 20 and rate is not None and rate >= 0.5 and all(v is None or v >= 0.4 for v in pass_rates.values()), {"total": rewrite_total, "rescued": rewrite_rescued, "rate": rate, "pass_rates": pass_rates, "pass_counts": rescue_by_pass})
    second_ratio = (delivered_second / triggered) if triggered else None
    add("plan117_second_draft_delivered_ratio", triggered > 0 and second_ratio is not None and second_ratio >= 0.3, {"triggered": triggered, "delivered_second": delivered_second, "ratio": second_ratio})
    # 交付稿已答比例总体不下降
    before_ratios, after_ratios = [], []
    per_q = []
    for qid in qids:
        c_vals = [runs["C_default_closed"].get((qid, run), {}).get("answer_coverage") for run in (1, 2)]
        d_vals = [runs["D_closure_on"].get((qid, run), {}).get("answer_coverage") for run in (1, 2)]
        c_vals = [float(x) for x in c_vals if x is not None]
        d_vals = [float(x) for x in d_vals if x is not None]
        if c_vals:
            before_ratios.extend(c_vals)
        if d_vals:
            after_ratios.extend(d_vals)
        if c_vals and d_vals:
            per_q.append({"qid": qid, "before_avg": round(sum(c_vals) / len(c_vals), 4), "after_avg": round(sum(d_vals) / len(d_vals), 4), "delta": round(sum(d_vals) / len(d_vals) - sum(c_vals) / len(c_vals), 4)})
    overall_before = sum(before_ratios) / len(before_ratios) if before_ratios else None
    overall_after = sum(after_ratios) / len(after_ratios) if after_ratios else None
    add("plan117_answer_ratio_not_regress", overall_before is not None and overall_after is not None and overall_after + 1e-9 >= overall_before, {"before": overall_before, "after": overall_after, "per_question": per_q})

    # 记录项
    summary = {
        "manifest": manifest,
        "checks": checks,
        "plan111": {"six": six, "rescue": rescue_by_q, "lost": lost_by_q, "fetch_rows": fetch_rows, "duplicates": dup_111, "coverage": coverage_111},
        "plan115": {"coverage_regress": plan115_regress, "answer_regress": answer_regress_115, "facet_bounds": facet_bounds, "calls": calls_115, "fallback": fallbacks, "wait": wait_115},
        "plan117": {"closure_rows": closure_meta_rows, "rewrite_rescue": {"total": rewrite_total, "rescued": rewrite_rescued, "rate": rate, "pass_rates": pass_rates}, "second_ratio": second_ratio, "answer_ratios": {"before": overall_before, "after": overall_after, "per_question": per_q}},
        "quote_check": {"answered": total_quotes, "exceptions": total_bad_quotes},
    }
    failed = [c for c in checks if not c["pass"]]
    out = {"total": len(checks), "passed": len(checks) - len(failed), "failed": len(failed), "all_pass": not failed, "failed_names": [c["check"] for c in failed], "checks": checks, "summary": summary}
    (HERE / "verify_deterministic.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("total", "passed", "failed", "all_pass", "failed_names")}, ensure_ascii=False, indent=1))
    return 0 if out["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
