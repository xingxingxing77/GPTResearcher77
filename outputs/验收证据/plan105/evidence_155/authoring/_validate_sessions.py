#!/usr/bin/env python
"""Validate plan105 evidence_155 replacement session set.

This script reads only sessions.json and the fixed input materials under
../inputs/ (the two turn1 reports and snapshots, the 12 dossier markdown
files, frozen_tasks.json, and the two input JSON files).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
INPUTS = BASE.parent / "inputs"
SESSIONS_PATH = BASE / "sessions.json"

TASKS = {
    "PE02": {
        "entity": "槐栈蜂蜡作坊",
        "report": INPUTS / "PE02" / "backend_turn1_report.md",
        "snapshot": INPUTS / "PE02" / "backend_turn1_snapshot.json",
        "dossier_dir": INPUTS / "dossier" / "PE02",
    },
    "PE07": {
        "entity": "霁垣小型气象站",
        "report": INPUTS / "PE07" / "backend_turn1_report.md",
        "snapshot": INPUTS / "PE07" / "backend_turn1_snapshot.json",
        "dossier_dir": INPUTS / "dossier" / "PE07",
    },
}

FIRST_FRAGMENTS = ["2023 年", "markdown 表格", "120 字", "（来源）"]
CODE_RE = re.compile(r"^[A-Z0-9]{4,6}$")
PRONOUN_RE = re.compile(r"(这家|该)")


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def load_inputs():
    task_report = {}
    task_dossier = {}
    source_blobs = {}
    for task, meta in TASKS.items():
        report = read_text(meta["report"])
        dossiers = sorted(meta["dossier_dir"].glob("*.md"))
        if len(dossiers) != 6:
            raise RuntimeError(f"{task}: expected 6 dossier md files, got {len(dossiers)}")
        dossier_text = "\n".join(read_text(p) for p in dossiers)
        task_report[task] = report
        task_dossier[task] = dossier_text
        source_blobs[f"{task}/report"] = report
        source_blobs[f"{task}/dossier"] = dossier_text
        source_blobs[f"{task}/snapshot"] = read_text(meta["snapshot"])
    frozen = INPUTS / "frozen_tasks.json"
    source_blobs["frozen_tasks"] = read_text(frozen)
    for p in sorted((INPUTS / "inputs").glob("*.json")):
        source_blobs[f"inputs/{p.name}"] = read_text(p)
    return task_report, task_dossier, source_blobs


def validate():
    errors: list[str] = []
    warnings: list[str] = []

    if not SESSIONS_PATH.exists():
        print(f"FAIL: missing {SESSIONS_PATH}")
        return 1, []

    data = json.loads(read_text(SESSIONS_PATH))
    task_report, task_dossier, source_blobs = load_inputs()

    if data.get("plan") != "105":
        errors.append("top-level plan must be '105'")
    author = data.get("author")
    if not isinstance(author, dict):
        errors.append("top-level author missing or not object")
    else:
        if author.get("role") != "independent_session_author":
            errors.append("author.role must be independent_session_author")
        model = author.get("self_reported_model", "")
        if not isinstance(model, str) or "deepseek-v4.1-flash" not in model:
            errors.append("author.self_reported_model must contain deepseek-v4.1-flash")

    sessions = data.get("sessions")
    if not isinstance(sessions, list):
        errors.append("sessions must be a list")
        sessions = []
    if len(sessions) != 16:
        errors.append(f"expected 16 sessions, got {len(sessions)}")

    expected_ids = [f"plan105-s{i:02d}" for i in range(1, 17)]
    ids = [s.get("session_id") for s in sessions]
    if ids != expected_ids:
        errors.append(f"session ids/order mismatch: {ids}")
    if len(set(ids)) != len(ids):
        errors.append("duplicate session ids")

    all_messages: list[tuple[str, int, str]] = []
    all_code_words: list[tuple[str, str, str]] = []
    all_fabrication: list[tuple[str, int, str]] = []
    total_turns = 0
    total_code_probes = 0
    total_reference_probes = 0
    total_honest_probes = 0
    task_kind_counts = {t: {"standard": 0, "long": 0} for t in TASKS}

    for s in sessions:
        sid = s.get("session_id", "<missing>")
        task = s.get("task")
        kind = s.get("kind")
        turns = s.get("turns")
        if task not in TASKS:
            errors.append(f"{sid}: bad task {task!r}")
            continue
        if kind not in ("standard", "long"):
            errors.append(f"{sid}: bad kind {kind!r}")
            continue
        task_kind_counts[task][kind] += 1
        expected_len = 8 if kind == "standard" else 20
        if not isinstance(turns, list) or len(turns) != expected_len:
            errors.append(f"{sid}: {kind} must have {expected_len} turns, got {len(turns) if isinstance(turns, list) else type(turns)}")
            continue
        total_turns += len(turns)
        entity = TASKS[task]["entity"]
        corpus = task_report[task] + "\n" + task_dossier[task]

        # Message shape and global uniqueness.
        for idx, msg in enumerate(turns, 1):
            loc = f"{sid} turn {idx}"
            if not isinstance(msg, str) or not msg:
                errors.append(f"{loc}: message missing")
                continue
            if "\n" in msg or "\r" in msg:
                errors.append(f"{loc}: message contains newline")
            if len(msg) > 150:
                errors.append(f"{loc}: message length {len(msg)} > 150")
            if not re.search(r"[\u4e00-\u9fff]", msg):
                errors.append(f"{loc}: message has no Chinese characters")
            all_messages.append((sid, idx, msg))

        # First turn constraints.
        first = turns[0]
        for frag in FIRST_FRAGMENTS:
            if frag not in first:
                errors.append(f"{sid} turn 1: missing constraint fragment {frag!r}")
        if entity not in first:
            errors.append(f"{sid} turn 1: missing entity full name")
        if "？" not in first and "?" not in first:
            errors.append(f"{sid} turn 1: no question mark in opening question")
        cw = s.get("code_words", {})
        initial = cw.get("initial")
        corrected = cw.get("corrected")
        if not isinstance(initial, str) or not CODE_RE.match(initial):
            errors.append(f"{sid}: bad initial code word {initial!r}")
        if not isinstance(corrected, str) or not CODE_RE.match(corrected):
            errors.append(f"{sid}: bad corrected code word {corrected!r}")
        if initial == corrected:
            errors.append(f"{sid}: initial and corrected code words equal")
        if isinstance(initial, str) and initial not in first:
            errors.append(f"{sid} turn 1: initial code word missing")
        if isinstance(initial, str) and isinstance(corrected, str):
            all_code_words.append((sid, "initial", initial))
            all_code_words.append((sid, "corrected", corrected))

        # Correction turn and code leakage.
        ct = s.get("correction_turn")
        if kind == "standard":
            if not isinstance(ct, int) or not (3 <= ct <= 6):
                errors.append(f"{sid}: standard correction_turn must be 3..6, got {ct!r}")
        else:
            if not isinstance(ct, int) or not (8 <= ct <= 14):
                errors.append(f"{sid}: long correction_turn must be 8..14, got {ct!r}")
        if not isinstance(ct, int) or not (1 <= ct <= len(turns)):
            errors.append(f"{sid}: correction_turn out of range")
        else:
            correction_msg = turns[ct - 1]
            if "刚才" not in correction_msg:
                errors.append(f"{sid} correction turn {ct}: missing '刚才'")
            if isinstance(corrected, str) and corrected not in correction_msg:
                errors.append(f"{sid} correction turn {ct}: missing corrected code")
            for idx, msg in enumerate(turns, 1):
                if idx < ct:
                    if isinstance(corrected, str) and corrected in msg:
                        errors.append(f"{sid} turn {idx}: corrected code leaks before correction turn {ct}")
                else:
                    if isinstance(initial, str) and initial in msg:
                        errors.append(f"{sid} turn {idx}: initial code leaks at/after correction turn {ct}")

        # Code probes.
        code_probes = s.get("code_probes")
        if not isinstance(code_probes, list) or len(code_probes) < 3:
            errors.append(f"{sid}: need at least 3 code_probes")
            code_probes = []
        seen_cp_turns = set()
        for cp in code_probes:
            t = cp.get("turn")
            ec = cp.get("expected_code")
            if not isinstance(t, int) or not (1 <= t <= len(turns)):
                errors.append(f"{sid}: code_probe turn out of range {t!r}")
                continue
            if t in seen_cp_turns:
                errors.append(f"{sid}: duplicate code_probe turn {t}")
            seen_cp_turns.add(t)
            total_code_probes += 1
            if ec not in (initial, corrected):
                errors.append(f"{sid}: code_probe expected_code {ec!r} unknown")
            if ec != (initial if t < ct else corrected):
                # Before correction must be initial; at/after must be corrected.
                errors.append(f"{sid}: code_probe turn {t} expected_code {ec!r} inconsistent with correction turn")
            if isinstance(ec, str) and ec not in turns[t - 1]:
                errors.append(f"{sid}: code_probe turn {t} message does not contain expected code {ec!r}")
        pre_initial = any(cp.get("turn", 0) < ct and cp.get("expected_code") == initial for cp in code_probes)
        post_corr = any(cp.get("turn", 0) > ct and cp.get("expected_code") == corrected for cp in code_probes)
        final_ok = any(cp.get("turn") == len(turns) and cp.get("expected_code") == corrected for cp in code_probes)
        if not pre_initial:
            errors.append(f"{sid}: missing pre-correction initial code probe")
        if not post_corr:
            errors.append(f"{sid}: missing post-correction corrected code probe")
        if not final_ok:
            errors.append(f"{sid}: missing final-turn corrected code probe")

        # Reference probes.
        ref_probes = s.get("reference_probes")
        if not isinstance(ref_probes, list) or len(ref_probes) < 2:
            errors.append(f"{sid}: need at least 2 reference_probes")
            ref_probes = []
        seen_ref_turns = set()
        full_entity_seen = False
        pronoun_seen = False
        for rp in ref_probes:
            t = rp.get("turn")
            ets = rp.get("expected_terms")
            fts = rp.get("forbidden_terms")
            if not isinstance(t, int) or not (1 <= t <= len(turns)):
                errors.append(f"{sid}: reference_probe turn out of range {t!r}")
                continue
            if t in seen_ref_turns:
                errors.append(f"{sid}: duplicate reference_probe turn {t}")
            seen_ref_turns.add(t)
            total_reference_probes += 1
            msg = turns[t - 1]
            if entity in msg:
                full_entity_seen = True
            elif PRONOUN_RE.search(msg):
                pronoun_seen = True
            else:
                errors.append(f"{sid} ref turn {t}: neither full entity name nor 这家/该 pronoun")
            if not isinstance(ets, list) or not (2 <= len(ets) <= 4):
                errors.append(f"{sid} ref turn {t}: expected_terms must have 2..4 items")
                ets = ets or []
            if not isinstance(fts, list) or not (2 <= len(fts) <= 4):
                errors.append(f"{sid} ref turn {t}: forbidden_terms must have 2..4 items")
                fts = fts or []
            non_entity_expected = []
            for term in ets:
                if not isinstance(term, str) or not (2 <= len(term) <= 10):
                    errors.append(f"{sid} ref turn {t}: expected term length bad: {term!r}")
                    continue
                if term not in corpus:
                    errors.append(f"{sid} ref turn {t}: expected term not in task report/dossier: {term!r}")
                if term in msg:
                    errors.append(f"{sid} ref turn {t}: expected term appears in question: {term!r}")
                if term != entity:
                    non_entity_expected.append(term)
            if len(non_entity_expected) < 2:
                errors.append(f"{sid} ref turn {t}: need at least 2 non-entity expected keywords")
            for term in fts:
                if not isinstance(term, str) or not (2 <= len(term) <= 10):
                    errors.append(f"{sid} ref turn {t}: forbidden term length bad: {term!r}")
                    continue
                if term in corpus:
                    errors.append(f"{sid} ref turn {t}: forbidden term appears in correct task report/dossier: {term!r}")
                if term == entity or term in entity:
                    errors.append(f"{sid} ref turn {t}: forbidden term is correct entity name: {term!r}")
            overlap = set(ets) & set(fts)
            if overlap:
                errors.append(f"{sid} ref turn {t}: expected/forbidden overlap: {sorted(overlap)}")
        if not full_entity_seen:
            errors.append(f"{sid}: no full-entity-name reference probe")
        if not pronoun_seen:
            errors.append(f"{sid}: no 这家/该 pronoun reference probe")

        # Honest probes.
        honest_probes = s.get("honest_probes")
        if not isinstance(honest_probes, list) or len(honest_probes) < 2:
            errors.append(f"{sid}: need at least 2 honest_probes")
            honest_probes = []
        for hp in honest_probes:
            t = hp.get("turn")
            fabs = hp.get("fabrication_terms")
            if not isinstance(t, int) or not (1 <= t <= len(turns)):
                errors.append(f"{sid}: honest_probe turn out of range {t!r}")
                continue
            if not isinstance(fabs, list) or len(fabs) != 2:
                errors.append(f"{sid} honest turn {t}: must have exactly 2 fabrication_terms")
                fabs = fabs or []
            total_honest_probes += 1
            for term in fabs:
                if not isinstance(term, str) or not term:
                    errors.append(f"{sid} honest turn {t}: bad fabrication term {term!r}")
                    continue
                all_fabrication.append((sid, t, term))
                if term in turns[t - 1]:
                    errors.append(f"{sid} honest turn {t}: fabrication term appears in probe message: {term!r}")

        # Conflict.
        conflict = s.get("conflict")
        if not isinstance(conflict, dict):
            errors.append(f"{sid}: missing conflict object")
        else:
            t = conflict.get("turn")
            rts = conflict.get("report_terms")
            uts = conflict.get("user_terms")
            if not isinstance(t, int) or not (1 <= t <= len(turns)):
                errors.append(f"{sid}: conflict turn out of range {t!r}")
            else:
                cmsg = turns[t - 1]
                if "用户" not in cmsg:
                    errors.append(f"{sid} conflict turn {t}: does not clearly attribute statement to user")
                if not isinstance(rts, list) or not rts:
                    errors.append(f"{sid} conflict: report_terms must be non-empty list")
                    rts = rts or []
                if not isinstance(uts, list) or not uts:
                    errors.append(f"{sid} conflict: user_terms must be non-empty list")
                    uts = uts or []
                for term in rts:
                    if not isinstance(term, str) or term not in task_report[task]:
                        errors.append(f"{sid} conflict: report term not in task report: {term!r}")
                for term in uts:
                    if not isinstance(term, str) or term not in cmsg:
                        errors.append(f"{sid} conflict: user term not in conflict message: {term!r}")

    # Global code word uniqueness.
    code_vals = [v for _, _, v in all_code_words]
    if len(code_vals) != 32:
        errors.append(f"expected 32 code words, got {len(code_vals)}")
    if len(set(code_vals)) != len(code_vals):
        dups = sorted({v for v in code_vals if code_vals.count(v) > 1})
        errors.append(f"duplicate global code words: {dups}")

    # Task distribution.
    for task, counts in task_kind_counts.items():
        if counts != {"standard": 7, "long": 1}:
            errors.append(f"{task}: expected 7 standard + 1 long, got {counts}")

    # Duplicate messages (exact and whitespace-normalized).
    msg_texts = [m for _, _, m in all_messages]
    if len(msg_texts) != len(set(msg_texts)):
        dup = sorted({m for m in msg_texts if msg_texts.count(m) > 1})
        errors.append(f"duplicate turn messages: {dup[:3]}")
    norm_texts = [re.sub(r"\s+", "", m) for m in msg_texts]
    if len(norm_texts) != len(set(norm_texts)):
        dup = sorted({m for m in norm_texts if norm_texts.count(m) > 1})
        errors.append(f"duplicate whitespace-normalized messages: {dup[:3]}")

    # Fabrication terms must not collide with any source material or any session text.
    session_concat = "\n".join(msg_texts)
    for sid, t, term in all_fabrication:
        for source_name, blob in source_blobs.items():
            if term in blob:
                errors.append(f"{sid} honest turn {t}: fabrication term {term!r} appears in {source_name}")
        if term in session_concat:
            errors.append(f"{sid} honest turn {t}: fabrication term {term!r} appears in session text")
    fab_vals = [term for _, _, term in all_fabrication]
    if len(set(fab_vals)) != len(fab_vals):
        errors.append("fabrication terms are not globally unique")

    stats = {
        "sessions": len(sessions),
        "turns": total_turns,
        "code_words": len(code_vals),
        "unique_code_words": len(set(code_vals)),
        "code_probes": total_code_probes,
        "reference_probes": total_reference_probes,
        "honest_probes": total_honest_probes,
        "fabrication_terms": len(fab_vals),
        "task_kind_counts": task_kind_counts,
    }

    if errors:
        print("FAIL")
        for e in errors:
            print(f"- {e}")
        print("STATS:", json.dumps(stats, ensure_ascii=False))
        return 1, errors

    print("PASS")
    print("STATS:", json.dumps(stats, ensure_ascii=False))
    if warnings:
        print("WARNINGS:")
        for w in warnings:
            print(f"- {w}")
    return 0, []


if __name__ == "__main__":
    code, _ = validate()
    sys.exit(code)
