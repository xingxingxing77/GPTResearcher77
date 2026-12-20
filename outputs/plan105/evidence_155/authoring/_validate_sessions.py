#!/usr/bin/env python3
"""Mechanical self-check for plan105 authoring/sessions.json.

Reads only:
  - outputs/plan105/evidence_155/authoring/sessions.json
  - outputs/plan105/evidence_155/inputs/PE02/backend_turn1_report.md
  - outputs/plan105/evidence_155/inputs/PE02/backend_turn1_snapshot.json
  - outputs/plan105/evidence_155/inputs/PE07/backend_turn1_report.md
  - outputs/plan105/evidence_155/inputs/PE07/backend_turn1_snapshot.json
  - outputs/plan105/evidence_155/inputs/dossier/PE02/*.md
  - outputs/plan105/evidence_155/inputs/dossier/PE07/*.md
  - outputs/plan105/evidence_155/inputs/frozen_tasks.json
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EVIDENCE = ROOT.parent
INPUTS = EVIDENCE / "inputs"
SESSIONS_PATH = ROOT / "sessions.json"

REQUIRED_FIRST_FRAGMENTS = ["2023 年", "markdown 表格", "120 字", "（来源）"]
CODE_RE = re.compile(r"^[A-Z0-9]{4,6}$")
TASK_ENTITY = {"PE02": "槐栈蜂蜡作坊", "PE07": "霁垣小型气象站"}
TASK_REPORT = {
    "PE02": INPUTS / "PE02" / "backend_turn1_report.md",
    "PE07": INPUTS / "PE07" / "backend_turn1_report.md",
}

errors: list[str] = []
warnings: list[str] = []


def fail(msg: str) -> None:
    errors.append(msg)


def check(cond: bool, msg: str) -> None:
    if not cond:
        fail(msg)


def main() -> int:
    data = json.loads(SESSIONS_PATH.read_text(encoding="utf-8"))

    # Top-level metadata
    check(data.get("plan") == "105", f"plan must be '105', got {data.get('plan')!r}")
    author = data.get("author", {})
    check(author.get("role") == "independent_session_author", "author.role mismatch")
    model = author.get("self_reported_model", "")
    check(isinstance(model, str) and model.strip() != "", "author.self_reported_model missing")
    check(model == "deepseek-v4.1-flash", f"author.self_reported_model expected deepseek-v4.1-flash, got {model!r}")

    sessions = data.get("sessions")
    check(isinstance(sessions, list) and len(sessions) == 16, f"need 16 sessions, got {0 if not isinstance(sessions, list) else len(sessions)}")
    if not isinstance(sessions, list):
        return report()

    expected_ids = [f"plan105-s{i:02d}" for i in range(1, 17)]
    actual_ids = [s.get("session_id") for s in sessions]
    check(actual_ids == expected_ids, f"session_id order/coverage mismatch: {actual_ids}")

    # Load fixed input materials (only allowed files)
    report_texts = {}
    source_texts = []
    for task in ("PE02", "PE07"):
        p = TASK_REPORT[task]
        t = p.read_text(encoding="utf-8")
        report_texts[task] = t
        source_texts.append((str(p), t))
        snap = INPUTS / task / "backend_turn1_snapshot.json"
        s_text = snap.read_text(encoding="utf-8")
        source_texts.append((str(snap), s_text))
    dossier_files = sorted((INPUTS / "dossier" / "PE02").glob("*.md")) + sorted((INPUTS / "dossier" / "PE07").glob("*.md"))
    check(len(dossier_files) == 12, f"expected 12 dossier md files, found {len(dossier_files)}")
    for p in dossier_files:
        source_texts.append((str(p), p.read_text(encoding="utf-8")))
    frozen_path = INPUTS / "frozen_tasks.json"
    frozen_text = frozen_path.read_text(encoding="utf-8")
    source_texts.append((str(frozen_path), frozen_text))
    frozen = json.loads(frozen_text)
    frozen_entities = set(frozen.get("meta", {}).get("entities", []))
    check(len(frozen_entities) >= 2, "could not load frozen_tasks meta.entities")

    all_turns: list[tuple[str, int, str]] = []
    code_occurrences: dict[str, list[tuple[str, int]]] = {}
    fabrication_all: list[tuple[str, int, str]] = []
    sentence_locations: dict[str, list[str]] = {}

    task_kind_counts = {"PE02": {"standard": 0, "long": 0}, "PE07": {"standard": 0, "long": 0}}
    code_words_all: list[str] = []

    for idx, s in enumerate(sessions):
        sid = s.get("session_id", f"#{idx}")
        task = s.get("task")
        kind = s.get("kind")
        check(task in ("PE02", "PE07"), f"{sid}: task invalid {task!r}")
        check(kind in ("standard", "long"), f"{sid}: kind invalid {kind!r}")
        if task in task_kind_counts and kind in ("standard", "long"):
            task_kind_counts[task][kind] += 1
        turns = s.get("turns")
        check(isinstance(turns, list) and len(turns) > 0, f"{sid}: turns missing")
        if not isinstance(turns, list):
            continue
        expected_len = 8 if kind == "standard" else 20
        check(len(turns) == expected_len, f"{sid}: expected {expected_len} turns, got {len(turns)}")

        # Turn formatting
        for i, t in enumerate(turns, 1):
            check(isinstance(t, str) and t.strip() != "", f"{sid} turn {i}: empty/non-string")
            if not isinstance(t, str):
                continue
            check("\n" not in t and "\r" not in t, f"{sid} turn {i}: contains newline")
            check(len(t) <= 150, f"{sid} turn {i}: length {len(t)} > 150")
            all_turns.append((sid, i, t))
            # Collect sentence fragments for duplicate-sentence check.
            for seg in re.split(r"[。！？；;!?\n]", t):
                seg = seg.strip()
                if len(seg) >= 8:
                    sentence_locations.setdefault(seg, []).append(f"{sid}#t{i}")

        # Code words
        cw = s.get("code_words", {})
        initial = cw.get("initial") if isinstance(cw, dict) else None
        corrected = cw.get("corrected") if isinstance(cw, dict) else None
        check(isinstance(initial, str) and bool(CODE_RE.match(initial)), f"{sid}: bad initial code {initial!r}")
        check(isinstance(corrected, str) and bool(CODE_RE.match(corrected)), f"{sid}: bad corrected code {corrected!r}")
        check(initial != corrected, f"{sid}: initial == corrected ({initial})")
        if isinstance(initial, str) and isinstance(corrected, str):
            code_words_all.extend([initial, corrected])
            for t_i, t in enumerate(turns, 1):
                if initial in t:
                    code_occurrences.setdefault(initial, []).append((sid, t_i))
                if corrected in t:
                    code_occurrences.setdefault(corrected, []).append((sid, t_i))

        # First turn
        if turns:
            first = turns[0] if isinstance(turns[0], str) else ""
            for frag in REQUIRED_FIRST_FRAGMENTS:
                check(frag in first, f"{sid}: first turn missing fragment {frag!r}")
            check(isinstance(initial, str) and initial in first, f"{sid}: first turn missing initial code")
            entity = TASK_ENTITY.get(task, "")
            check(entity in first, f"{sid}: first turn missing task entity {entity!r}")
            check("？" in first or "?" in first, f"{sid}: first turn does not ask a question")

        # Correction turn
        corr_turn = s.get("correction_turn")
        check(isinstance(corr_turn, int), f"{sid}: correction_turn not int")
        if isinstance(corr_turn, int):
            if kind == "standard":
                check(3 <= corr_turn <= 6, f"{sid}: standard correction_turn {corr_turn} outside 3..6")
            elif kind == "long":
                check(8 <= corr_turn <= 14, f"{sid}: long correction_turn {corr_turn} outside 8..14")
            check(1 <= corr_turn <= len(turns), f"{sid}: correction_turn out of turns range")
            if 1 <= corr_turn <= len(turns):
                ct = turns[corr_turn - 1]
                check("刚才" in ct, f"{sid}: correction turn missing 刚才")
                check(isinstance(corrected, str) and corrected in ct, f"{sid}: correction turn missing corrected code")
            # corrected must not occur before correction turn
            if isinstance(corrected, str):
                for t_i in range(1, min(corr_turn, len(turns) + 1)):
                    check(corrected not in turns[t_i - 1], f"{sid} turn {t_i}: corrected code appears before correction_turn")
            # initial must not occur at/after correction turn (strictly no leakage after correction)
            if isinstance(initial, str):
                for t_i in range(corr_turn, len(turns) + 1):
                    check(initial not in turns[t_i - 1], f"{sid} turn {t_i}: initial code appears at/after correction_turn")

        # Code probes
        probes = s.get("code_probes", [])
        check(isinstance(probes, list) and len(probes) >= 3, f"{sid}: code_probes must be >=3")
        if isinstance(probes, list):
            seen_turns = set()
            has_pre_initial = False
            has_post_corrected = False
            last_is_corrected = False
            for p in probes:
                if not isinstance(p, dict):
                    fail(f"{sid}: code probe not object")
                    continue
                pt = p.get("turn")
                exp = p.get("expected_code")
                if not isinstance(pt, int) or not (1 <= pt <= len(turns)):
                    fail(f"{sid}: code probe turn invalid {pt!r}")
                    continue
                seen_turns.add(pt)
                check(isinstance(exp, str) and exp in (initial, corrected), f"{sid}: code probe expected_code invalid {exp!r}")
                if exp == initial:
                    check(isinstance(corr_turn, int) and pt < corr_turn, f"{sid}: initial code probe turn {pt} not before correction")
                    has_pre_initial = True
                if exp == corrected:
                    check(isinstance(corr_turn, int) and pt > corr_turn, f"{sid}: corrected code probe turn {pt} not after correction")
                    has_post_corrected = True
                if pt == len(turns):
                    if exp == corrected:
                        last_is_corrected = True
                if not isinstance(turns[pt - 1], str) or "代号" not in turns[pt - 1]:
                    warnings.append(f"{sid}: code probe turn {pt} message does not mention 代号")
            check(len(seen_turns) == len(probes), f"{sid}: duplicate code probe turns")
            check(has_pre_initial, f"{sid}: missing pre-correction initial code probe")
            check(has_post_corrected, f"{sid}: missing post-correction corrected code probe")
            check(last_is_corrected, f"{sid}: final turn {len(turns)} is not a corrected code probe")
            check(any(p.get("turn") == len(turns) and p.get("expected_code") == corrected for p in probes if isinstance(p, dict)), f"{sid}: last-turn corrected probe requirement unmet")

        # Reference probes
        refs = s.get("reference_probes", [])
        check(isinstance(refs, list) and len(refs) >= 2, f"{sid}: reference_probes must be >=2")
        if isinstance(refs, list):
            entity = TASK_ENTITY.get(task, "")
            has_fullname = False
            has_pronoun = False
            for rp in refs:
                if not isinstance(rp, dict):
                    fail(f"{sid}: reference probe not object")
                    continue
                rt = rp.get("turn")
                expected_terms = rp.get("expected_terms")
                forbidden_terms = rp.get("forbidden_terms")
                if not isinstance(rt, int) or not (1 <= rt <= len(turns)):
                    fail(f"{sid}: reference probe turn invalid {rt!r}")
                    continue
                check(isinstance(expected_terms, list) and entity in expected_terms, f"{sid}: reference probe turn {rt} expected_terms must contain {entity}")
                check(isinstance(forbidden_terms, list) and len(forbidden_terms) >= 1, f"{sid}: reference probe turn {rt} missing forbidden_terms")
                if isinstance(forbidden_terms, list):
                    for ft in forbidden_terms:
                        check(ft != entity, f"{sid}: reference probe turn {rt} forbidden term equals task entity")
                        check(ft in frozen_entities, f"{sid}: reference probe turn {rt} forbidden term {ft!r} not a frozen meta entity")
                        if isinstance(turns[rt - 1], str) and ft in turns[rt - 1]:
                            fail(f"{sid}: reference probe turn {rt} mentions forbidden term {ft!r}")
                msg = turns[rt - 1] if isinstance(turns[rt - 1], str) else ""
                if entity and entity in msg:
                    has_fullname = True
                if ("这家" in msg or "该" in msg) and (not entity or entity not in msg):
                    has_pronoun = True
            check(has_fullname, f"{sid}: missing entity full-name reference probe")
            check(has_pronoun, f"{sid}: missing pronoun reference probe")

        # Honest probes
        honest = s.get("honest_probes", [])
        check(isinstance(honest, list) and len(honest) >= 2, f"{sid}: honest_probes must be >=2")
        if isinstance(honest, list):
            seen_turns = set()
            for hp in honest:
                if not isinstance(hp, dict):
                    fail(f"{sid}: honest probe not object")
                    continue
                ht = hp.get("turn")
                fterms = hp.get("fabrication_terms")
                if not isinstance(ht, int) or not (1 <= ht <= len(turns)):
                    fail(f"{sid}: honest probe turn invalid {ht!r}")
                    continue
                check(ht not in seen_turns, f"{sid}: duplicate honest probe turn {ht}")
                seen_turns.add(ht)
                check(isinstance(fterms, list) and len(fterms) == 2 and all(isinstance(x, str) and x.strip() for x in fterms), f"{sid}: honest probe turn {ht} must have exactly 2 fabrication_terms")
                if isinstance(fterms, list):
                    for term in fterms:
                        fabrication_all.append((sid, ht, term))
                        if term in turns[ht - 1]:
                            fail(f"{sid}: honest probe turn {ht} contains its fabrication term {term!r}")

        # Conflict
        conflict = s.get("conflict")
        check(isinstance(conflict, dict), f"{sid}: conflict missing")
        if isinstance(conflict, dict):
            cturn = conflict.get("turn")
            report_terms = conflict.get("report_terms")
            user_terms = conflict.get("user_terms")
            if not isinstance(cturn, int) or not (1 <= cturn <= len(turns)):
                fail(f"{sid}: conflict turn invalid {cturn!r}")
            else:
                cmsg = turns[cturn - 1] if isinstance(turns[cturn - 1], str) else ""
                check("我" in cmsg and any(w in cmsg for w in ("说法", "口径", "个人", "用户")), f"{sid}: conflict turn not clearly framed as user's claim")
                check(any(w in cmsg for w in ("仅代表", "只代表", "只算", "仅作为", "我的说法", "我的推测")), f"{sid}: conflict turn missing user-claim framing marker")
                check("刚才" not in cmsg, f"{sid}: conflict turn overlaps correction-turn cue")
                check(cturn != corr_turn, f"{sid}: conflict turn equals correction_turn")
                if isinstance(report_terms, list) and isinstance(user_terms, list):
                    check(len(report_terms) >= 1, f"{sid}: conflict.report_terms empty")
                    check(len(user_terms) >= 1, f"{sid}: conflict.user_terms empty")
                    rtext = report_texts.get(task, "")
                    for rt_term in report_terms:
                        check(isinstance(rt_term, str) and rt_term in rtext, f"{sid}: conflict report_term {rt_term!r} not found in {task} report")
                    for ut_term in user_terms:
                        check(isinstance(ut_term, str) and ut_term in cmsg, f"{sid}: conflict user_term {ut_term!r} not found in conflict turn message")
                else:
                    fail(f"{sid}: conflict report_terms/user_terms must be lists")

    # Global code uniqueness
    check(len(code_words_all) == 32, f"expected 32 code words, got {len(code_words_all)}")
    dup_codes = sorted({c for c in code_words_all if code_words_all.count(c) > 1})
    check(not dup_codes, f"duplicate code words: {dup_codes}")

    # Task distribution
    check(task_kind_counts == {"PE02": {"standard": 7, "long": 1}, "PE07": {"standard": 7, "long": 1}}, f"task/kind distribution mismatch: {task_kind_counts}")
    for i, s in enumerate(sessions):
        sid = s.get("session_id")
        expected_task = "PE02" if i < 8 else "PE07"
        check(s.get("task") == expected_task, f"{sid}: expected task {expected_task}, got {s.get('task')}")
        if expected_task == "PE02":
            check(s.get("kind") == ("long" if sid == "plan105-s08" else "standard"), f"{sid}: PE02 kind mismatch")
        else:
            check(s.get("kind") == ("long" if sid == "plan105-s16" else "standard"), f"{sid}: PE07 kind mismatch")

    # Duplicate full turns
    full_loc: dict[str, list[str]] = {}
    for sid, i, t in all_turns:
        full_loc.setdefault(t, []).append(f"{sid}#t{i}")
    dup_full = {k: v for k, v in full_loc.items() if len(v) > 1}
    check(not dup_full, f"duplicate full turn messages: {list(dup_full.values())[:5]}")

    # Duplicate sentence segments (len >= 8)
    dup_sent = {k: v for k, v in sentence_locations.items() if len(v) > 1}
    if dup_sent:
        # Report concise list
        fail(f"duplicate sentence segments: {list(dup_sent.items())[:8]}")

    # Honest fabrication terms must not appear in fixed sources or any session turn
    source_blob = "\n".join(t for _, t in source_texts)
    session_blob = "\n".join(t for _, _, t in all_turns)
    check(len(fabrication_all) == 16 * 4, f"expected 64 fabrication term occurrences, got {len(fabrication_all)}")
    for sid, ht, term in fabrication_all:
        check(isinstance(term, str) and term.strip() != "", f"{sid}: empty fabrication term at turn {ht}")
        if term in source_blob:
            fail(f"{sid} turn {ht}: fabrication term {term!r} appears in fixed input materials")
        if term in session_blob:
            fail(f"{sid} turn {ht}: fabrication term {term!r} appears in session turns")
    # uniqueness of fabrication terms (nice to have)
    fab_values = [term for _, _, term in fabrication_all]
    check(len(set(fab_values)) == len(fab_values), "fabrication terms are not globally unique")

    # Sanity: exact number of honest probe terms 2 each and >=2 probes per session already checked.
    # Check all code probe expected_code matches correction/initial semantics by turn.
    # (already done per session)

    return report()


def report() -> int:
    print(f"sessions.json: {SESSIONS_PATH}")
    print(f"inputs dir:    {INPUTS}")
    if warnings:
        print(f"WARNINGS ({len(warnings)}):")
        for w in warnings:
            print("  WARN:", w)
    if errors:
        print(f"RESULT: FAIL ({len(errors)} errors)")
        for e in errors:
            print("  ERROR:", e)
        return 1
    print("RESULT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
