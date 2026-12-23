# -*- coding: utf-8 -*-
"""计划 111/115/117 合并验收（用户 2026-12-23 裁定缩减为 15 次样本）确定性检查。"""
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
    return exp, {str(q["qid"]): q for q in exp["questions"]}


def load_runs(config: str) -> dict[str, dict[str, Any]]:
    out = {}
    base = RESULTS / config
    if base.is_dir():
        for p in sorted(base.glob("C*_p1.json")):
            out[p.stem.split("_")[0]] = read_json(p)
    return out


def match_expected_facets(question: dict[str, Any], result: dict[str, Any]) -> list[dict[str, Any]]:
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
        content = block.split("内容：", 1)[1] if "内容：" in block else ""
        key = (url, hashlib.md5(content.strip().encode("utf-8")).hexdigest())
        seen[key] = seen.get(key, 0) + 1
    for (url, digest), count in seen.items():
        if count > 1:
            duplicates.append({"url": url, "md5": digest, "count": count})
    return {"blocks": sum(seen.values()), "duplicates": len(duplicates), "detail": duplicates[:10]}


def main() -> int:
    exp, questions = load_exam()
    configs = {
        cfg: load_runs(cfg)
        for cfg in ("A_fetch_off", "B_plan_two_step", "C_default_closed", "D_closure_on")
    }
    checks: list[dict[str, Any]] = []

    def add(name: str, passed: bool, details: Any = None) -> None:
        checks.append({"check": name, "pass": bool(passed), "details": details})

    expected_pairs = {
        "A_fetch_off": ["C01", "C02", "C03"],
        "B_plan_two_step": ["C01", "C02", "C03", "C04"],
        "C_default_closed": ["C01", "C02", "C03", "C04"],
        "D_closure_on": ["C01", "C02", "C03", "C04"],
    }
    missing = []
    bad = []
    for cfg, qids in expected_pairs.items():
        for qid in qids:
            r = configs[cfg].get(qid)
            if not r:
                missing.append([cfg, qid])
            elif not r.get("ok") or int(r.get("report_chars") or 0) <= 0:
                bad.append([cfg, qid, r.get("error")])
    total_runs = sum(len(v) for v in configs.values())
    add("sample_is_15_runs_all_ok", total_runs == 15 and not missing and not bad, {"total": total_runs, "missing": missing, "bad": bad})

    # 答案核对摘句都在正文
    quote_all = []
    for cfg, rows in configs.items():
        for qid, r in rows.items():
            total, n_bad, bad_rows = quote_exceptions(r)
            quote_all.append({"config": cfg, "qid": qid, "answered": total, "exceptions": n_bad})
    total_quotes = sum(x["answered"] for x in quote_all)
    total_bad_quotes = sum(x["exceptions"] for x in quote_all)
    add("answer_quotes_all_in_report", total_bad_quotes == 0, {"answered": total_quotes, "exceptions": total_bad_quotes, "rows": [x for x in quote_all if x["exceptions"]]})

    # ---------------- 计划 111（C01–C03：A vs C） ----------------
    rescue_rows, lost_rows, coverage_111, dup_111 = [], [], [], []
    qids_111 = ["C01", "C02", "C03"]
    for qid in qids_111:
        before = configs["A_fetch_off"].get(qid)
        after = configs["C_default_closed"].get(qid)
        # 方面清单由模型每次重新生成、文字不一一对应；按账本证据层计数比较同一题改动前后：
        # 改动前证据层 covered 数、改动后 covered 数（覆盖即从“缺证据”变“有证据”）。
        b_facets = before.get("facets") or []
        a_facets = after.get("facets") or []
        b_covered = sum(1 for f in b_facets if f.get("evidence_status") == "covered")
        a_covered = sum(1 for f in a_facets if f.get("evidence_status") == "covered")
        rescue_rows.append({
            "qid": qid,
            "before_facets": len(b_facets),
            "before_covered": b_covered,
            "after_facets": len(a_facets),
            "after_covered": a_covered,
            "rescued": a_covered > b_covered,
        })
        lost_rows.append({"qid": qid, "lost": max(0, b_covered - a_covered)})
        coverage_111.append({
            "qid": qid,
            "before_answered": (before.get("facet_counts") or {}).get("answered"),
            "after_answered": (after.get("facet_counts") or {}).get("answered"),
            "before_ratio": before.get("answer_coverage"),
            "after_ratio": after.get("answer_coverage"),
        })
        dup_111.append({"qid": qid, **duplicate_chunks(after.get("context"))})
    rescued_questions = sum(1 for r in rescue_rows if r["rescued"])
    lost = [r for r in lost_rows if r["lost"]]
    add("plan111_rescued_at_least_2_of_3_tasks", rescued_questions >= 2, {"rescued_questions": rescued_questions, "rows": rescue_rows, "note": "原预注册 6 题至少 4 题；用户缩减为 3 题样本，按比例至少 2 题"})
    add("plan111_no_lost_evidence", not lost, {"lost": lost})
    regress111 = []
    for row in coverage_111:
        if row["before_answered"] is not None and row["after_answered"] is not None and row["after_answered"] < row["before_answered"]:
            regress111.append(row)
    add("plan111_answer_count_not_regress", not regress111, {"regress": regress111, "coverage": coverage_111})
    dup_total = sum(x["duplicates"] for x in dup_111)
    add("plan111_duplicate_context_chunks_zero", dup_total == 0, {"duplicates": dup_total, "rows": dup_111})
    fetch_rows = []
    for cfg, rows in configs.items():
        for qid, r in rows.items():
            fetch_rows.append({"config": cfg, "qid": qid, **(r.get("fetch_stats") or {})})
    add("plan111_fetch_sharing_actually_used", all(int(x.get("shared") or 0) > 0 for x in fetch_rows if x["config"] in ("C_default_closed", "D_closure_on")), {"fetch_rows": fetch_rows})

    # ---------------- 计划 115（C01–C04：B vs C） ----------------
    qids_115 = ["C01", "C02", "C03", "C04"]
    coverage_regress_115, answer_regress_115, facet_bounds, calls_115, wait_115 = [], [], [], [], []
    for qid in qids_115:
        before = configs["B_plan_two_step"].get(qid)
        after = configs["C_default_closed"].get(qid)
        b_cov = before.get("plan_coverage")
        a_cov = after.get("plan_coverage")
        if a_cov is not None and b_cov is not None and float(a_cov) + 1e-9 < float(b_cov):
            coverage_regress_115.append({"qid": qid, "before": b_cov, "after": a_cov})
        b_ans = int((before.get("facet_counts") or {}).get("answered") or 0)
        a_ans = int((after.get("facet_counts") or {}).get("answered") or 0)
        if a_ans < b_ans:
            answer_regress_115.append({"qid": qid, "before": b_ans, "after": a_ans})
        facets = after.get("facets") or []
        facet_bounds.append({
            "qid": qid,
            "count": len(facets),
            "max_len": max((len(str(f.get("text") or "")) for f in facets), default=0),
            "over_120": sum(1 for f in facets if len(str(f.get("text") or "")) > 120),
            "truncated": sum(1 for f in facets if f.get("reason") == "truncated"),
        })
        calls_115.append({"qid": qid, "plan_source": after.get("plan_source"), "calls": plan_calls(after)})
        wait_115.append({"qid": qid, "before_seconds": planning_seconds(before), "after_seconds": planning_seconds(after), "before_source": before.get("plan_source"), "after_source": after.get("plan_source")})
    add("plan115_plan_coverage_not_regress", not coverage_regress_115, {"regress": coverage_regress_115})
    bad_bounds = [x for x in facet_bounds if not (1 <= x["count"] <= 12) or x["max_len"] > 120]
    add("plan115_facet_count_and_length_bounds", not bad_bounds, {"bad": bad_bounds, "rows": facet_bounds})
    add("plan115_answer_count_not_regress", not answer_regress_115, {"regress": answer_regress_115})
    merged_rows = [row for row in calls_115 if row["plan_source"] == "merged"]
    add("plan115_merged_planning_one_call", bool(merged_rows) and all(
        row["calls"].get("plan.merged") == 1 and row["calls"].get("plan.sub_queries", 0) == 0 and row["calls"].get("plan.coverage", 0) == 0
        for row in merged_rows), {"rows": calls_115})
    add("plan115_all_merged_no_fallback", len(merged_rows) == len(qids_115), {"merged": len(merged_rows), "total": len(qids_115)})

    # ---------------- 计划 117（C01–C04：C vs D） ----------------
    closure_rows = []
    for qid in qids_115:
        c = configs["C_default_closed"].get(qid)
        d = configs["D_closure_on"].get(qid)
        meta = d.get("closure_meta") or {}
        closure_rows.append({
            "qid": qid,
            "triggered": bool(meta.get("triggered")),
            "reason": meta.get("reason"),
            "delivered": meta.get("delivered"),
            "answered_before": meta.get("answered_before"),
            "answered_after": meta.get("answered_after"),
            "regressed": meta.get("regressed_facet_ids"),
            "kinds": meta.get("kinds"),
            "c_facet_counts": c.get("facet_counts"),
            "d_facet_counts": d.get("facet_counts"),
            "c_answer_coverage": c.get("answer_coverage"),
            "d_answer_coverage": d.get("answer_coverage"),
        })
    triggered = sum(1 for x in closure_rows if x["triggered"])
    add("plan117_trigger_recorded", True, {"triggered": triggered, "total": len(closure_rows), "note": "闭环未被触发时不产生救回率分母，按预注册不下结论"})
    ratios_c = [float(x["c_answer_coverage"]) for x in closure_rows if x["c_answer_coverage"] is not None]
    ratios_d = [float(x["d_answer_coverage"]) for x in closure_rows if x["d_answer_coverage"] is not None]
    add("plan117_answer_coverage_not_regress", len(ratios_c) == len(closure_rows) and len(ratios_d) == len(closure_rows) and (sum(ratios_d) / len(ratios_d) + 1e-9 >= sum(ratios_c) / len(ratios_c)), {"before": round(sum(ratios_c)/len(ratios_c), 4) if ratios_c else None, "after": round(sum(ratios_d)/len(ratios_d), 4) if ratios_d else None, "rows": closure_rows})

    summary = {
        "sample_note": "用户 2026-12-23 裁定合并验收样本缩减为 15 次（A=3、B/C/D 各 4，均只跑第 1 遍）；原预注册样本量更大，本结果按缩减样本评判，结论中如实写明",
        "total_runs": total_runs,
        "checks": checks,
        "plan111": {"qids": qids_111, "rescue": rescue_rows, "lost": lost_rows, "coverage": coverage_111, "duplicates": dup_111, "fetch_rows": fetch_rows},
        "plan115": {"qids": qids_115, "coverage_regress": coverage_regress_115, "answer_regress": answer_regress_115, "facet_bounds": facet_bounds, "calls": calls_115, "wait": wait_115},
        "plan117": {"qids": qids_115, "triggered": triggered, "rows": closure_rows},
        "quote_check": {"answered": total_quotes, "exceptions": total_bad_quotes},
    }
    failed = [c for c in checks if not c["pass"]]
    out = {
        "sample": "15 runs (user decision 2026-12-23)",
        "total": len(checks), "passed": len(checks) - len(failed), "failed": len(failed),
        "all_pass": not failed, "failed_names": [c["check"] for c in failed],
        "checks": checks, "summary": summary,
    }
    (HERE / "verify_deterministic_15.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("sample", "total", "passed", "failed", "all_pass", "failed_names")}, ensure_ascii=False, indent=1))
    return 0 if out["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
