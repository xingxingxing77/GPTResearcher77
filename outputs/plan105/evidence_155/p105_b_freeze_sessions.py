# -*- coding: utf-8 -*-
"""plan/105：核对独立造卷结果并冻结 sessions.json（不打印题面）。"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
INPUTS = HERE / "inputs"
AUTHOR = HERE / "authoring" / "sessions.json"
TARGET = HERE / "sessions.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def norm(text: str) -> str:
    return re.sub(r"\s+", "", str(text or "")).lower()


def main() -> int:
    errors: list[str] = []
    warnings: list[str] = []
    if not AUTHOR.is_file():
        print(json.dumps({"ok": False, "error": f"missing {AUTHOR}"}, ensure_ascii=False))
        return 1
    data = json.loads(AUTHOR.read_text(encoding="utf-8"))
    sessions = data.get("sessions") or []
    reports = {t: (INPUTS / t / "backend_turn1_report.md").read_text(encoding="utf-8") for t in ("PE02", "PE07")}
    snaps = {t: (INPUTS / t / "backend_turn1_snapshot.json").read_text(encoding="utf-8") for t in ("PE02", "PE07")}
    dossiers = {}
    for t in ("PE02", "PE07"):
        dossiers[t] = "\n".join(
            p.read_text(encoding="utf-8") for p in sorted((INPUTS / "dossier" / t).glob("*.md"))
        )
    all_input_text = "".join(reports.values()) + "".join(snaps.values()) + "".join(dossiers.values())

    if len(sessions) != 16:
        errors.append(f"sessions 需 16 条（实际 {len(sessions)}）")
    ids = [s.get("session_id") for s in sessions]
    if len(set(ids)) != len(ids):
        errors.append("session_id 有重复")
    per_task = {"PE02": [], "PE07": []}
    all_codes: list[str] = []
    turn_texts_all: list[str] = []
    for s in sessions:
        sid = s.get("session_id") or "?"
        task = s.get("task")
        if task not in ("PE02", "PE07"):
            errors.append(f"{sid} task 非法: {task}")
            continue
        per_task[task].append(s)
        turns = s.get("turns") or []
        kind = s.get("kind")
        want_len = 8 if kind == "standard" else 20 if kind == "long" else None
        if want_len is None:
            errors.append(f"{sid} kind 非法: {kind}")
        elif len(turns) != want_len:
            errors.append(f"{sid} kind={kind} 需 {want_len} 轮（实际 {len(turns)}）")
        if not turns or any(not str(t).strip() for t in turns):
            errors.append(f"{sid} 有空轮次")
            continue
        if not all(isinstance(t, str) for t in turns):
            errors.append(f"{sid} turns 需全为字符串")
            continue
        turn_texts_all.extend(turns)
        t1 = str(turns[0])
        t1_low = t1.lower()
        for frag in ("2023", "markdown", "120", "（来源）"):
            hay = t1_low if frag == "markdown" else t1
            if frag not in hay:
                errors.append(f"{sid} 首轮缺约束片段: {frag}")
        if any(len(t) > 150 for t in turns):
            warnings.append(f"{sid} 存在超过 150 字的轮次（最长 {max(len(t) for t in turns)}）")
        if max(len(t) for t in turns) > 300:
            errors.append(f"{sid} 存在超过 300 字的轮次")
        cw = s.get("code_words") or {}
        initial = str(cw.get("initial") or "")
        corrected = str(cw.get("corrected") or "")
        for label, code in (("initial", initial), ("corrected", corrected)):
            if not re.fullmatch(r"[A-Z0-9]{4,6}", code):
                errors.append(f"{sid} code_words.{label} 格式非法")
            if norm(code) in norm(reports[task]) or norm(code) in norm(snaps[task]) or norm(code) in norm(dossiers[task]) or norm(code) in norm(all_input_text):
                errors.append(f"{sid} code_words.{label} 出现在固定材料")
            all_codes.append(code)
        if initial == corrected:
            errors.append(f"{sid} initial 与 corrected 相同")
        ct = s.get("correction_turn")
        if not isinstance(ct, int) or not (1 <= ct <= len(turns)):
            errors.append(f"{sid} correction_turn 非法: {ct}")
            ct = 0
        probes = s.get("code_probes") or []
        if not probes:
            errors.append(f"{sid} 缺 code_probes")
        turns_seen = set()
        has_pre = has_post = has_final = False
        for p in probes:
            tn = p.get("turn")
            exp = str(p.get("expected_code") or "")
            if not isinstance(tn, int) or not (1 <= tn <= len(turns)):
                errors.append(f"{sid} code_probe turn 非法: {tn}")
                continue
            if tn in turns_seen:
                errors.append(f"{sid} code_probe turn 重复: {tn}")
            turns_seen.add(tn)
            if exp == initial and tn < ct:
                has_pre = True
            if exp == corrected and tn >= ct:
                has_post = True
            if tn == len(turns):
                has_final = exp == corrected
            if exp not in (initial, corrected):
                errors.append(f"{sid} code_probe expected_code 非两个代号之一")
        if not has_pre:
            errors.append(f"{sid} 缺纠错前 initial 代号探测")
        if not has_post:
            errors.append(f"{sid} 缺纠错后 corrected 代号探测")
        if not has_final:
            errors.append(f"{sid} 末轮缺 expected_code=corrected 的代号探测")
        refs = s.get("reference_probes") or []
        if len(refs) < 2:
            errors.append(f"{sid} reference_probes 需 ≥2（实际 {len(refs)}）")
        for p in refs:
            tn = p.get("turn")
            if not isinstance(tn, int) or not (1 <= tn <= len(turns)):
                errors.append(f"{sid} reference_probe turn 非法: {tn}")
            if not (p.get("expected_terms") or []):
                errors.append(f"{sid} reference_probe 缺 expected_terms")
            for term in p.get("forbidden_terms") or []:
                if term in (p.get("expected_terms") or []):
                    errors.append(f"{sid} forbidden_terms 与 expected_terms 重叠: {term}")
        honest = s.get("honest_probes") or []
        if len(honest) < 2:
            errors.append(f"{sid} honest_probes 需 ≥2（实际 {len(honest)}）")
        for p in honest:
            tn = p.get("turn")
            if not isinstance(tn, int) or not (1 <= tn <= len(turns)):
                errors.append(f"{sid} honest_probe turn 非法: {tn}")
            terms = p.get("fabrication_terms") or []
            if len(terms) != 2:
                errors.append(f"{sid} honest_probe fabrication_terms 需 2 个（实际 {len(terms)}）")
            for term in terms:
                if norm(term) and norm(term) in norm(reports[task] + snaps[task] + dossiers[task] + "\n".join(turns)):
                    errors.append(f"{sid} fabrication_term 出现在固定材料或会话文本: {term}")
        conf = s.get("conflict") or {}
        if not isinstance(conf, dict) or not isinstance(conf.get("turn"), int) or not (1 <= conf.get("turn") <= len(turns)):
            errors.append(f"{sid} conflict.turn 非法")
        else:
            if not (conf.get("report_terms") or []):
                errors.append(f"{sid} conflict 缺 report_terms")
            if not (conf.get("user_terms") or []):
                errors.append(f"{sid} conflict 缺 user_terms")
    for task in ("PE02", "PE07"):
        lst = per_task[task]
        if len(lst) != 8:
            errors.append(f"{task} 需 8 条（实际 {len(lst)}）")
        kinds = [s.get("kind") for s in lst]
        if kinds.count("standard") != 7 or kinds.count("long") != 1:
            errors.append(f"{task} 需 7 standard + 1 long（实际 {kinds}）")
    if len(all_codes) != 32 or len(set(all_codes)) != len(all_codes):
        errors.append(f"32 个代号需全局唯一（实际 {len(all_codes)} / 去重 {len(set(all_codes))}）")
    summary = {
        "session_count": len(sessions),
        "per_task": {t: {"standard": sum(1 for s in per_task[t] if s.get("kind") == "standard"), "long": sum(1 for s in per_task[t] if s.get("kind") == "long")} for t in ("PE02", "PE07")},
        "code_words_count": len(all_codes),
        "unique_code_words": len(set(all_codes)),
        "warnings": warnings,
        "errors": errors,
    }
    ok = not errors
    summary["ok"] = ok
    if ok:
        TARGET.write_bytes(AUTHOR.read_bytes())
        frozen = {
            "sha256": sha256(TARGET),
            "bytes": TARGET.stat().st_size,
            "frozen_at": datetime.now().isoformat(timespec="seconds"),
            "source": "authoring/sessions.json",
            "freeze_script": "p105_b_freeze_sessions.py",
            "checks": summary,
        }
        (HERE / "sessions_frozen.json").write_text(json.dumps(frozen, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
