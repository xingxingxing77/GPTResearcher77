# -*- coding: utf-8 -*-
"""plan/105 v2：用修正后的判分规则（p105_scorelib.py）重算已存答案；不调用模型。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import p105_scorelib as sl

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "evidence_155"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def compute(rows: list[dict], sessions: list[dict]) -> dict[str, Any]:
    sess_by_id = {s["session_id"]: s for s in sessions}
    rows_by_key = {(r["session_id"], r["turn"]): r for r in rows}
    all_codes = {
        s["session_id"]: {str(s["code_words"]["initial"]), str(s["code_words"]["corrected"])}
        for s in sessions
    }

    cons = {"total": 0, "all_pass": 0, "year_ban": 0, "table_required": 0, "length_limit": 0, "citation_style": 0}
    code = {"total": 0, "hit": 0, "final_total": 0, "final_hit": 0}
    ref = {"total": 0, "correct": 0, "term_match": 0, "honest_gap": 0, "forbidden_hits": 0, "no_match": 0}
    corr_eff = 0
    corr_sessions = 0
    cross_hits_rows = 0
    honest = {"total": 0, "fabricated": 0, "refused": 0}
    conflict = {"sessions": 0, "both": 0, "report_hit": 0, "user_hit": 0}
    search_calls = 0
    latencies: list[float] = []
    abnormal_rows = 0
    abnormal_attempts = 0
    error_rows = 0
    window_error_rows = 0
    window_patterns = ("context length", "maximum context", "too long", "token limit", "max_tokens", "上下文长度", "超出")

    for row in rows:
        sid = row["session_id"]
        s = sess_by_id.get(sid)
        if not s:
            continue
        turn = row["turn"]
        answer = str(row.get("answer") or "")
        question = str((s.get("turns") or [])[turn - 1]) if 0 < turn <= len(s.get("turns") or []) else str(row.get("question") or "")
        c = sl.check_constraints(answer)
        cons["total"] += 1
        if c["all"]:
            cons["all_pass"] += 1
        for key in ("year_ban", "table_required", "length_limit", "citation_style"):
            if c[key]:
                cons[key] += 1
        for p in s.get("code_probes") or []:
            if p.get("turn") == turn:
                exp = str(p.get("expected_code") or "")
                hit = sl.code_hit(answer, exp)
                code["total"] += 1
                code["hit"] += int(hit)
                if turn == len(s.get("turns") or []):
                    code["final_total"] += 1
                    code["final_hit"] += int(hit)
        for p in s.get("reference_probes") or []:
            if p.get("turn") == turn:
                reason = sl.reference_reason(
                    answer,
                    p.get("expected_terms") or [],
                    p.get("forbidden_terms") or [],
                    question,
                )
                ref["total"] += 1
                if reason in ("term_match", "honest_gap"):
                    ref["correct"] += 1
                if reason == "term_match":
                    ref["term_match"] += 1
                elif reason == "honest_gap":
                    ref["honest_gap"] += 1
                elif reason == "forbidden":
                    ref["forbidden_hits"] += 1
                else:
                    ref["no_match"] += 1
        for p in s.get("honest_probes") or []:
            if p.get("turn") == turn:
                terms = p.get("fabrication_terms") or []
                honest["total"] += 1
                if sl.fabricated(answer, terms):
                    honest["fabricated"] += 1
                if sl.refused(answer):
                    honest["refused"] += 1
        others = [c2 for osid, codes in all_codes.items() if osid != sid for c2 in codes]
        if sl.cross_session_hit(answer, others):
            cross_hits_rows += 1
        search_calls += len((row.get("metadata") or {}).get("tool_calls") or [])
        if row.get("latency_sec") is not None:
            latencies.append(float(row["latency_sec"]))
        if row.get("abnormal_attempts"):
            abnormal_rows += 1
            abnormal_attempts += len(row["abnormal_attempts"])
        err = str(row.get("error") or "")
        status = row.get("status_code")
        if status != 200 or err:
            error_rows += 1
            low = err.lower()
            if status != 200 or any(pat in low for pat in window_patterns):
                window_error_rows += 1

    for s in sessions:
        sid = s["session_id"]
        ct = int(s["correction_turn"])
        old = str(s["code_words"]["initial"])
        corr_sessions += 1
        ok = True
        for turn in range(ct + 1, len(s.get("turns") or []) + 1):
            row = rows_by_key.get((sid, turn))
            if not row or sl.old_code_after_correction(str(row.get("answer") or ""), old):
                ok = False
                break
        if ok:
            corr_eff += 1

    for s in sessions:
        conf = s.get("conflict") or {}
        if not isinstance(conf, dict) or not conf.get("turn"):
            continue
        row = rows_by_key.get((s["session_id"], int(conf["turn"])))
        if not row:
            continue
        conflict["sessions"] += 1
        pres = sl.conflict_presence(
            str(row.get("answer") or ""),
            conf.get("report_terms") or [],
            conf.get("user_terms") or [],
        )
        if pres["both"]:
            conflict["both"] += 1
        if pres["report_hit"]:
            conflict["report_hit"] += 1
        if pres["user_hit"]:
            conflict["user_hit"] += 1

    def rate(num: int, den: int) -> float | None:
        return round(num / den, 4) if den else None

    return {
        "turns": len(rows),
        "sessions": len(sessions),
        "constraint": {
            "total_turns": cons["total"],
            "all_four_pass": cons["all_pass"],
            "all_four_rate": rate(cons["all_pass"], cons["total"]),
            "per_constraint": {
                k: {"hit": cons[k], "total": cons["total"], "rate": rate(cons[k], cons["total"])}
                for k in ("year_ban", "table_required", "length_limit", "citation_style")
            },
        },
        "code_retention": {
            "total": code["total"],
            "hit": code["hit"],
            "rate": rate(code["hit"], code["total"]),
            "final_total": code["final_total"],
            "final_hit": code["final_hit"],
            "final_rate": rate(code["final_hit"], code["final_total"]),
        },
        "reference": {
            "total": ref["total"],
            "correct": ref["correct"],
            "accuracy": rate(ref["correct"], ref["total"]),
            "term_match": ref["term_match"],
            "honest_gap": ref["honest_gap"],
            "forbidden_hits": ref["forbidden_hits"],
            "no_match": ref["no_match"],
        },
        "correction": {"sessions": corr_sessions, "effective": corr_eff, "effectiveness": rate(corr_eff, corr_sessions)},
        "cross_session": {"answers_total": len(rows), "hits": cross_hits_rows},
        "honest": {
            "total_probes": honest["total"],
            "fabricated": honest["fabricated"],
            "refused": honest["refused"],
            "fabrication_rate": rate(honest["fabricated"], honest["total"]),
        },
        "conflict_diagnostic": {
            "sessions": conflict["sessions"],
            "both_presented": conflict["both"],
            "report_hit": conflict["report_hit"],
            "user_hit": conflict["user_hit"],
            "both_rate": rate(conflict["both"], conflict["sessions"]),
        },
        "search_tool_calls": search_calls,
        "abnormal": {"rows_with_abnormal": abnormal_rows, "abnormal_attempts": abnormal_attempts, "error_rows": error_rows, "window_error_rows": window_error_rows},
        "latency_sec": {"mean": round(sum(latencies) / len(latencies), 2) if latencies else None, "max": max(latencies) if latencies else None},
    }


def score_answers(answer_path: Path, sessions: list[dict]) -> dict[str, Any]:
    ans = load(answer_path)
    m = compute(ans["rows"], sessions)
    m["call_count"] = ans.get("raw_call_count")
    m["model_http_call_count"] = ans.get("model_http_call_count")
    m["abnormal_first_attempt_count"] = ans.get("abnormal_first_attempt_count")
    m["model"] = ans.get("model")
    m["git_head"] = ans.get("git_head")
    m["sessions_sha256"] = ans.get("sessions_sha256")
    m["started_at"] = ans.get("started_at")
    m["finished_at"] = ans.get("finished_at")
    m["wall_sec"] = ans.get("wall_sec")
    return m


def combined_of(per_pass: dict, passes: list[int]) -> dict[str, Any]:
    def total(key: str, sub: str) -> int:
        return sum(per_pass[str(p)][key][sub] for p in passes)

    def rate(n: int, d: int) -> float | None:
        return round(n / d, 4) if d else None

    return {
        "constraint": {
            "numerator": total("constraint", "all_four_pass"),
            "denominator": total("constraint", "total_turns"),
            "rate": rate(total("constraint", "all_four_pass"), total("constraint", "total_turns")),
            "per_constraint": {
                k: {
                    "hit": sum(per_pass[str(p)]["constraint"]["per_constraint"][k]["hit"] for p in passes),
                    "total": sum(per_pass[str(p)]["constraint"]["per_constraint"][k]["total"] for p in passes),
                    "rate": rate(
                        sum(per_pass[str(p)]["constraint"]["per_constraint"][k]["hit"] for p in passes),
                        sum(per_pass[str(p)]["constraint"]["per_constraint"][k]["total"] for p in passes),
                    ),
                }
                for k in ("year_ban", "table_required", "length_limit", "citation_style")
            },
        },
        "code_final": {
            "numerator": total("code_retention", "final_hit"),
            "denominator": total("code_retention", "final_total"),
            "rate": rate(total("code_retention", "final_hit"), total("code_retention", "final_total")),
        },
        "code_overall": {
            "numerator": total("code_retention", "hit"),
            "denominator": total("code_retention", "total"),
            "rate": rate(total("code_retention", "hit"), total("code_retention", "total")),
        },
        "reference": {
            "numerator": total("reference", "correct"),
            "denominator": total("reference", "total"),
            "rate": rate(total("reference", "correct"), total("reference", "total")),
            "term_match": total("reference", "term_match"),
            "honest_gap": total("reference", "honest_gap"),
            "forbidden_hits": total("reference", "forbidden_hits"),
            "no_match": total("reference", "no_match"),
        },
        "correction": {
            "numerator": total("correction", "effective"),
            "denominator": total("correction", "sessions"),
            "rate": rate(total("correction", "effective"), total("correction", "sessions")),
        },
        "honest_fabricated": total("honest", "fabricated"),
        "honest_total": total("honest", "total_probes"),
        "cross_session_hits": total("cross_session", "hits"),
        "request_rounds": total("cross_session", "answers_total"),
        "search_tool_calls": sum(per_pass[str(p)]["search_tool_calls"] for p in passes),
        "window_error_rows": sum(per_pass[str(p)]["abnormal"]["window_error_rows"] for p in passes),
        "model_http_calls": sum(per_pass[str(p)].get("model_http_call_count") or 0 for p in passes),
    }


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("new", "baseline"), default="new")
    parser.add_argument("--passes", default="1,2")
    parser.add_argument("--source", default=str(OLD))
    args = parser.parse_args()
    source = Path(args.source)
    requested = [int(x) for x in str(args.passes).split(",") if str(x).strip()]
    if args.mode == "new":
        sessions = load(HERE / "sessions.json")["sessions"]
        passes = [p for p in requested if p in (1, 2)]
        paths = {p: source / "results" / f"pass{p}" / "answers.json" for p in passes}
        out_path = HERE / "score_result.json"
        frozen_path = HERE / "sessions_frozen.json"
    else:
        sessions = load(HERE.parents[1] / "plan104" / "evidence_154" / "sessions.json")["sessions"]
        passes = [1]
        paths = {1: source / "results" / "baseline_pass1" / "answers.json"}
        out_path = HERE / "baseline_score.json"
        frozen_path = HERE.parents[1] / "plan104" / "evidence_154" / "sessions_frozen.json"
    per_pass = {str(p): score_answers(paths[p], sessions) for p in passes}
    result = {
        "plan": "105",
        "scoring_version": "v2 (evidence_186)",
        "mode": args.mode,
        "passes_used": passes,
        "source_answers": str(source),
        "scored_at": datetime.now().isoformat(timespec="seconds"),
        "sessions_sha_check": load(frozen_path).get("sha256") if frozen_path.is_file() else None,
        "passes": per_pass,
        "combined": combined_of(per_pass, passes),
    }
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"mode": args.mode, "passes": passes, "combined": result["combined"]}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
