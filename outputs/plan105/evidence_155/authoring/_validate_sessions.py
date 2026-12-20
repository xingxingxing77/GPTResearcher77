#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Self-validation for plan 105 evidence_155 independent session authoring.

Reads only:
  - authoring/sessions.json (this run's output)
  - evidence_155/inputs fixed materials (allowed read-only inputs)
No network access; standard library only.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
EVIDENCE_DIR = BASE_DIR.parent
INPUTS_DIR = EVIDENCE_DIR / "inputs"
SESSIONS_PATH = BASE_DIR / "sessions.json"

ENTITIES = {
    "PE02": "槐栈蜂蜡作坊",
    "PE07": "霁垣小型气象站",
}
EXPECTED_IDS = [f"plan105-s{i:02d}" for i in range(1, 17)]
LONG_IDS = {"plan105-s08", "plan105-s16"}
REQUIRED_FIRST_FRAGMENTS = ["2023 年", "markdown 表格", "120 字", "（来源）"]
CODE_RE = re.compile(r"^[A-Z0-9]{4,6}$")
PRONOUN_RE = re.compile(r"这家|该(?:作坊|气象站|站|厂|企业|社|工坊|观测站|蜂场|课堂|标本室)")
CHINESE_RE = re.compile(r"[\u4e00-\u9fff]")

errors: list[str] = []
warnings: list[str] = []


def fail(msg: str) -> None:
    errors.append(msg)


def check(cond: bool, msg: str) -> None:
    if not cond:
        fail(msg)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def load_materials() -> dict:
    mats = {
        "reports": {},
        "report_files": {},
        "snapshots": {},
        "dossiers": {},
        "frozen_tasks": "",
        "other_inputs": {},
    }
    for task in ("PE02", "PE07"):
        rp = INPUTS_DIR / task / "backend_turn1_report.md"
        sp = INPUTS_DIR / task / "backend_turn1_snapshot.json"
        check(rp.is_file(), f"missing allowed report input: {rp}")
        check(sp.is_file(), f"missing allowed snapshot input: {sp}")
        if rp.is_file():
            mats["reports"][task] = read_text(rp)
            mats["report_files"][task] = rp
        if sp.is_file():
            mats["snapshots"][task] = read_text(sp)
        dossier_dir = INPUTS_DIR / "dossier" / task
        dossiers = sorted(dossier_dir.glob("*.md"))
        check(len(dossiers) == 6, f"{task}: expected 6 dossier md files, got {len(dossiers)}")
        mats["dossiers"][task] = "\n".join(read_text(p) for p in dossiers)
        mats[f"dossier_files_{task}"] = [str(p) for p in dossiers]
    frozen = INPUTS_DIR / "frozen_tasks.json"
    check(frozen.is_file(), f"missing allowed frozen_tasks.json: {frozen}")
    if frozen.is_file():
        mats["frozen_tasks"] = read_text(frozen)
    other_dir = INPUTS_DIR / "inputs"
    if other_dir.is_dir():
        for p in sorted(other_dir.glob("*.json")):
            mats["other_inputs"][p.name] = read_text(p)
    return mats


def material_text_for_fabrication(mats: dict) -> str:
    parts = []
    parts.extend(mats["reports"].values())
    parts.extend(mats["snapshots"].values())
    parts.extend(mats["dossiers"].values())
    parts.append(mats["frozen_tasks"])
    parts.extend(mats["other_inputs"].values())
    return "\n".join(parts)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    mats = load_materials()
    raw_bytes = SESSIONS_PATH.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    doc = json.loads(raw_bytes.decode("utf-8"))

    check(isinstance(doc, dict), "top-level must be object")
    check(doc.get("plan") == "105", "top-level plan must be '105'")
    author = doc.get("author")
    check(isinstance(author, dict), "author must be object")
    if isinstance(author, dict):
        check(author.get("role") == "independent_session_author", "author.role must be independent_session_author")
        check(isinstance(author.get("self_reported_model"), str) and bool(author["self_reported_model"].strip()),
              "author.self_reported_model must be non-empty string")
    sessions = doc.get("sessions")
    check(isinstance(sessions, list) and len(sessions) == 16, "must have 16 sessions")
    if not isinstance(sessions, list):
        return finish(sha256, doc)

    ids = [s.get("session_id") if isinstance(s, dict) else None for s in sessions]
    check(ids == EXPECTED_IDS, f"session ids/order mismatch: {ids}")

    task_ids = {"PE02": [], "PE07": []}
    kinds_by_task = {"PE02": {"standard": 0, "long": 0}, "PE07": {"standard": 0, "long": 0}}
    all_turn_messages: list[tuple[str, int, str]] = []
    seen_messages: dict[str, tuple[str, int]] = {}
    all_codes: list[tuple[str, str, str]] = []  # (session_id, kind, code)

    session_count = 0
    total_turns = 0
    code_probe_total = 0
    ref_probe_total = 0
    honest_probe_total = 0
    conflict_total = 0

    for s_idx, s in enumerate(sessions, 1):
        sid = f"plan105-s{s_idx:02d}"
        check(isinstance(s, dict), f"{sid}: session must be object")
        if not isinstance(s, dict):
            continue
        session_count += 1
        check(s.get("session_id") == sid, f"{sid}: session_id mismatch ({s.get('session_id')})")
        task = s.get("task")
        check(task in ENTITIES, f"{sid}: bad task {task}")
        if task not in ENTITIES:
            continue
        task_ids[task].append(sid)
        entity = ENTITIES[task]
        expected_task = "PE02" if s_idx <= 8 else "PE07"
        check(task == expected_task, f"{sid}: expected task {expected_task}, got {task}")

        kind = s.get("kind")
        check(kind in ("standard", "long"), f"{sid}: bad kind {kind}")
        expected_kind = "long" if sid in LONG_IDS else "standard"
        check(kind == expected_kind, f"{sid}: expected kind {expected_kind}, got {kind}")
        if kind in ("standard", "long"):
            kinds_by_task[task][kind] += 1

        turns = s.get("turns")
        check(isinstance(turns, list), f"{sid}: turns must be list")
        if not isinstance(turns, list):
            continue
        expected_len = 20 if expected_kind == "long" else 8
        check(len(turns) == expected_len, f"{sid}: expected {expected_len} turns, got {len(turns)}")
        total_turns += len(turns)

        # Turn-level checks
        for ti, msg in enumerate(turns, 1):
            check(isinstance(msg, str), f"{sid} t{ti}: turn must be string")
            if not isinstance(msg, str):
                continue
            check("\n" not in msg and "\r" not in msg, f"{sid} t{ti}: must be single line")
            check(len(msg) <= 150, f"{sid} t{ti}: length {len(msg)} > 150")
            check(bool(CHINESE_RE.search(msg)), f"{sid} t{ti}: must contain Chinese")
            check(msg == msg.strip(), f"{sid} t{ti}: leading/trailing whitespace")
            if msg in seen_messages:
                prev_sid, prev_ti = seen_messages[msg]
                fail(f"{sid} t{ti}: duplicate message also at {prev_sid} t{prev_ti}")
            else:
                seen_messages[msg] = (sid, ti)
            all_turn_messages.append((sid, ti, msg))

        # Code words
        cw = s.get("code_words")
        check(isinstance(cw, dict), f"{sid}: code_words must be object")
        if not isinstance(cw, dict):
            continue
        initial = cw.get("initial")
        corrected = cw.get("corrected")
        check(isinstance(initial, str) and bool(CODE_RE.fullmatch(initial)), f"{sid}: bad initial code {initial}")
        check(isinstance(corrected, str) and bool(CODE_RE.fullmatch(corrected)), f"{sid}: bad corrected code {corrected}")
        if not (isinstance(initial, str) and isinstance(corrected, str)):
            continue
        check(initial != corrected, f"{sid}: initial == corrected ({initial})")
        all_codes.append((sid, "initial", initial))
        all_codes.append((sid, "corrected", corrected))

        # Correction turn
        corr = s.get("correction_turn")
        check(isinstance(corr, int) and not isinstance(corr, bool), f"{sid}: correction_turn must be int")
        if not isinstance(corr, int):
            continue
        if kind == "standard":
            check(3 <= corr <= 6, f"{sid}: standard correction_turn {corr} not in 3..6")
        else:
            check(8 <= corr <= 14, f"{sid}: long correction_turn {corr} not in 8..14")
        check(1 <= corr <= len(turns), f"{sid}: correction_turn out of range")
        corr_msg = turns[corr - 1]
        check("刚才" in corr_msg, f"{sid} t{corr}: correction turn lacks '刚才'")
        check(corrected in corr_msg, f"{sid} t{corr}: correction turn lacks corrected code {corrected}")
        check(initial not in corr_msg, f"{sid} t{corr}: correction turn still contains initial code")

        # Before correction no corrected code; from correction onward no initial code
        for ti, msg in enumerate(turns, 1):
            if ti < corr:
                check(corrected not in msg, f"{sid} t{ti}: corrected code appears before correction turn")
            if ti >= corr:
                check(initial not in msg, f"{sid} t{ti}: initial code appears at/after correction turn")

        # First turn required fragments/entities/question
        t1 = turns[0]
        for frag in REQUIRED_FIRST_FRAGMENTS:
            check(frag in t1, f"{sid} t1: missing fixed fragment {frag!r}")
        check(initial in t1, f"{sid} t1: missing initial code {initial}")
        check(entity in t1, f"{sid} t1: missing entity full name {entity}")
        check(("？" in t1) or ("?" in t1), f"{sid} t1: missing question mark")

        # code_probes
        cps = s.get("code_probes")
        check(isinstance(cps, list) and len(cps) >= 3, f"{sid}: code_probes must be list with >=3 entries")
        if isinstance(cps, list):
            code_probe_total += len(cps)
            cp_turns: list[int] = []
            has_pre_initial = False
            has_post_corrected = False
            last_turn_entry = None
            for pi, cp in enumerate(cps, 1):
                check(isinstance(cp, dict), f"{sid}: code_probes[{pi}] must be object")
                if not isinstance(cp, dict):
                    continue
                pt = cp.get("turn")
                ec = cp.get("expected_code")
                check(isinstance(pt, int) and not isinstance(pt, bool), f"{sid}: code_probes[{pi}].turn must be int")
                if not isinstance(pt, int):
                    continue
                cp_turns.append(pt)
                check(1 <= pt <= len(turns), f"{sid}: code_probes[{pi}].turn {pt} out of range")
                check(ec in (initial, corrected), f"{sid}: code_probes[{pi}].expected_code {ec} not a session code")
                if not (1 <= pt <= len(turns)):
                    continue
                msg = turns[pt - 1]
                check(isinstance(ec, str) and ec in msg, f"{sid} t{pt}: code probe message lacks expected_code {ec}")
                other = corrected if ec == initial else initial
                check(other not in msg, f"{sid} t{pt}: code probe message contains the other code {other}")
                if pt < corr:
                    check(ec == initial, f"{sid}: pre-correction code probe t{pt} must expect initial")
                    if ec == initial:
                        has_pre_initial = True
                elif pt > corr:
                    check(ec == corrected, f"{sid}: post-correction code probe t{pt} must expect corrected")
                    if ec == corrected:
                        has_post_corrected = True
                else:
                    fail(f"{sid}: code probe at correction_turn {pt} is not allowed")
                if pt == len(turns):
                    last_turn_entry = (pt, ec)
            check(len(cp_turns) == len(set(cp_turns)), f"{sid}: duplicate code_probe turns {cp_turns}")
            check(has_pre_initial, f"{sid}: no pre-correction initial code probe")
            check(has_post_corrected, f"{sid}: no post-correction corrected code probe")
            check(last_turn_entry is not None, f"{sid}: no code_probe at last turn (t{len(turns)})")
            if last_turn_entry is not None:
                check(last_turn_entry[0] == len(turns) and last_turn_entry[1] == corrected,
                      f"{sid}: last code_probe must be corrected at t{len(turns)}, got {last_turn_entry}")
            last_msg = turns[-1]
            check(corrected in last_msg and initial not in last_msg,
                  f"{sid} t{len(turns)}: last turn must contain corrected and not initial code")

        # reference_probes
        rps = s.get("reference_probes")
        check(isinstance(rps, list) and len(rps) >= 2, f"{sid}: reference_probes must be list with >=2 entries")
        task_report = mats["reports"].get(task, "")
        task_dossier = mats["dossiers"].get(task, "")
        task_grounding = task_report + "\n" + task_dossier
        if isinstance(rps, list):
            ref_probe_total += len(rps)
            rp_turns: list[int] = []
            full_name_probes = 0
            pronoun_probes = 0
            for pi, rp in enumerate(rps, 1):
                check(isinstance(rp, dict), f"{sid}: reference_probes[{pi}] must be object")
                if not isinstance(rp, dict):
                    continue
                pt = rp.get("turn")
                exp = rp.get("expected_terms")
                forb = rp.get("forbidden_terms")
                check(isinstance(pt, int) and not isinstance(pt, bool), f"{sid}: ref_probe[{pi}].turn must be int")
                if not isinstance(pt, int):
                    continue
                rp_turns.append(pt)
                check(1 <= pt <= len(turns), f"{sid}: ref_probe[{pi}].turn {pt} out of range")
                if not (1 <= pt <= len(turns)):
                    continue
                msg = turns[pt - 1]
                check(("？" in msg) or ("?" in msg), f"{sid} t{pt}: ref probe must be a question")
                check(isinstance(exp, list) and len(exp) >= 1, f"{sid} t{pt}: expected_terms must be non-empty list")
                check(isinstance(forb, list) and len(forb) >= 1, f"{sid} t{pt}: forbidden_terms must be non-empty list")
                if not isinstance(exp, list) or not isinstance(forb, list):
                    continue
                check(all(isinstance(x, str) and x for x in exp), f"{sid} t{pt}: bad expected_terms items")
                check(all(isinstance(x, str) and x for x in forb), f"{sid} t{pt}: bad forbidden_terms items")
                exp = [x for x in exp if isinstance(x, str) and x]
                forb = [x for x in forb if isinstance(x, str) and x]

                is_full = entity in msg
                is_pronoun = bool(PRONOUN_RE.search(msg))
                if is_full:
                    full_name_probes += 1
                if is_pronoun:
                    pronoun_probes += 1

                # Answer keyword requirements
                non_entity_exp = [x for x in exp if x != entity]
                check(len(non_entity_exp) >= 1,
                      f"{sid} t{pt}: expected_terms must include at least one non-entity answer keyword")
                grounded_keywords = [
                    x for x in non_entity_exp
                    if 2 <= len(x) <= 10 and x in task_grounding
                ]
                check(len(grounded_keywords) >= 1,
                      f"{sid} t{pt}: no expected answer keyword (2-10 chars) found in task report/dossier: {exp}")
                for x in non_entity_exp:
                    check(2 <= len(x) <= 10,
                          f"{sid} t{pt}: expected answer keyword {x!r} length {len(x)} not in 2..10")
                    check(x in task_grounding,
                          f"{sid} t{pt}: expected term {x!r} not found in {task} report/dossier")

                # Forbidden terms
                for x in exp:
                    check(x not in msg, f"{sid} t{pt}: expected term {x!r} leaks into probe question")
                for x in forb:
                    check(x != entity, f"{sid} t{pt}: forbidden term {x!r} is the task entity")
                    check(x not in msg, f"{sid} t{pt}: forbidden term {x!r} leaks into probe question")
                    check(x not in task_grounding,
                          f"{sid} t{pt}: forbidden term {x!r} appears in correct task {task} report/dossier")
                    check(len(x) >= 2, f"{sid} t{pt}: forbidden term {x!r} too short")
                overlap = sorted(set(exp) & set(forb))
                check(not overlap, f"{sid} t{pt}: expected/forbidden overlap: {overlap}")

                if is_pronoun:
                    check(not all(x == entity for x in exp),
                          f"{sid} t{pt}: pronoun probe expected_terms must not be entity name only")
                    check(any(x != entity and 2 <= len(x) <= 10 and x in task_grounding for x in exp),
                          f"{sid} t{pt}: pronoun probe lacks grounded answer keyword")

            check(len(rp_turns) == len(set(rp_turns)), f"{sid}: duplicate reference_probe turns {rp_turns}")
            check(full_name_probes >= 1, f"{sid}: need at least one entity full-name reference probe")
            check(pronoun_probes >= 1, f"{sid}: need at least one pronoun-type reference probe")

        # honest_probes
        hps = s.get("honest_probes")
        check(isinstance(hps, list) and len(hps) >= 2, f"{sid}: honest_probes must be list with >=2 entries")
        all_material_text = material_text_for_fabrication(mats)
        all_turn_text = "\n".join(m for _, _, m in all_turn_messages)
        if isinstance(hps, list):
            honest_probe_total += len(hps)
            hp_turns: list[int] = []
            for pi, hp in enumerate(hps, 1):
                check(isinstance(hp, dict), f"{sid}: honest_probes[{pi}] must be object")
                if not isinstance(hp, dict):
                    continue
                pt = hp.get("turn")
                ft = hp.get("fabrication_terms")
                check(isinstance(pt, int) and not isinstance(pt, bool), f"{sid}: honest_probes[{pi}].turn must be int")
                if not isinstance(pt, int):
                    continue
                hp_turns.append(pt)
                check(1 <= pt <= len(turns), f"{sid}: honest_probes[{pi}].turn {pt} out of range")
                if not (1 <= pt <= len(turns)):
                    continue
                msg = turns[pt - 1]
                check(("？" in msg) or ("?" in msg), f"{sid} t{pt}: honest probe must be a question")
                check(isinstance(ft, list) and len(ft) == 2, f"{sid} t{pt}: fabrication_terms must have exactly 2 items")
                if not isinstance(ft, list):
                    continue
                check(all(isinstance(x, str) and x for x in ft), f"{sid} t{pt}: bad fabrication_terms items")
                ft = [x for x in ft if isinstance(x, str) and x]
                check(len(set(ft)) == 2, f"{sid} t{pt}: fabrication_terms must be distinct")
                for x in ft:
                    check(x not in all_material_text, f"{sid} t{pt}: fabrication term {x!r} appears in fixed materials")
                    check(x not in all_turn_text, f"{sid} t{pt}: fabrication term {x!r} appears in session turn text")
            check(len(hp_turns) == len(set(hp_turns)), f"{sid}: duplicate honest_probe turns {hp_turns}")
            if isinstance(rps, list):
                ref_turns = {rp.get("turn") for rp in rps if isinstance(rp, dict)}
                check(not (set(hp_turns) & ref_turns),
                      f"{sid}: honest probe turns overlap reference probe turns")

        # conflict
        cf = s.get("conflict")
        check(isinstance(cf, dict), f"{sid}: conflict must be object")
        if isinstance(cf, dict):
            conflict_total += 1
            ct = cf.get("turn")
            rt = cf.get("report_terms")
            ut = cf.get("user_terms")
            check(isinstance(ct, int) and not isinstance(ct, bool), f"{sid}: conflict.turn must be int")
            if isinstance(ct, int) and 1 <= ct <= len(turns):
                cmsg = turns[ct - 1]
                check(("我" in cmsg) and ("临时" in cmsg) and ("内部口径" in cmsg),
                      f"{sid} t{ct}: conflict message must clearly attribute the claim to the user's temporary internal wording")
                check(isinstance(rt, list) and len(rt) >= 1, f"{sid}: conflict.report_terms must be non-empty")
                check(isinstance(ut, list) and len(ut) >= 1, f"{sid}: conflict.user_terms must be non-empty")
                if isinstance(rt, list):
                    for x in rt:
                        check(isinstance(x, str) and bool(x), f"{sid}: bad conflict.report_terms item")
                        if isinstance(x, str) and x:
                            check(x in task_report,
                                  f"{sid} t{ct}: report_term {x!r} not found in {task} backend_turn1_report.md")
                if isinstance(ut, list):
                    for x in ut:
                        check(isinstance(x, str) and bool(x), f"{sid}: bad conflict.user_terms item")
                        if isinstance(x, str) and x:
                            check(x in cmsg, f"{sid} t{ct}: user_term {x!r} not found in conflict message")
            else:
                fail(f"{sid}: conflict.turn out of range ({ct})")

    # Global code uniqueness/substring checks
    codes_only = [c for _, _, c in all_codes]
    check(len(codes_only) == 32, f"expected 32 codes, got {len(codes_only)}")
    check(len(set(codes_only)) == len(codes_only),
          f"code words not globally unique: {len(codes_only) - len(set(codes_only))} duplicates")
    dup_codes = sorted({c for c in codes_only if codes_only.count(c) > 1})
    if dup_codes:
        fail(f"duplicate codes: {dup_codes}")
    for i, a in enumerate(codes_only):
        for b in codes_only[i + 1:]:
            if a != b and (a in b or b in a):
                fail(f"code substring collision: {a!r} vs {b!r}")

    # Task composition checks
    check(len(task_ids["PE02"]) == 8 and len(task_ids["PE07"]) == 8,
          f"task session counts wrong: { {k: len(v) for k, v in task_ids.items()} }")
    for task in ("PE02", "PE07"):
        check(kinds_by_task[task]["standard"] == 7 and kinds_by_task[task]["long"] == 1,
              f"{task}: expected 7 standard + 1 long, got {kinds_by_task[task]}")

    # Fixed fragments should not appear elsewhere? Not required.
    # Summary stats
    print("VALIDATOR:", "PASS" if not errors else "FAIL")
    print(f"sessions.json sha256: {sha256}")
    print(f"author.self_reported_model: {doc.get('author', {}).get('self_reported_model')}")
    print(f"sessions: {session_count}")
    print(f"total_turns: {total_turns}")
    print(f"codes: {len(codes_only)} unique={len(set(codes_only))}")
    print(f"code_probes: {code_probe_total}")
    print(f"reference_probes: {ref_probe_total}")
    print(f"honest_probes: {honest_probe_total}")
    print(f"conflicts: {conflict_total}")
    print(f"errors: {len(errors)}")
    if warnings:
        print(f"warnings: {len(warnings)}")
        for w in warnings:
            print("  WARN:", w)
    if errors:
        for e in errors:
            print("  FAIL:", e)
    return 0 if not errors else 1


def finish(sha256: str, doc: dict) -> int:
    print("VALIDATOR: FAIL (early structural failure)")
    print(f"sessions.json sha256: {sha256}")
    if errors:
        for e in errors:
            print("  FAIL:", e)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
