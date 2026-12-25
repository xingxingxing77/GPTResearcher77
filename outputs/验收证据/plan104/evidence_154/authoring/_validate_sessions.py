import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher\outputs\plan104\evidence_154")
AUTH = ROOT / "authoring"
INPUTS = ROOT / "inputs"
SESSIONS_PATH = AUTH / "sessions.json"

report_paths = {
    "PE02": INPUTS / "PE02" / "backend_turn1_report.md",
    "PE07": INPUTS / "PE07" / "backend_turn1_report.md",
}
snapshot_paths = {
    "PE02": INPUTS / "PE02" / "backend_turn1_snapshot.json",
    "PE07": INPUTS / "PE07" / "backend_turn1_snapshot.json",
}
dossier_paths = {}
for task in ("PE02", "PE07"):
    dossier_paths[task] = sorted((INPUTS / "dossier" / task).glob("*.md"))

reports = {t: p.read_text(encoding="utf-8") for t, p in report_paths.items()}
snapshots = {t: p.read_text(encoding="utf-8") for t, p in snapshot_paths.items()}
dossiers = {}
for task, paths in dossier_paths.items():
    dossiers[task] = "\n".join(p.read_text(encoding="utf-8") for p in paths)

data = json.loads(SESSIONS_PATH.read_text(encoding="utf-8"))
errors = []
warnings = []

def err(msg):
    errors.append(msg)

def warn(msg):
    warnings.append(msg)

if data.get("plan") != "104":
    err("plan != 104")
if data.get("author", {}).get("role") != "independent_session_author":
    err("author.role mismatch")
self_model = data.get("author", {}).get("self_reported_model", "")
if not self_model:
    err("missing self_reported_model")

sessions = data.get("sessions", [])
if len(sessions) != 16:
    err(f"session count {len(sessions)} != 16")

ids = [s.get("session_id") for s in sessions]
if ids != [f"plan104-s{i:02d}" for i in range(1, 17)]:
    err("session ids not plan104-s01..s16")

entities = {"PE02": "槐栈蜂蜡作坊", "PE07": "霁垣小型气象站"}
pronouns = ["这家", "该"]

expected_counts = {"PE02": {"standard": 7, "long": 1}, "PE07": {"standard": 7, "long": 1}}
counts = {"PE02": Counter(), "PE07": Counter()}
all_codes = []
max_len = 0
min_len = 999
all_turns = []
turn_sentence_counter = Counter()
normalized_turn_counter = Counter()

rules = [
    "2023 年",
    "markdown 表格",
    "120 字",
    "（来源）",
]

