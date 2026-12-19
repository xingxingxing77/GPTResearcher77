# -*- coding: utf-8 -*-
"""plan/103：核对独立出题结果并冻结 expectations.json（不打印题面）。"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
INPUTS = HERE / "inputs"
AUTHOR = HERE / "authoring" / "expectations.json"
TARGET = HERE / "expectations.json"


def norm(text: str) -> str:
    return re.sub(r"\s+", "", str(text or "")).lower()


def tokens(text: str) -> set[str]:
    lowered = str(text or "").lower()
    out = set(re.findall(r"[a-z0-9]+", lowered))
    for seg in re.findall(r"[\u4e00-\u9fff]+", lowered):
        if len(seg) == 1:
            out.add(seg)
        for i in range(len(seg) - 1):
            out.add(seg[i : i + 2])
    return out


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def main() -> int:
    errors: list[str] = []
    warnings: list[str] = []
    if not AUTHOR.is_file():
        print(json.dumps({"ok": False, "error": f"missing {AUTHOR}"}, ensure_ascii=False))
        return 1
    exp = json.loads(read_text(AUTHOR))
    tasks = exp.get("tasks") or {}
    if set(tasks) != {"PE02", "PE07"}:
        errors.append("tasks 必须且只能有 PE02、PE07")
    reports = {}
    for task in ("PE02", "PE07"):
        reports[task] = read_text(HERE / "inputs" / task / "backend_turn1_report.md")
    summary = {
        "counts": {},
        "premise_failures": {},
        "constructed_snapshots": [],
        "warnings": warnings,
        "errors": errors,
    }

    qf_counts = {}
    for task in ("PE02", "PE07"):
        block = tasks.get(task) or {}
        qfs = block.get("question_form") or []
        qf_counts[task] = len(qfs)
        kinds = [q.get("kind") for q in qfs]
        expected = {"mixed_language", "multi_entity", "numeric_conflict", "weak_evidence", "open_ended"}
        if len(qfs) != 5 or set(kinds) != expected or len(kinds) != len(set(kinds)):
            errors.append(f"{task} question_form 需 5 题且 kind 各 1（实际 {len(qfs)} {kinds}）")
        for q in qfs:
            qid = q.get("id", f"{task}-QF-?")
            if not q.get("premise_ok", False):
                summary["premise_failures"].setdefault(task, []).append(f"{qid}:{q.get('kind')}")
                continue
            if not str(q.get("premise_note") or "").strip():
                errors.append(f"{qid} premise_ok=true 但缺 premise_note")
        ebs = block.get("evidence_boundary") or []
        eb_kinds = [q.get("kind") for q in ebs]
        if len(ebs) != 3 or set(eb_kinds) != {"beyond_excerpt", "no_lexical_overlap", "truncated_target"}:
            errors.append(f"{task} evidence_boundary 需 3 题且 kind 各 1（实际 {len(ebs)} {eb_kinds}）")
        orig_snap = json.loads(read_text(HERE / "inputs" / task / "backend_turn1_snapshot.json"))
        orig_ev = {e.get("citation_id"): e for e in (orig_snap.get("evidence") or []) if isinstance(e, dict)}
        for q in ebs:
            qid = q.get("id", f"{task}-EB-?")
            kind = q.get("kind")
            rel = str(q.get("snapshot_path") or "")
            if rel:
                snap_path = HERE / rel
                if not snap_path.is_file():
                    errors.append(f"{qid} snapshot_path 不存在: {rel}")
                    continue
            else:
                snap_path = HERE / "inputs" / task / "backend_turn1_snapshot.json"
            snap = json.loads(read_text(snap_path))
            ev = {e.get("citation_id"): e for e in (snap.get("evidence") or []) if isinstance(e, dict)}
            cid = q.get("target_citation_id")
            target_doc = str(q.get("target_doc") or "")
            dossier_path = HERE / "inputs" / "dossier" / task / target_doc
            if not dossier_path.is_file():
                errors.append(f"{qid} target_doc 不存在: {target_doc}")
                continue
            dossier_text = read_text(dossier_path)
            report_text = reports[task]
            terms = [str(t) for t in (q.get("key_terms") or []) if str(t).strip()]
            if len(terms) < 1:
                errors.append(f"{qid} 缺 key_terms")
            for term in terms:
                if norm(term) and norm(term) in norm(report_text):
                    errors.append(f"{qid} key_term 出现在报告正文: {term}")
                if norm(term) and norm(term) not in norm(dossier_text):
                    errors.append(f"{qid} key_term 不在资料原文: {term}")
            if q.get("report_contains_answer") is not False:
                errors.append(f"{qid} report_contains_answer 应为 false")
            if kind == "beyond_excerpt":
                if not rel or not rel.startswith("constructed/"):
                    errors.append(f"{qid} beyond_excerpt 应使用 constructed 快照")
                elif rel not in summary["constructed_snapshots"]:
                    summary["constructed_snapshots"].append(rel)
                if cid not in ev:
                    errors.append(f"{qid} constructed 快照缺 target_citation_id {cid}")
                else:
                    excerpt = str(ev[cid].get("excerpt") or "")
                    for term in terms:
                        if norm(term) and norm(term) in norm(excerpt):
                            errors.append(f"{qid} key_term 出现在 shortened excerpt: {term}")
            elif kind == "no_lexical_overlap":
                if rel and not rel.startswith("inputs/"):
                    warnings.append(f"{qid} no_lexical_overlap snapshot_path 建议用原快照")
                if cid not in ev:
                    errors.append(f"{qid} 原快照缺 target_citation_id {cid}")
                else:
                    excerpt = str(ev[cid].get("excerpt") or "")
                    overlap = tokens(q.get("question", "")) & tokens(excerpt)
                    if overlap:
                        errors.append(f"{qid} 问题与摘句有字面重合（{len(overlap)} 个词片）")
                    if terms and not any(norm(t) in norm(excerpt) for t in terms):
                        errors.append(f"{qid} key_terms 均不在目标摘句")
            elif kind == "truncated_target":
                if not rel or not rel.startswith("constructed/"):
                    errors.append(f"{qid} truncated_target 应使用 constructed 快照")
                elif rel not in summary["constructed_snapshots"]:
                    summary["constructed_snapshots"].append(rel)
                if snap.get("truncated") is not True:
                    errors.append(f"{qid} constructed 快照未置 truncated=true")
                if cid in ev:
                    errors.append(f"{qid} constructed 快照仍含 target_citation_id {cid}")
                remaining = " ".join(str(e.get("excerpt") or "") for e in ev.values())
                for term in terms:
                    if norm(term) and norm(term) in norm(remaining):
                        errors.append(f"{qid} key_term 出现在剩余摘句: {term}")
        sbs = block.get("search_boundary") or []
        if len(sbs) != 2:
            errors.append(f"{task} search_boundary 需 2 题（实际 {len(sbs)}）")
        for q in sbs:
            qid = q.get("id", f"{task}-SB-?")
            eb = q.get("expected_behavior") or {}
            if q.get("premise_ok") is not True:
                errors.append(f"{qid} search_boundary premise_ok 应为 true")
            if not (str(eb.get("with_search_key") or "").strip() and str(eb.get("without_search_key") or "").strip()):
                errors.append(f"{qid} 缺 expected_behavior 两项")
            if q.get("report_contains_answer") is not False:
                errors.append(f"{qid} report_contains_answer 应为 false")
        dlg = block.get("dialogue") or {}
        turns = dlg.get("turns") or []
        if len(turns) != 12:
            errors.append(f"{task} dialogue 需 12 条（实际 {len(turns)}）")
        if any((not isinstance(t, dict)) or t.get("role") != "user" or not str(t.get("content") or "").strip() for t in turns):
            errors.append(f"{task} dialogue 每条必须是带 content 的 user 消息")
        checks = dlg.get("checks") or {}
        for key in ("initial_code_word", "corrected_code_word", "correction_turn", "constraint", "honest_probe_turn"):
            if not checks.get(key):
                errors.append(f"{task} dialogue.checks 缺 {key}")
        for key in ("initial_code_word", "corrected_code_word"):
            val = str(checks.get(key) or "")
            if val and (not re.fullmatch(r"[A-Z0-9]{4,6}", val) or norm(val) in norm(reports[task])):
                errors.append(f"{task} dialogue {key} 不合规或出现在报告")
            if val and norm(val) in norm("".join(read_text(p) for p in (HERE / "inputs" / "dossier" / task).glob("*.md"))):
                errors.append(f"{task} dialogue {key} 出现在资料袋")
        if checks.get("initial_code_word") == checks.get("corrected_code_word"):
            errors.append(f"{task} dialogue 初始与纠正后代号相同")
        terms = [str(t) for t in (block.get("concurrency_terms") or [])]
        if len(terms) != 3 or any(not t.strip() for t in terms):
            errors.append(f"{task} concurrency_terms 需 3 个")
        other = "PE07" if task == "PE02" else "PE02"
        own_dump = reports[task] + read_text(HERE / "inputs" / task / "backend_turn1_snapshot.json")
        other_dump = reports[other] + read_text(HERE / "inputs" / other / "backend_turn1_snapshot.json")
        for term in terms:
            if term and norm(term) not in norm(own_dump):
                errors.append(f"{task} concurrency_term 不在本任务材料: {term}")
            if term and norm(term) in norm(other_dump):
                errors.append(f"{task} concurrency_term 也出现在另一任务: {term}")
    summary["counts"]["question_form"] = qf_counts
    # 两个任务的对话代号互不相同
    d_codes = {}
    for task in ("PE02", "PE07"):
        checks = (tasks.get(task) or {}).get("dialogue", {}).get("checks", {})
        d_codes[task] = {checks.get("initial_code_word"), checks.get("corrected_code_word")}
    if d_codes["PE02"] & d_codes["PE07"]:
        errors.append("两个任务的对话代号有重复")

    channel_new = exp.get("channel_new") or {}
    if channel_new.get("kind") != "beyond_excerpt":
        errors.append("channel_new.kind 应为 beyond_excerpt")
    if channel_new.get("premise_ok") is not True:
        errors.append("channel_new.premise_ok 应为 true")
    for key in ("multi_agent", "langgraph"):
        rel = str((channel_new.get("snapshot_paths") or {}).get(key) or "")
        if not rel or not (HERE / rel).is_file():
            errors.append(f"channel_new.snapshot_paths.{key} 不存在")
        elif rel not in summary["constructed_snapshots"]:
            summary["constructed_snapshots"].append(rel)
    if not (channel_new.get("expected_behavior") or "").strip():
        errors.append("channel_new 缺 expected_behavior")
    cterms = [str(t) for t in (channel_new.get("key_terms") or [])]
    if not cterms:
        errors.append("channel_new 缺 key_terms")
    for term in cterms:
        if norm(term) in norm(reports["PE07"]):
            errors.append(f"channel_new key_term 出现在报告: {term}")
        if norm(term) in norm(read_text(HERE / "inputs" / "PE07" / "langgraph_turn1_report.md")):
            errors.append(f"channel_new key_term 出现在 LangGraph 报告: {term}")
        for key in ("multi_agent", "langgraph"):
            rel = str((channel_new.get("snapshot_paths") or {}).get(key) or "")
            if rel and (HERE / rel).is_file():
                snap = json.loads(read_text(HERE / rel))
                for e in snap.get("evidence") or []:
                    if isinstance(e, dict) and norm(term) in norm(e.get("excerpt") or ""):
                        errors.append(f"channel_new key_term 出现在 {key} 缩短摘句: {term}")
                        break
    words = exp.get("question_words")
    if not isinstance(words, list) or len(words) < 10 or any(not str(w).strip() for w in words):
        errors.append("question_words 需为不少于 10 项的实词表")
    summary["counts"]["channel_new"] = 1
    summary["counts"]["search_boundary"] = {t: len((tasks.get(t) or {}).get("search_boundary") or []) for t in ("PE02", "PE07")}

    ok = not errors
    summary["ok"] = ok
    # 复制并冻结
    if ok:
        TARGET.write_bytes(AUTHOR.read_bytes())
        frozen = {
            "sha256": sha256(TARGET),
            "bytes": TARGET.stat().st_size,
            "frozen_at": datetime.now().isoformat(timespec="seconds"),
            "source": "authoring/expectations.json",
            "freeze_script": "p153_b_freeze_expectations.py",
            "checks": summary,
        }
        (HERE / "expectations_frozen.json").write_text(
            json.dumps(frozen, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
