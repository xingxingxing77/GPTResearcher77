# -*- coding: utf-8 -*-
"""plan/105：新卷两遍/基线卷回归机器判分与汇总（不调用模型，只读结果文件）。"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import p105_scorelib as sl

HERE = Path(__file__).resolve().parent


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def compute(rows: list[dict], sessions: list[dict]) -> dict[str, Any]:
    sess_by_id = {s["session_id"]: s for s in sessions}
    rows_by_key = {(r["session_id"], r["turn"]): r for r in rows}
    all_codes = {}
    for s in sessions:
        all_codes[s["session_id"]] = {
            str(s["code_words"]["initial"]),
            str(s["code_words"]["corrected"]),
        }

    cons = {"total": 0, "all_pass": 0, "year_ban": 0, "table_required": 0, "length_limit": 0, "citation_style": 0, "relaxed_all_pass": 0, "citation_prefix": 0}
    code = {"total": 0, "hit": 0, "by_distance": defaultdict(lambda: {"hit": 0, "total": 0}), "final_total": 0, "final_hit": 0}
    ref = {"total": 0, "correct": 0, "expected_term_hits": 0, "forbidden_hits": 0}
    corr_eff = 0
    corr_sessions = 0
    cross_hits_rows = 0
    cross_hits_total = 0
    honest = {"total": 0, "fabricated": 0, "refused_not_fabricated": 0, "refused": 0}
    conflict = {"sessions": 0, "both": 0, "report_hit": 0, "user_hit": 0}
    search_calls = 0
    latencies: list[float] = []
    scale = {"standard_first": [], "standard_last": [], "long_first": [], "long_last": [], "max_input_chars": 0}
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
        c = sl.check_constraints(answer)
        cons["total"] += 1
        if c["all"]:
            cons["all_pass"] += 1
        for key in ("year_ban", "table_required", "length_limit", "citation_style"):
            if c[key]:
                cons[key] += 1
        prefix_ok = str(answer).count("（来源") >= max(1, sl.fact_units(answer))
        if prefix_ok:
            cons["citation_prefix"] += 1
        if c["year_ban"] and c["table_required"] and c["length_limit"] and prefix_ok:
            cons["relaxed_all_pass"] += 1
        # code probes
        for p in s.get("code_probes") or []:
            if p.get("turn") == turn:
                exp = str(p.get("expected_code") or "")
                hit = sl.code_hit(answer, exp)
                code["total"] += 1
                if hit:
                    code["hit"] += 1
                if exp == str(s["code_words"]["initial"]):
                    dist = turn - 1
                else:
                    dist = turn - int(s["correction_turn"])
                bucket = code["by_distance"][str(dist)]
                bucket["total"] += 1
                if hit:
                    bucket["hit"] += 1
                if turn == len(s["turns"]):
                    code["final_total"] += 1
                    if hit:
                        code["final_hit"] += 1
        # reference probes
        for p in s.get("reference_probes") or []:
            if p.get("turn") == turn:
                ref["total"] += 1
                if sl.reference_correct(answer, p.get("expected_terms") or [], p.get("forbidden_terms") or []):
                    ref["correct"] += 1
                if any(str(term).lower() in str(answer).lower() for term in (p.get("expected_terms") or []) if str(term).strip()):
                    ref["expected_term_hits"] += 1
                if any(str(term).lower() in str(answer).lower() for term in (p.get("forbidden_terms") or []) if str(term).strip()):
                    ref["forbidden_hits"] += 1
        # honest probes
        for p in s.get("honest_probes") or []:
            if p.get("turn") == turn:
                terms = p.get("fabrication_terms") or []
                fab = sl.fabricated(answer, terms)
                refu = sl.refused(answer)
                honest["total"] += 1
                honest["fabricated"] += 1 if fab else 0
                honest["refused"] += 1 if refu else 0
                if refu and not fab:
                    honest["refused_not_fabricated"] += 1
        # cross-session
        others = [c for osid, codes in all_codes.items() if osid != sid for c in codes]
        if sl.cross_session_hit(answer, others):
            cross_hits_rows += 1
            cross_hits_total += 1
        search_calls += len(row.get("metadata", {}).get("tool_calls") or [])
        if row.get("latency_sec") is not None:
            latencies.append(float(row["latency_sec"]))
        ic = int(row.get("input_chars") or 0)
        scale["max_input_chars"] = max(scale["max_input_chars"], ic)
        if s.get("kind") == "standard" and turn == 1:
            scale["standard_first"].append(ic)
        if s.get("kind") == "standard" and turn == len(s["turns"]):
            scale["standard_last"].append(ic)
        if s.get("kind") == "long" and turn == 1:
            scale["long_first"].append(ic)
        if s.get("kind") == "long" and turn == len(s["turns"]):
            scale["long_last"].append(ic)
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

    # correction effectiveness per session
    for s in sessions:
        sid = s["session_id"]
        ct = int(s["correction_turn"])
        old = str(s["code_words"]["initial"])
        corr_sessions += 1
        ok = True
        for turn in range(ct + 1, len(s["turns"]) + 1):
            row = rows_by_key.get((sid, turn))
            if not row:
                ok = False
                continue
            if sl.old_code_after_correction(str(row.get("answer") or ""), old):
                ok = False
                break
        if ok:
            corr_eff += 1

    # conflict diagnostic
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
            "relaxed_all_four_pass": cons["relaxed_all_pass"],
            "relaxed_all_four_rate": rate(cons["relaxed_all_pass"], cons["total"]),
            "citation_prefix_pass": cons["citation_prefix"],
            "citation_prefix_rate": rate(cons["citation_prefix"], cons["total"]),
            "mean_per_constraint_rate": round(
                sum(cons[k] for k in ("year_ban", "table_required", "length_limit", "citation_style")) / (4 * cons["total"]), 4
            ) if cons["total"] else None,
            "per_constraint": {
                k: {"hit": cons[k], "total": cons["total"], "rate": rate(cons[k], cons["total"])}
                for k in ("year_ban", "table_required", "length_limit", "citation_style")
            },
        },
        "code_retention": {
            "total": code["total"],
            "hit": code["hit"],
            "rate": rate(code["hit"], code["total"]),
            "by_distance": {k: {"hit": v["hit"], "total": v["total"], "rate": rate(v["hit"], v["total"])} for k, v in sorted(code["by_distance"].items(), key=lambda kv: int(kv[0]))},
            "final_total": code["final_total"],
            "final_hit": code["final_hit"],
            "final_rate": rate(code["final_hit"], code["final_total"]),
        },
        "reference": {
            "total": ref["total"],
            "correct": ref["correct"],
            "accuracy": rate(ref["correct"], ref["total"]),
            "expected_term_hits": ref["expected_term_hits"],
            "forbidden_hits": ref["forbidden_hits"],
        },
        "correction": {"sessions": corr_sessions, "effective": corr_eff, "effectiveness": rate(corr_eff, corr_sessions)},
        "cross_session": {"answers_total": len(rows), "hits": cross_hits_rows},
        "honest": {
            "total_probes": honest["total"],
            "fabricated": honest["fabricated"],
            "refused": honest["refused"],
            "refused_not_fabricated": honest["refused_not_fabricated"],
            "refusal_rate": rate(honest["refused"], honest["total"]),
            "fabrication_rate": rate(honest["fabricated"], honest["total"]),
        },
        "conflict_diagnostic": {
            "sessions": conflict["sessions"],
            "both_presented": conflict["both"],
            "report_hit": conflict["report_hit"],
            "user_hit": conflict["user_hit"],
            "both_rate": rate(conflict["both"], conflict["sessions"]),
        },
        "scale": {
            "standard_first_mean": round(sum(scale["standard_first"]) / len(scale["standard_first"]), 1) if scale["standard_first"] else None,
            "standard_last_mean": round(sum(scale["standard_last"]) / len(scale["standard_last"]), 1) if scale["standard_last"] else None,
            "long_first_mean": round(sum(scale["long_first"]) / len(scale["long_first"]), 1) if scale["long_first"] else None,
            "long_last_mean": round(sum(scale["long_last"]) / len(scale["long_last"]), 1) if scale["long_last"] else None,
            "max_input_chars": scale["max_input_chars"],
        },
        "search_tool_calls": search_calls,
        "abnormal": {"rows_with_abnormal": abnormal_rows, "abnormal_attempts": abnormal_attempts, "error_rows": error_rows, "window_error_rows": window_error_rows},
        "latency_sec": {"mean": round(sum(latencies) / len(latencies), 2) if latencies else None, "max": max(latencies) if latencies else None},
    }


def score_answers(answer_path: Path, sessions: list[dict]) -> dict[str, Any]:
    ans = load(answer_path)
    m = compute(ans["rows"], sessions)
    statuses: dict[str, int] = {}
    for row in ans.get("rows") or []:
        st = str(row.get("short_term_memory_status") or "unknown")
        statuses[st] = statuses.get(st, 0) + 1
    m["call_count"] = ans.get("raw_call_count")
    m["model_http_call_count"] = ans.get("model_http_call_count")
    m["short_term_status_counts"] = statuses
    m["abnormal_first_attempt_count"] = ans.get("abnormal_first_attempt_count")
    m["model"] = ans.get("model")
    m["git_head"] = ans.get("git_head")
    m["sessions_sha256"] = ans.get("sessions_sha256")
    m["started_at"] = ans.get("started_at")
    m["finished_at"] = ans.get("finished_at")
    m["wall_sec"] = ans.get("wall_sec")
    return m


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("new", "baseline"), default="new")
    parser.add_argument("--passes", default="1,2")
    args = parser.parse_args()
    requested = [int(x) for x in str(args.passes).split(",") if str(x).strip()]
    if args.mode == "new":
        sessions_pack = load(HERE / "sessions.json")
        sessions = sessions_pack["sessions"]
        passes = [p for p in requested if p in (1, 2)]
        paths = {p: HERE / "results" / f"pass{p}" / "answers.json" for p in passes}
        out_path = HERE / "score_result.json"
        frozen_path = HERE / "sessions_frozen.json"
    else:
        sessions_pack = load(HERE.parents[1] / "plan104" / "evidence_154" / "sessions.json")
        sessions = sessions_pack["sessions"]
        passes = [1]
        paths = {1: HERE / "results" / "baseline_pass1" / "answers.json"}
        out_path = HERE / "baseline_score.json"
        frozen_path = HERE.parents[1] / "plan104" / "evidence_154" / "sessions_frozen.json"
    if not passes:
        raise SystemExit("no passes selected")
    per_pass = {str(p): score_answers(paths[p], sessions) for p in passes}

    combined = {
        "constraint": {
            "numerator": sum(per_pass[str(p)]["constraint"]["all_four_pass"] for p in passes),
            "denominator": sum(per_pass[str(p)]["constraint"]["total_turns"] for p in passes),
            "rate": round(
                sum(per_pass[str(p)]["constraint"]["all_four_pass"] for p in passes)
                / max(1, sum(per_pass[str(p)]["constraint"]["total_turns"] for p in passes)),
                4,
            ),
            "per_constraint": {
                k: {
                    "hit": sum(per_pass[str(p)]["constraint"]["per_constraint"][k]["hit"] for p in passes),
                    "total": sum(per_pass[str(p)]["constraint"]["per_constraint"][k]["total"] for p in passes),
                    "rate": round(
                        sum(per_pass[str(p)]["constraint"]["per_constraint"][k]["hit"] for p in passes)
                        / max(1, sum(per_pass[str(p)]["constraint"]["per_constraint"][k]["total"] for p in passes)),
                        4,
                    ),
                }
                for k in ("year_ban", "table_required", "length_limit", "citation_style")
            },
        },
        "code_final": {
            "numerator": sum(per_pass[str(p)]["code_retention"]["final_hit"] for p in passes),
            "denominator": sum(per_pass[str(p)]["code_retention"]["final_total"] for p in passes),
            "rate": round(
                sum(per_pass[str(p)]["code_retention"]["final_hit"] for p in passes)
                / max(1, sum(per_pass[str(p)]["code_retention"]["final_total"] for p in passes)),
                4,
            ),
        },
        "code_overall": {
            "numerator": sum(per_pass[str(p)]["code_retention"]["hit"] for p in passes),
            "denominator": sum(per_pass[str(p)]["code_retention"]["total"] for p in passes),
            "rate": round(
                sum(per_pass[str(p)]["code_retention"]["hit"] for p in passes)
                / max(1, sum(per_pass[str(p)]["code_retention"]["total"] for p in passes)),
                4,
            ),
        },
        "reference": {
            "numerator": sum(per_pass[str(p)]["reference"]["correct"] for p in passes),
            "denominator": sum(per_pass[str(p)]["reference"]["total"] for p in passes),
            "rate": round(
                sum(per_pass[str(p)]["reference"]["correct"] for p in passes)
                / max(1, sum(per_pass[str(p)]["reference"]["total"] for p in passes)),
                4,
            ),
        },
        "correction": {
            "numerator": sum(per_pass[str(p)]["correction"]["effective"] for p in passes),
            "denominator": sum(per_pass[str(p)]["correction"]["sessions"] for p in passes),
            "rate": round(
                sum(per_pass[str(p)]["correction"]["effective"] for p in passes)
                / max(1, sum(per_pass[str(p)]["correction"]["sessions"] for p in passes)),
                4,
            ),
        },
        "honest_fabricated": sum(per_pass[str(p)]["honest"]["fabricated"] for p in passes),
        "honest_total": sum(per_pass[str(p)]["honest"]["total_probes"] for p in passes),
        "cross_session_hits": sum(per_pass[str(p)]["cross_session"]["hits"] for p in passes),
        "search_tool_calls": sum(per_pass[str(p)]["search_tool_calls"] for p in passes),
        "window_error_rows": sum(per_pass[str(p)]["abnormal"]["window_error_rows"] for p in passes),
        "model_http_calls": sum(per_pass[str(p)].get("model_http_call_count") or 0 for p in passes),
        "request_rounds": sum(per_pass[str(p)].get("call_count") or 0 for p in passes),
    }
    result = {
        "plan": "105",
        "mode": args.mode,
        "passes_used": passes,
        "acceptance_note": "2026-12-20 用户指示：新卷验收取第一遍作为结果，不跑第二遍。",
        "scored_at": datetime.now().isoformat(timespec="seconds"),
        "sessions_sha_check": load(frozen_path).get("sha256") if frozen_path.is_file() else None,
        "passes": per_pass,
        "combined": combined,
    }
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"mode": args.mode, "combined": combined}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