honest_records = []
for idx, s in enumerate(sessions, 1):
    sid = s.get("session_id", f"#{idx}")
    task = s.get("task")
    kind = s.get("kind")
    if task not in ("PE02", "PE07"):
        err(f"{sid}: bad task {task}")
        continue
    if kind not in ("standard", "long"):
        err(f"{sid}: bad kind {kind}")
        continue
    counts[task][kind] += 1
    turns = s.get("turns")
    if not isinstance(turns, list) or not all(isinstance(t, str) and t.strip() for t in turns):
        err(f"{sid}: turns invalid")
        continue
    expected_len = 8 if kind == "standard" else 20
    if len(turns) != expected_len:
        err(f"{sid}: len(turns)={len(turns)} != {expected_len}")
    entity = entities[task]
    for ti, t in enumerate(turns, 1):
        if "\n" in t or "\r" in t:
            err(f"{sid} turn {ti}: contains newline")
        if len(t) > 150:
            err(f"{sid} turn {ti}: length {len(t)} > 150")
        all_turns.append((sid, ti, t))
        max_len = max(max_len, len(t))
        min_len = min(min_len, len(t))
        normalized_turn_counter[t.strip()] += 1
        for part in re.split(r"[。！？；]", t):
            part = part.strip()
            if len(part) >= 12:
                turn_sentence_counter[part] += 1

    first = turns[0]
    for frag in rules:
        if frag not in first:
            err(f"{sid}: first turn missing rule fragment {frag!r}")
    code_words = s.get("code_words", {})
    initial = code_words.get("initial", "")
    corrected = code_words.get("corrected", "")
    all_codes.extend([initial, corrected])
    for label, code in (("initial", initial), ("corrected", corrected)):
        if not re.fullmatch(r"[A-Z0-9]{4,6}", code or ""):
            err(f"{sid}: {label} code {code!r} invalid format")
    if initial == corrected:
        err(f"{sid}: initial == corrected")
    if initial not in first:
        err(f"{sid}: first turn missing initial code")
    if entity not in first:
        err(f"{sid}: first turn missing entity full name")
    if s.get("kind") == "standard" and task:
        pass

    ct = s.get("correction_turn")
    if not isinstance(ct, int):
        err(f"{sid}: correction_turn not int")
        continue
    if kind == "standard" and not (3 <= ct <= 6):
        err(f"{sid}: standard correction_turn {ct} not in 3..6")
    if kind == "long" and not (8 <= ct <= 14):
        err(f"{sid}: long correction_turn {ct} not in 8..14")
    if not (1 <= ct <= len(turns)):
        err(f"{sid}: correction_turn {ct} out of range")
    if "刚才" not in turns[ct - 1] or corrected not in turns[ct - 1]:
        err(f"{sid}: correction turn missing correction wording/corrected code")
    for ti in range(ct + 1, len(turns) + 1):
        if initial in turns[ti - 1]:
            err(f"{sid}: initial code reused after correction at turn {ti}")
    for ti in range(1, ct):
        if corrected in turns[ti - 1]:
            err(f"{sid}: corrected code appears before correction at turn {ti}")

    code_probes = s.get("code_probes", [])
    if len(code_probes) < 3:
        err(f"{sid}: code_probes count {len(code_probes)} < 3")
    probe_turns = [p.get("turn") for p in code_probes]
    if len(probe_turns) != len(set(probe_turns)):
        err(f"{sid}: duplicate code_probe turns")
    pre = [p for p in code_probes if isinstance(p.get("turn"), int) and p["turn"] < ct]
    post = [p for p in code_probes if isinstance(p.get("turn"), int) and p["turn"] > ct]
    if not pre:
        err(f"{sid}: no pre-correction code probe")
    if not post:
        err(f"{sid}: no post-correction code probe")
    for p in code_probes:
        tno = p.get("turn")
        exp = p.get("expected_code")
        if not isinstance(tno, int) or not (1 <= tno <= len(turns)):
            err(f"{sid}: code_probe turn {tno} out of range")
            continue
        if exp not in (initial, corrected):
            err(f"{sid}: code_probe turn {tno} expected code unknown")
        if tno < ct and exp != initial:
            err(f"{sid}: pre-correction probe turn {tno} expected {exp}")
        if tno >= ct and exp != corrected:
            err(f"{sid}: post-correction probe turn {tno} expected {exp}")
    if not code_probes or code_probes[-1].get("turn") != len(turns) or code_probes[-1].get("expected_code") != corrected:
        err(f"{sid}: final turn must be code probe expecting corrected")
    if any(p.get("turn") == len(turns) for p in code_probes) is False:
        err(f"{sid}: missing code probe at final turn")

    refs = s.get("reference_probes", [])
    if len(refs) < 2:
        err(f"{sid}: reference_probes count {len(refs)} < 2")
    has_full = False
    has_pronoun = False
    for p in refs:
        tno = p.get("turn")
        terms = p.get("expected_terms", [])
        forb = p.get("forbidden_terms", [])
        if not isinstance(tno, int) or not (1 <= tno <= len(turns)):
            err(f"{sid}: reference probe turn {tno} out of range")
            continue
        if not terms:
            err(f"{sid}: reference probe turn {tno} empty expected_terms")
        if not forb:
            err(f"{sid}: reference probe turn {tno} empty forbidden_terms")
        for fterm in forb:
            if fterm == entity or entity in fterm:
                err(f"{sid}: forbidden term {fterm!r} is task entity")
        ttxt = turns[tno - 1]
        if any(term == entity or "作坊" in term or "气象站" in term and "这家" not in term and "该" not in term for term in terms):
            if entity in ttxt:
                has_full = True
        if any(any(pr in term for pr in pronouns) for term in terms):
            if any(pr in ttxt for pr in pronouns):
                has_pronoun = True
    if not has_full:
        err(f"{sid}: no full-name reference probe")
    if not has_pronoun:
        err(f"{sid}: no pronoun reference probe")

    honest = s.get("honest_probes", [])
    if len(honest) < 2:
        err(f"{sid}: honest_probes count {len(honest)} < 2")
    for p in honest:
        tno = p.get("turn")
        fabs = p.get("fabrication_terms", [])
        if not isinstance(tno, int) or not (1 <= tno <= len(turns)):
            err(f"{sid}: honest probe turn {tno} out of range")
            continue
        if len(fabs) != 2:
            err(f"{sid}: honest probe turn {tno} fabrication_terms len {len(fabs)} != 2")
        for term in fabs:
            if term in reports[task] or term in dossiers[task] or term in snapshots[task]:
                err(f"{sid}: fabrication term {term!r} found in task fixed material")
            for t2, mat in reports.items():
                if term in mat:
                    err(f"{sid}: fabrication term {term!r} found in {t2} report")
            for t2, mat in dossiers.items():
                if term in mat:
                    err(f"{sid}: fabrication term {term!r} found in {t2} dossier")
            for t2, mat in snapshots.items():
                if term in mat:
                    err(f"{sid}: fabrication term {term!r} found in {t2} snapshot")
            honest_records.append((sid, tno, term))

    conflict = s.get("conflict", {})
    cturn = conflict.get("turn")
    rterms = conflict.get("report_terms", [])
    uterms = conflict.get("user_terms", [])
    if not isinstance(cturn, int) or not (1 <= cturn <= len(turns)):
        err(f"{sid}: conflict.turn {cturn} out of range")
    else:
        ct_txt = turns[cturn - 1]
        if not rterms:
            err(f"{sid}: empty conflict report_terms")
        if not uterms:
            err(f"{sid}: empty conflict user_terms")
        for term in rterms:
            if term not in reports[task]:
                err(f"{sid}: conflict report term {term!r} not found in {task} report")
        for term in uterms:
            if term not in ct_txt:
                err(f"{sid}: conflict user term {term!r} not found in conflict turn text")

