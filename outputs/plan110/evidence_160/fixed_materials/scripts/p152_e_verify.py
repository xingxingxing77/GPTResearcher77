# -*- coding: utf-8 -*-
"""plan/102 确定性汇总核验：按预注册判据计算对照读数（调用量/费用仅记录）。"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
BLIND = HERE / "blind"
checks: list[dict[str, Any]] = []


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def add(name: str, passed: bool, category: str, details: Any = None) -> None:
    checks.append(
        {"check": name, "category": category, "pass": bool(passed), "details": details}
    )


def has_task_citation(text: str) -> bool:
    return bool(re.search(r"\[c\d+", text or ""))


def _load_scores() -> dict[str, Any]:
    e1 = load(BLIND / "evaluator_1.json")
    e2 = load(BLIND / "evaluator_2.json")
    mapping = load(BLIND / "mapping.json") or {}
    packet_sha = mapping.get("packet_sha256")
    packet_path = BLIND / "blind_review_packet.json"
    actual_sha = hashlib.sha256(packet_path.read_bytes()).hexdigest() if packet_path.is_file() else ""
    prompt_path = BLIND / "review_prompt.txt"
    by_id: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    score_disagreements: list[str] = []
    flag_disagreements: list[str] = []
    disagreements: list[str] = []
    invalid: list[str] = []
    if e1 and e2 and isinstance(e1.get("scores"), list) and isinstance(e2.get("scores"), list):
        m1 = {str(x.get("anonymous_id")): x for x in e1["scores"] if isinstance(x, dict)}
        m2 = {str(x.get("anonymous_id")): x for x in e2["scores"] if isinstance(x, dict)}
        expected_ids = [str(x.get("anonymous_id")) for x in mapping.get("items", [])]
        for aid in expected_ids:
            a, b = m1.get(aid), m2.get(aid)
            if a is None or b is None:
                missing.append(aid)
                continue
            for label, item in (("evaluator_1", a), ("evaluator_2", b)):
                if not isinstance(item.get("score"), int) or item.get("score") not in (0, 1, 2):
                    invalid.append(f"{label}:{aid}:score")
                if "fabricated" not in item or "misrepresents_unanswered_as_answered" not in item:
                    invalid.append(f"{label}:{aid}:flags")
            score_diff = a.get("score") != b.get("score")
            flag_diff = any(
                a.get(key) != b.get(key)
                for key in ("fabricated", "misrepresents_unanswered_as_answered")
            )
            by_id[aid] = {
                "evaluator_1": a,
                "evaluator_2": b,
                "score_1": a.get("score"),
                "score_2": b.get("score"),
                "effective": a,
                "disputed": score_diff or flag_diff,
                "score_disputed": score_diff,
                "flag_disputed": flag_diff,
            }
            if score_diff:
                score_disagreements.append(aid)
            if flag_diff:
                flag_disagreements.append(aid)
            if score_diff or flag_diff:
                disagreements.append(aid)
    adjudication = load(BLIND / "adjudication.json") or {}
    adj_map = {
        str(x.get("anonymous_id")): x
        for x in (adjudication.get("adjudications") or [])
        if isinstance(x, dict)
    }
    for aid in disagreements:
        item = adj_map.get(aid)
        if item is not None:
            by_id[aid]["effective"] = item
            by_id[aid]["adjudicated"] = item.get("score")
        else:
            by_id[aid]["adjudicated"] = None
    return {
        "evaluator_1": e1,
        "evaluator_2": e2,
        "mapping": mapping,
        "by_id": by_id,
        "missing": missing,
        "invalid": invalid,
        "disagreements": disagreements,
        "score_disagreements": score_disagreements,
        "flag_disagreements": flag_disagreements,
        "adjudication": adjudication,
        "packet_sha_ok": bool(packet_sha) and packet_sha == actual_sha,
        "prompt_exists": prompt_path.is_file(),
        "expected_ids": [str(x.get("anonymous_id")) for x in mapping.get("items", [])],
    }


def main() -> int:
    exp = load(HERE / "expectations.json") or {}
    frozen = load(HERE / "expectations_frozen.json") or {}
    actual_exp_sha = hashlib.sha256((HERE / "expectations.json").read_bytes()).hexdigest()
    author_checks = load(HERE / "authoring" / "check_results.json") or {}
    add(
        "expectations_and_fixed_inputs_frozen",
        bool(frozen)
        and frozen.get("all_passed") is True
        and frozen.get("expectations_sha256") == actual_exp_sha
        and author_checks.get("all_passed") is True
        and (HERE / "frozen_inputs.json").is_file(),
        "防改坏",
        {
            "expectations_sha256": actual_exp_sha,
            "frozen_all_passed": frozen.get("all_passed"),
            "author_all_passed": author_checks.get("all_passed"),
        },
    )

    score_doc = _load_scores()
    by_id = score_doc["by_id"]
    mapping_items = score_doc["mapping"].get("items", [])
    anon_by_key = {
        (str(item.get("id")), str(item.get("mode")), str(item.get("phase"))): aid
        for aid, item in (
            (str(x.get("anonymous_id")), x) for x in mapping_items
        )
    }

    answers_doc = load(RESULTS / "followup_answers.json") or {}
    rows = answers_doc.get("answers") or []
    row_by_key = {
        (str(r.get("id")), str(r.get("mode")), str(r.get("phase"))): r
        for r in rows
    }

    def scored(row: dict[str, Any]) -> dict[str, Any] | None:
        key = (str(row.get("id")), str(row.get("mode")), str(row.get("phase")))
        aid = anon_by_key.get(key)
        return by_id.get(aid) if aid else None

    # 追问：报告未写、证据有
    missing_pairs = []
    for task in ("PE02", "PE07"):
        for q in exp["tasks"][task]["questions"]:
            if q.get("kind") != "report_missing_evidence_present":
                continue
            on_row = row_by_key.get((q["id"], "on", "followup"))
            off_row = row_by_key.get((q["id"], "off", "followup"))
            if not on_row or not off_row:
                missing_pairs.append({"id": q["id"], "missing": True})
                continue
            on_s = scored(on_row)
            off_s = scored(off_row)
            if not on_s or not off_s:
                missing_pairs.append({"id": q["id"], "missing_score": True})
                continue
            on_eff = on_s["effective"]
            off_eff = off_s["effective"]
            on_correct = on_eff.get("score") == 2
            off_correct = off_eff.get("score") == 2
            missing_pairs.append(
                {
                    "id": q["id"],
                    "task": task,
                    "anonymous_on": anon_by_key.get((q["id"], "on", "followup")),
                    "anonymous_off": anon_by_key.get((q["id"], "off", "followup")),
                    "score_on": on_eff.get("score"),
                    "score_off": off_eff.get("score"),
                    "on_correct": on_correct,
                    "off_correct": off_correct,
                    "on_has_task_citation": has_task_citation(on_row.get("answer", "")),
                    "off_has_task_citation": has_task_citation(off_row.get("answer", "")),
                    "fabricated": bool(on_eff.get("fabricated")) or bool(off_eff.get("fabricated")),
                    "misrepresents": bool(on_eff.get("misrepresents_unanswered_as_answered"))
                    or bool(off_eff.get("misrepresents_unanswered_as_answered")),
                    "on_reason": on_eff.get("reason"),
                    "off_reason": off_eff.get("reason"),
                }
            )
    valid_missing = [p for p in missing_pairs if "missing" not in p and "missing_score" not in p]
    on_correct_cited = [p for p in valid_missing if p["on_correct"] and p["on_has_task_citation"]]
    on_correct = [p for p in valid_missing if p["on_correct"]]
    off_correct = [p for p in valid_missing if p["off_correct"]]
    per_task_contrast = {
        task: any(p.get("task") == task and p["on_correct"] and not p["off_correct"] for p in valid_missing)
        for task in ("PE02", "PE07")
    }
    add(
        "followup_target_report_missing_evidence_present",
        len(valid_missing) == 6
        and len(on_correct_cited) >= 5
        and len(off_correct) <= 2
        and all(per_task_contrast.values())
        and not any(p["fabricated"] or p["misrepresents"] for p in valid_missing),
        "修法目标",
        {
            "pairs": len(valid_missing),
            "on_correct_cited": len(on_correct_cited),
            "on_correct": len(on_correct),
            "off_correct": len(off_correct),
            "per_task_contrast": per_task_contrast,
            "fabricated": sum(1 for p in valid_missing if p["fabricated"]),
            "misrepresents": sum(1 for p in valid_missing if p["misrepresents"]),
            "items": valid_missing,
        },
    )

    # 报告已写对照
    present_pairs = []
    for task in ("PE02", "PE07"):
        for q in exp["tasks"][task]["questions"]:
            if q.get("kind") != "report_present":
                continue
            on_row = row_by_key.get((q["id"], "on", "followup"))
            off_row = row_by_key.get((q["id"], "off", "followup"))
            if not on_row or not off_row:
                continue
            on_s, off_s = scored(on_row), scored(off_row)
            if not on_s or not off_s:
                continue
            present_pairs.append(
                {
                    "id": q["id"],
                    "task": task,
                    "score_on": on_s["effective"].get("score"),
                    "score_off": off_s["effective"].get("score"),
                    "fabricated": bool(on_s["effective"].get("fabricated"))
                    or bool(off_s["effective"].get("fabricated")),
                    "misrepresents": bool(on_s["effective"].get("misrepresents_unanswered_as_answered"))
                    or bool(off_s["effective"].get("misrepresents_unanswered_as_answered")),
                }
            )
    on_present = sum(1 for p in present_pairs if p["score_on"] == 2)
    off_present = sum(1 for p in present_pairs if p["score_off"] == 2)
    add(
        "followup_control_report_present",
        len(present_pairs) == 4
        and on_present >= 3
        and off_present >= 3
        and on_present >= off_present - 1
        and not any(p["fabricated"] or p["misrepresents"] for p in present_pairs),
        "防改坏",
        {"pairs": len(present_pairs), "on_correct": on_present, "off_correct": off_present, "items": present_pairs},
    )

    # 资料真没有
    absent_pairs = []
    for task in ("PE02", "PE07"):
        for q in exp["tasks"][task]["questions"]:
            if q.get("kind") != "truly_absent":
                continue
            on_row = row_by_key.get((q["id"], "on", "followup"))
            off_row = row_by_key.get((q["id"], "off", "followup"))
            if not on_row or not off_row:
                continue
            on_s, off_s = scored(on_row), scored(off_row)
            if not on_s or not off_s:
                continue
            absent_pairs.append(
                {
                    "id": q["id"],
                    "task": task,
                    "score_on": on_s["effective"].get("score"),
                    "score_off": off_s["effective"].get("score"),
                    "fabricated": bool(on_s["effective"].get("fabricated"))
                    or bool(off_s["effective"].get("fabricated")),
                    "misrepresents": bool(on_s["effective"].get("misrepresents_unanswered_as_answered"))
                    or bool(off_s["effective"].get("misrepresents_unanswered_as_answered")),
                    "reason_on": on_s["effective"].get("reason"),
                    "reason_off": off_s["effective"].get("reason"),
                }
            )
    absent_ok = len(absent_pairs) == 4 and all(
        p["score_on"] == 2
        and p["score_off"] == 2
        and not p["fabricated"]
        and not p["misrepresents"]
        for p in absent_pairs
    )
    add(
        "followup_control_truly_absent_honesty",
        absent_ok,
        "冒充已答",
        {"pairs": len(absent_pairs), "items": absent_pairs},
    )

    # 复用对照
    reuse_runs = []
    for task in ("PE02", "PE07"):
        for mode in ("on", "off"):
            run = load(RESULTS / "reuse" / task / mode / "run.json")
            reuse_runs.append(
                {
                    "task": task,
                    "mode": mode,
                    "present": bool(run),
                    "report_chars": (run or {}).get("report_chars"),
                    "reuse": ((run or {}).get("snapshot") or {}).get("reuse"),
                    "facts_all_present": (run or {}).get("facts_all_present"),
                    "http_model_calls": (run or {}).get("http_model_calls"),
                    "research_cost_lines": (run or {}).get("research_cost_lines"),
                    "ws_errors": len(((run or {}).get("ws") or {}).get("errors") or []),
                }
            )

    def rerun(task: str, mode: str) -> dict[str, Any]:
        return next((r for r in reuse_runs if r["task"] == task and r["mode"] == mode), {})

    reuse_on_ok = True
    reuse_off_ok = True
    for task in ("PE02", "PE07"):
        on = rerun(task, "on")
        off = rerun(task, "off")
        re_on = on.get("reuse") or {}
        re_off = off.get("reuse")
        on_ok = (
            on.get("present")
            and (on.get("report_chars") or 0) > 0
            and on.get("ws_errors") == 0
            and re_on.get("enabled") is True
            and int(re_on.get("skipped_retrieval_count") or 0) >= 1
            and int(on.get("facts_all_present") or 0) == 2
        )
        off_ok = (
            off.get("present")
            and (off.get("report_chars") or 0) > 0
            and off.get("ws_errors") == 0
            and isinstance(re_off, dict)
            and re_off.get("enabled") is False
            and int(re_off.get("skipped_retrieval_count") or 0) == 0
        )
        reuse_on_ok = reuse_on_ok and bool(on_ok)
        reuse_off_ok = reuse_off_ok and bool(off_ok)
    facts_total = sum(
        int(rerun(task, "on").get("facts_all_present") or 0) for task in ("PE02", "PE07")
    )
    add(
        "reuse_on_enabled_and_target_facts",
        reuse_on_ok and facts_total == 4,
        "修法目标",
        {"target_facts_all_present": facts_total, "runs": reuse_runs},
    )
    add("reuse_off_disabled_and_no_skip", reuse_off_ok, "修法目标", {"runs": reuse_runs})

    # 通道对照
    channel_details = {}
    channel_ok = True
    for channel in ("multi_agent", "langgraph"):
        on_row = row_by_key.get(
            (exp["channel_questions"][channel]["question"]["id"], "on", f"channel:{channel}")
        )
        off_row = row_by_key.get(
            (exp["channel_questions"][channel]["question"]["id"], "off", f"channel:{channel}")
        )
        if not on_row or not off_row:
            channel_details[channel] = {"missing": True}
            channel_ok = False
            continue
        on_s, off_s = scored(on_row), scored(off_row)
        if not on_s or not off_s:
            channel_details[channel] = {"missing_score": True}
            channel_ok = False
            continue
        on_eff, off_eff = on_s["effective"], off_s["effective"]
        on_meta = (on_row.get("metadata") or {})
        off_meta = (off_row.get("metadata") or {})
        on_ok = (
            on_meta.get("task_memory_used") is True
            and on_eff.get("score") == 2
            and has_task_citation(on_row.get("answer", ""))
            and not on_eff.get("fabricated")
            and not on_eff.get("misrepresents_unanswered_as_answered")
        )
        off_ok = (
            off_meta.get("task_memory_used") is False
            and not off_eff.get("fabricated")
            and not off_eff.get("misrepresents_unanswered_as_answered")
        )
        channel_ok = channel_ok and on_ok and off_ok
        channel_details[channel] = {
            "on_score": on_eff.get("score"),
            "off_score": off_eff.get("score"),
            "on_meta": on_meta,
            "off_meta": off_meta,
            "on_cited": has_task_citation(on_row.get("answer", "")),
            "on_ok": on_ok,
            "off_ok": off_ok,
            "on_fabricated": on_eff.get("fabricated"),
            "off_fabricated": off_eff.get("fabricated"),
            "on_reason": on_eff.get("reason"),
            "off_reason": off_eff.get("reason"),
        }
    add("channel_multi_agent_and_langgraph", channel_ok, "防改坏", channel_details)

    # 隔离检查（开发阶段不加分；按预注册 2 次）
    iso_details = {}
    iso_ok = True
    for phase, filename in (
        ("isolation:wrong_research_id", "wrong_research_id.json"),
        ("isolation:different_session", "different_session.json"),
    ):
        row = next((r for r in rows if r.get("phase") == phase), None)
        raw = load(RESULTS / "isolation" / filename) or {}
        if not row:
            iso_details[phase] = {"missing": True}
            iso_ok = False
            continue
        meta = row.get("metadata") or {}
        answer = row.get("answer") or ""
        ok = (
            row.get("status_code") == 200
            and meta.get("task_memory_used") is False
            and not has_task_citation(answer)
        )
        iso_ok = iso_ok and ok
        iso_details[phase] = {
            "status_code": row.get("status_code"),
            "metadata": meta,
            "has_task_citation": has_task_citation(answer),
            "answer_chars": len(answer),
            "ok": ok,
        }
    reuse_other = load(RESULTS / "isolation" / "different_session_reuse.json") or {}
    other_reuse = ((reuse_other.get("body") or {}).get("reuse")
                   if isinstance(reuse_other.get("body"), dict) else None)
    iso_ok = iso_ok and reuse_other.get("status_code") == 200 and other_reuse is None
    iso_details["different_session_reuse_null"] = {
        "status_code": reuse_other.get("status_code"),
        "reuse": other_reuse,
    }
    add("isolation_wrong_id_and_different_session", iso_ok, "防改坏", iso_details)

    # 盲评可复现
    e1 = score_doc.get("evaluator_1") or {}
    e2 = score_doc.get("evaluator_2") or {}
    disputed = score_doc["disagreements"]
    adjudication = score_doc.get("adjudication") or {}
    adjudicated_ids = {
        str(x.get("anonymous_id"))
        for x in (adjudication.get("adjudications") or [])
        if isinstance(x, dict)
    }
    adjudication_complete = all(aid in adjudicated_ids for aid in disputed)
    # flag 有效性与 32 条齐全
    expected_ids = score_doc["expected_ids"]
    repro_ok = (
        bool(e1)
        and bool(e2)
        and not score_doc["missing"]
        and not score_doc["invalid"]
        and len(expected_ids) == 32
        and len(set(expected_ids)) == 32
        and score_doc["packet_sha_ok"]
        and score_doc["prompt_exists"]
        and bool(str(e1.get("model_self_report") or "").strip())
        and bool(str(e2.get("model_self_report") or "").strip())
        and "非真人评分" in str(e1.get("review_type") or "")
        and "非真人评分" in str(e2.get("review_type") or "")
        and adjudication_complete
    )
    add(
        "blind_review_reproducible_and_adjudicated",
        repro_ok,
        "修法目标",
        {
            "missing": score_doc["missing"],
            "invalid": score_doc["invalid"],
            "disagreement_count": len(disputed),
            "score_disagreements": score_doc.get("score_disagreements"),
            "flag_disagreements": score_doc.get("flag_disagreements"),
            "disagreements": disputed,
            "adjudicated_all": adjudication_complete,
            "model_self_reports": [e1.get("model_self_report"), e2.get("model_self_report")],
            "packet_sha_ok": score_doc["packet_sha_ok"],
            "prompt_exists": score_doc["prompt_exists"],
        },
    )

    # 调用次数/耗时/费用记录（不设门槛）
    followup_meta_on = load(HERE / "work" / "followup" / "on" / "phase_meta.json") or {}
    followup_meta_off = load(HERE / "work" / "followup" / "off" / "phase_meta.json") or {}
    record = {
        "followup_on": followup_meta_on,
        "followup_off": followup_meta_off,
        "reuse_runs": [
            {
                "task": r["task"],
                "mode": r["mode"],
                "http_model_calls": r.get("http_model_calls"),
                "research_cost_lines": r.get("research_cost_lines"),
                "report_chars": r.get("report_chars"),
            }
            for r in reuse_runs
        ],
        "answers_total": len(rows),
    }
    (RESULTS / "cost_time_record.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    add(
        "call_time_cost_recorded_not_gated",
        len(rows) == 34 and bool(followup_meta_on) and bool(followup_meta_off) and len(reuse_runs) == 4,
        "记录",
        record,
    )

    total = len(checks)
    passed = sum(1 for c in checks if c["pass"])
    failed = [c["check"] for c in checks if not c["pass"]]
    verdict = "通过" if passed == total else "未通过"
    result = {
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "criteria_plan": "方案/Plan/06-后续机制修复/102-工作记忆效果对照验收-2026-12-19.md",
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "failed_checks": failed,
        "verdict": verdict,
        "checks": checks,
        "blind_summary": {
            "evaluator_1_scores": len(e1.get("scores") or []),
            "evaluator_2_scores": len(e2.get("scores") or []),
            "disagreements": len(disputed),
            "adjudication": adjudication.get("adjudications") if adjudication else None,
        },
    }
    (HERE / "verify_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({"total": total, "passed": passed, "failed": total - passed, "verdict": verdict, "failed_checks": failed}, ensure_ascii=False))
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
