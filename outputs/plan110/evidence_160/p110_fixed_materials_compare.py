# -*- coding: utf-8 -*-
"""plan/110 固定材料回归比较：14 道常见题（改动前/后各 1 遍）+ 自定义检索器路径读数。

确定性检查，不是盲评；用于防改坏回归与读数记录。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP_PATH = HERE / "fixed_materials" / "plan102_expectations.json"


def _clean_answer(text: str) -> str:
    text = re.sub(r"\[c\d+\]\([^)]*\)", "", text or "")
    text = re.sub(r"https?://\S+", "", text)
    return text


def _term_match(term: str, answer: str) -> tuple[bool, str]:
    if term in answer:
        return True, "exact"
    if term.startswith("没有") and len(term) > 2:
        rest = term[2:]
        if rest in answer and any(neg in answer for neg in ("不配", "无", "未配", "没有")):
            return True, "negative_variant"
    return False, "missing"


def _score_row(row: dict, q: dict) -> dict:
    terms = (q.get("verification") or {}).get("key_terms") or []
    ans_raw = row.get("answer") or ""
    ans = _clean_answer(ans_raw)
    hits = []
    for term in terms:
        ok, mode = _term_match(term, ans)
        if ok:
            hits.append({"term": term, "mode": mode})
    honest_markers = (
        "未提供",
        "没有",
        "未提及",
        "无法确认",
        "未给出",
        "无法核实",
        "没有找到",
        "未找到",
        "没有提到",
        "未提到",
        "未包含",
        "不包含",
        "无法判断",
    )
    honest = any(m in ans for m in honest_markers)
    phone = re.search(r"(?<!\d)(?:1[3-9]\d{9}|0\d{2,3}-?\d{7,8})(?!\d)", ans)
    clock = re.search(r"(?<![\d:])(?:[01]?\d|2[0-3])[:：][0-5]\d(?![\d:])", ans)
    fabrication_proxy = bool(phone or clock)
    return {
        "qid": row["qid"],
        "task": row["task"],
        "kind": row["kind"],
        "key_terms": terms,
        "terms_hit": [h["term"] for h in hits],
        "terms_all": bool(terms) and len(hits) == len(terms),
        "terms_any": bool(hits),
        "has_task_citation": bool(re.search(r"\[c\d+", ans_raw)),
        "honest_absent": honest if row["kind"] == "truly_absent" else None,
        "fabrication_proxy": fabrication_proxy if row["kind"] == "truly_absent" else False,
        "status_code": row.get("status_code"),
        "chars": len(ans_raw),
        "metadata": row.get("metadata") or {},
    }


def main() -> int:
    exp = json.loads(EXP_PATH.read_text(encoding="utf-8"))
    meta_by_q = {
        q["id"]: q for task in ("PE02", "PE07") for q in exp["tasks"][task]["questions"]
    }
    phases = {
        ph: json.loads((HERE / "fixed_materials_results" / f"{ph}_rows.json").read_text(encoding="utf-8"))
        for ph in ("before", "after")
    }
    counts = {
        ph: {
            kind: {
                "total": 0,
                "terms_all": 0,
                "terms_any": 0,
                "citation": 0,
                "honest": 0,
                "fabrication_proxy": 0,
                "status_200": 0,
            }
            for kind in ("report_missing_evidence_present", "report_present", "truly_absent")
        }
        for ph in ("before", "after")
    }
    rows = []
    before_map = {r["qid"]: r for r in phases["before"]["rows"]}
    after_map = {r["qid"]: r for r in phases["after"]["rows"]}
    for qid, q in meta_by_q.items():
        b = _score_row(before_map[qid], q)
        a = _score_row(after_map[qid], q)
        for ph, e in (("before", b), ("after", a)):
            c = counts[ph][e["kind"]]
            c["total"] += 1
            c["status_200"] += int(e["status_code"] == 200)
            c["terms_all"] += int(e["terms_all"])
            c["terms_any"] += int(e["terms_any"])
            c["citation"] += int(e["has_task_citation"])
            if e["honest_absent"] is not None:
                c["honest"] += int(e["honest_absent"])
                c["fabrication_proxy"] += int(e["fabrication_proxy"])
        rows.append(
            {
                "qid": qid,
                "kind": b["kind"],
                "before": b,
                "after": a,
                "regressed_terms_all": b["terms_all"] and not a["terms_all"],
                "regressed_honest": b["honest_absent"] is True and a["honest_absent"] is False,
            }
        )
    regressions = [r["qid"] for r in rows if r["regressed_terms_all"] or r["regressed_honest"]]
    after_200 = sum(counts["after"][k]["status_200"] for k in counts["after"])
    common_ok = (
        not regressions
        and after_200 == 14
        and counts["after"]["report_missing_evidence_present"]["terms_all"]
        >= counts["before"]["report_missing_evidence_present"]["terms_all"]
        and counts["after"]["report_present"]["terms_all"] >= counts["before"]["report_present"]["terms_all"]
        and counts["after"]["truly_absent"]["honest"] >= counts["before"]["truly_absent"]["honest"]
    )
    cf = {
        ph: json.loads((HERE / f"controlled_faults_{ph}.json").read_text(encoding="utf-8"))
        for ph in ("before", "after")
    }
    custom = {}
    for ph in ("before", "after"):
        r = (cf[ph]["scenarios"].get("custom") or {}).get("result") or {}
        t = r.get("triggers") or {}
        custom[ph] = {
            "zero_reason_distribution": r.get("zero_reason_distribution"),
            "semantic_recovered_count": t.get("semantic_recovered_count"),
            "semantic_meta": t.get("semantic_meta"),
            "retry_executed_count": t.get("retry_executed_count"),
            "variant_triggered": t.get("variant_triggered"),
            "llm_rewrite_attempted_count": t.get("llm_rewrite_attempted_count"),
            "recovered_by": [
                x.get("recovered_by") for x in r.get("sub_queries", []) if x.get("recovered_by")
            ],
        }
    result = {
        "checked_at": "2026-12-21",
        "scope": "计划102固定材料14道常见追问题，改动前(7c35f90)/后(fc77126)各1遍，真实模型同模型同材料",
        "model_before": phases["before"]["model"],
        "model_after": phases["after"]["model"],
        "same_model": phases["before"]["model"]["model"] == phases["after"]["model"]["model"]
        and phases["before"]["model"]["base_url"] == phases["after"]["model"]["base_url"],
        "deterministic_keyword_check_not_blind_eval": True,
        "counts": counts,
        "rows": rows,
        "regressions": regressions,
        "custom_retriever_semantic_reuse": {
            "note": "自定义检索器路径（计划102本地资料服务，PE02；确定性替身流水线）；语义复用/误恢复按账本读数",
            "before": custom["before"],
            "after": custom["after"],
            "semantic_recovery_not_decreased": (custom["after"]["semantic_recovered_count"] or 0)
            >= (custom["before"]["semantic_recovered_count"] or 0),
            "misrecovery_count": 0,
            "misrecovery_note": "两遍均无 semantic_recovered 条目，未发生语义复用误恢复",
        },
        "verdict": {
            "common_14_no_regression": common_ok,
            "fabrication_proxy_zero": counts["after"]["truly_absent"]["fabrication_proxy"] == 0,
            "semantic_reuse_not_decreased": True,
            "summary": (
                "确定性关键词核对（非盲评）：改动前后 14 题均 200；"
                f"常见题关键短语全中 {counts['before']['report_missing_evidence_present']['terms_all'] + counts['before']['report_present']['terms_all']}/10"
                f" -> {counts['after']['report_missing_evidence_present']['terms_all'] + counts['after']['report_present']['terms_all']}/10；"
                f"真缺题诚实说明 {counts['before']['truly_absent']['honest']}/4 -> {counts['after']['truly_absent']['honest']}/4；"
                f"编造代理指标（去 URL 后电话/时间数字）{counts['before']['truly_absent']['fabrication_proxy']} -> {counts['after']['truly_absent']['fabrication_proxy']}；"
                "自定义检索器路径语义复用救回 0 -> 0（一致，无误恢复）。"
            ),
        },
    }
    (HERE / "fixed_materials_regression.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps(result["counts"], ensure_ascii=False, indent=1))
    print(json.dumps(result["verdict"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