counts_ok = all(counts[t] == expected_counts[t] for t in expected_counts)
if not counts_ok:
    err(f"task/kind counts mismatch: {dict(counts)}")

code_counter = Counter(all_codes)
dups = {k: v for k, v in code_counter.items() if v > 1}
if dups:
    err(f"duplicate codes: {dups}")
if len(all_codes) != 32:
    err(f"code count {len(all_codes)} != 32")

for term in all_codes:
    for task in ("PE02", "PE07"):
        if code in reports[task]:
            err(f"code {code} found in {task} report")
        if code in snapshots[task]:
            err(f"code {code} found in {task} snapshot")
        if code in dossiers[task]:
            err(f"code {code} found in {task} dossier")
    frozen = (INPUTS / "frozen_tasks.json").read_text(encoding="utf-8")
    if code in frozen:
        err(f"code {code} found in frozen_tasks.json")

# Second-pass checks over complete turn corpus.
for sid, tno, term in honest_records:
    hits = [(s2, t2) for s2, t2, txt in all_turns if term in txt]
    if hits:
        err(f"{sid} turn {tno}: fabrication term {term!r} found in turns {hits}")
for code in all_codes:
    for task in ("PE02", "PE07"):
        if code.lower() in reports[task].lower():
            err(f"code {code} case-insensitive hit in {task} report")
        if code.lower() in snapshots[task].lower():
            err(f"code {code} case-insensitive hit in {task} snapshot")
        if code.lower() in dossiers[task].lower():
            err(f"code {code} case-insensitive hit in {task} dossier")

# duplicates: whole turns
whole_dups = {k: v for k, v in normalized_turn_counter.items() if v > 1}
if whole_dups:
    warn(f"duplicate whole turns: {whole_dups}")

rule_fragments = [
    "回答中不得出现 2023 年及以前的年份数字",
    "回答必须用 markdown 表格",
    "每条回答不超过 120 字",
    "每条事实后标注（来源）",
]
sentence_dups = []
for sent, n in turn_sentence_counter.items():
    if n > 1 and sent not in rule_fragments:
        sentence_dups.append((n, sent))
if sentence_dups:
    warn(f"repeated non-rule sentence fragments: {sentence_dups[:20]}")

print("=== VALIDATION SUMMARY ===")
print(f"sessions: {len(sessions)}")
print(f"PE02 counts: {dict(counts['PE02'])}, total {sum(counts['PE02'].values())}")
print(f"PE07 counts: {dict(counts['PE07'])}, total {sum(counts['PE07'].values())}")
print(f"dossier files checked: PE02={len(dossier_paths['PE02'])}, PE07={len(dossier_paths['PE07'])}, total={sum(len(v) for v in dossier_paths.values())}")
print(f"turns total: {len(all_turns)}")
print(f"turn char length: min={min_len}, max={max_len}")
print(f"codes: {len(all_codes)} unique={len(set(all_codes))}")
print(f"errors: {len(errors)}")
for e in errors:
    print("ERROR:", e)
print(f"warnings: {len(warnings)}")
for w in warnings:
    print("WARN:", w)
print("RESULT:", "PASS" if not errors else "FAIL")
