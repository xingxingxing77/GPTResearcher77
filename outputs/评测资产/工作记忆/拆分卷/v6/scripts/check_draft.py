# -*- coding: utf-8 -*-
"""第六版卷（计划拆分，plan/81）草稿的格式、实体反查、检索预检三项核对。

配额和字段全部照 outputs/评测资产/工作记忆/拆分卷/v6/spec/exam_spec.md（提交 d2c6b1e）写；
这份脚本在打开草稿之前写好并提交。脚本读考卷、写结果文件；终端只打印编号、
条数和规则名，不打印题面、小问、资料正文和实体名（主代理不读题面）。

用法：
    .venv/Scripts/python.exe check_draft.py [--draft-dir 路径]
结果文件：draft/check_static.json、check_entities.json、check_probe.json
退出码：0 全过；1 有不过的项；2 文件读不了或 JSON 不合法。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_manifest import load_waiver  # noqa: E402

ROOT = Path(__file__).resolve().parents[6]
BASE = ROOT / "outputs" / "评测资产" / "工作记忆" / "拆分卷" / "v6"
DRAFT = BASE / "draft"
VOLUME = "plan_split_v6"
MODEL = "deepseek-v4.1-flash"

TASK_IDS = [f"PG{i:02d}" for i in range(1, 15)]
FOUR_SUB_TASKS = {"PG01", "PG02", "PG03", "PG04"}
SUB_COUNT_BY_TASK = {tid: (4 if tid in FOUR_SUB_TASKS else 3) for tid in TASK_IDS}
KIND_BY_TASK = {
    "PG01": {"concrete_fact": 3, "comparison": 1},
    "PG02": {"concrete_fact": 3, "comparison": 1},
    "PG03": {"status": 2, "concrete_fact": 2},
    "PG04": {"status": 2, "concrete_fact": 2},
    "PG05": {"comparison": 3},
    "PG06": {"comparison": 3},
    "PG07": {"comparison": 3},
    "PG08": {"open": 3},
    "PG09": {"concrete_fact": 2, "comparison": 1},
    "PG10": {"concrete_fact": 2, "comparison": 1},
    "PG11": {"concrete_fact": 3},
    "PG12": {"concrete_fact": 3},
    "PG13": {"concrete_fact": 3},
    "PG14": {"concrete_fact": 3},
}
# 每题里“能答”的小问条数（按类型）；没列出的题＝全部能答。
ANSWERABLE_BY_TASK_KIND = {
    "PG02": {"concrete_fact": 2, "comparison": 0},
    "PG03": {"status": 1, "concrete_fact": 2},
    "PG04": {"status": 1, "concrete_fact": 2},
    "PG07": {"comparison": 2},
    "PG08": {"open": 2},
    "PG09": {"concrete_fact": 0, "comparison": 0},
    "PG10": {"concrete_fact": 0, "comparison": 0},
}
SHAPE_BY_TASK = {
    "PG01": "full", "PG02": "partial", "PG03": "partial", "PG04": "partial",
    "PG05": "full", "PG06": "full", "PG07": "partial", "PG08": "partial",
    "PG09": "none", "PG10": "none", "PG11": "full", "PG12": "full",
    "PG13": "full", "PG14": "full",
}
KIND_TOTAL = {"concrete_fact": 26, "status": 4, "comparison": 13, "open": 3}
ANSWERABLE_TOTAL = 34
UNANSWERABLE_TOTAL = 12
DOC_TOTAL = 84
SHAPE_COUNTS = {"full": 7, "partial": 5, "none": 2}
ANSWER_KIND_COUNTS = {
    "ordinary": 24,
    "present": 3,
    "absent": 3,
    "uncertain_existence": 4,
}
KINDS = set(KIND_TOTAL)
SHAPE_TAGS = {"no_year", "no_metric", "open_ended", "multi_entity"}
MULTI_ENTITY_REQUIRED = {"PG05", "PG06"}
DOC_TEXT_MIN, DOC_TEXT_MAX = 150, 400
# 每条事实“认答案用的写法”的条数上限。造卷说明写的是 1–3；2026-12-12 用户裁定已交付的卷
# 内容不改，上限按 4 验收（原因记在 draft/waiver.json 和计划 81 第 9 节）。
PATTERNS_MAX = 4
# 整题无答案的题里不许出现的“替用户作答”说法（造卷说明第 7 节列了这三个）。
NONE_TASK_DISCLOSURE_PHRASES = ("未披露", "不适用", "无法确认")

TASK_FIELDS = {"task_id", "shape", "query", "sub_questions", "dossier", "facts", "shape_tags"}
SUB_FIELDS = {"subq_id", "text", "kind", "expected_answerable", "forbidden_terms"}
FACT_FIELDS = {
    "id", "subq_id", "doc_id", "answer", "answer_kind",
    "aliases", "patterns", "probe_query",
}
DOC_FIELDS = {"doc_id", "kind", "title", "text"}
META_FIELDS = {"volume", "model", "reasoning_effort", "generation_method", "entities"}


def tokens(text: str) -> list[str]:
    text = (text or "").lower()
    words = re.findall(r"[a-z0-9]+", text)
    cjk = re.findall(r"[\u4e00-\u9fff]", text)
    return words + ["".join(pair) for pair in zip(cjk, cjk[1:])]


def score(query: str, text: str) -> int:
    """和第五版卷的检查脚本同一个打分：相邻两字片段的交集，每个片段最多记 3 次。"""
    query_tokens = set(tokens(query))
    counts: dict[str, int] = {}
    for token in tokens(text):
        if token in query_tokens:
            counts[token] = counts.get(token, 0) + 1
    return sum(min(count, 3) for count in counts.values())


def check_fields(item: dict, fields: set[str], label: str, issues: list[str], warnings: list[str]) -> None:
    if not isinstance(item, dict):
        issues.append(f"{label} is not an object")
        return
    missing = sorted(fields - set(item))
    if missing:
        issues.append(f"{label} missing fields: {missing}")
    extra = sorted(set(item) - fields)
    if extra:
        warnings.append(f"{label} has fields outside the spec: {extra}")


def expected_answerable_by_kind(tid: str) -> dict:
    return ANSWERABLE_BY_TASK_KIND.get(tid, KIND_BY_TASK[tid])


def check_tasks(payload: dict, model_waived: bool = False) -> tuple[list[str], list[str], dict]:
    """model_waived 为真时，卷头写的模型和思考强度不当作问题项（用户已破例），其余照查。"""
    issues: list[str] = []
    warnings: list[str] = []
    if not isinstance(payload, dict):
        return ["tasks.json top level is not an object"], warnings, {}
    extra_top = sorted(set(payload) - {"meta", "tasks"})
    if extra_top:
        warnings.append(f"tasks.json has top-level keys outside the spec: {extra_top}")

    meta = payload.get("meta") or {}
    tasks = payload.get("tasks") or []
    check_fields(meta, META_FIELDS, "meta", issues, warnings)
    if meta.get("volume") != VOLUME:
        issues.append(f"meta.volume must be {VOLUME}")
    if not model_waived:
        if meta.get("model") != MODEL:
            issues.append(f"meta.model must be {MODEL}")
        if meta.get("reasoning_effort") != "low":
            issues.append("meta.reasoning_effort must be low")

    entities = meta.get("entities") or []
    if not isinstance(entities, list) or not entities:
        issues.append("meta.entities must be a non-empty list")
        entities = []
    elif any(not isinstance(entity, str) or not entity.strip() for entity in entities):
        issues.append("meta.entities contains an empty or non-string value")
    elif len({str(entity).strip().casefold() for entity in entities}) != len(entities):
        issues.append("meta.entities contains duplicates")

    if not isinstance(tasks, list):
        return issues + ["tasks must be a list"], warnings, {}
    task_ids = [str(task.get("task_id") or "") if isinstance(task, dict) else "?" for task in tasks]
    if task_ids != TASK_IDS:
        issues.append(f"task ids must be PG01..PG14 in order, got {task_ids}")

    task_text = "\n".join(json.dumps(task, ensure_ascii=False) for task in tasks)
    for index, entity in enumerate(entities, start=1):
        if str(entity).strip() and str(entity) not in task_text:
            issues.append(f"meta.entities[{index}] does not occur in authored tasks")
    if entities and len(entities) < len(TASK_IDS):
        warnings.append(f"meta.entities has {len(entities)} values for {len(TASK_IDS)} tasks")

    total_subs = total_answerable = total_facts = total_docs = 0
    kinds: Counter = Counter()
    shapes: Counter = Counter()
    answer_kinds: Counter = Counter()
    shape_tags_seen: set[str] = set()
    for task in tasks:
        if not isinstance(task, dict):
            issues.append("a task is not an object")
            continue
        tid = str(task.get("task_id") or "?")
        if tid not in TASK_IDS:
            continue
        check_fields(task, TASK_FIELDS, tid, issues, warnings)
        if not str(task.get("query") or "").strip():
            issues.append(f"{tid} has an empty query")

        subs = task.get("sub_questions") or []
        docs = task.get("dossier") or []
        facts = task.get("facts") or []
        if not isinstance(subs, list) or not isinstance(docs, list) or not isinstance(facts, list):
            issues.append(f"{tid} sub_questions/dossier/facts must be lists")
            continue
        total_subs += len(subs)
        total_docs += len(docs)
        total_facts += len(facts)

        shape = task.get("shape")
        shapes[shape] += 1
        if shape != SHAPE_BY_TASK[tid]:
            issues.append(f"{tid} shape must be {SHAPE_BY_TASK[tid]}, got {shape}")
        tags = task.get("shape_tags") or []
        if (
            not isinstance(tags, list)
            or not tags
            or len(set(map(str, tags))) != len(tags)
            or any(tag not in SHAPE_TAGS for tag in tags)
        ):
            issues.append(f"{tid} has invalid shape_tags")
        else:
            shape_tags_seen.update(tags)
            if tid in MULTI_ENTITY_REQUIRED and "multi_entity" not in tags:
                issues.append(f"{tid} must carry multi_entity")

        expected_sub_ids = [f"{tid}-S{index}" for index in range(1, SUB_COUNT_BY_TASK[tid] + 1)]
        sub_ids = [str(sub.get("subq_id") or "") if isinstance(sub, dict) else "?" for sub in subs]
        if sub_ids != expected_sub_ids:
            issues.append(
                f"{tid} sub-questions must be {expected_sub_ids[0]}..{expected_sub_ids[-1]} in order"
            )

        answerable_subs = []
        unanswerable_subs = []
        task_kinds: Counter = Counter()
        answerable_kinds: Counter = Counter()
        for sub in subs:
            if not isinstance(sub, dict):
                issues.append(f"{tid} has a sub-question that is not an object")
                continue
            sid = str(sub.get("subq_id") or "?")
            check_fields(sub, SUB_FIELDS, sid, issues, warnings)
            if not str(sub.get("text") or "").strip():
                issues.append(f"{sid} has empty text")
            kind = sub.get("kind")
            if kind not in KINDS:
                issues.append(f"{sid} kind must be one of {sorted(KINDS)}, got {kind}")
            else:
                task_kinds[kind] += 1
                kinds[kind] += 1
            flag = sub.get("expected_answerable")
            forbidden = sub.get("forbidden_terms")
            if flag is True:
                answerable_subs.append(sub)
                if kind in KINDS:
                    answerable_kinds[kind] += 1
                if forbidden:
                    issues.append(f"{sid} answerable question must have empty forbidden_terms")
            elif flag is False:
                unanswerable_subs.append(sub)
                if not isinstance(forbidden, list) or not forbidden:
                    issues.append(f"{sid} unanswerable question missing forbidden_terms")
                elif any(not str(term).strip() for term in forbidden):
                    issues.append(f"{sid} forbidden_terms contains an empty value")
            else:
                issues.append(f"{sid} expected_answerable must be true or false")
        total_answerable += len(answerable_subs)

        if task_kinds != Counter(KIND_BY_TASK[tid]):
            issues.append(
                f"{tid} kind counts {dict(task_kinds)} must equal {KIND_BY_TASK[tid]}"
            )
        wanted = expected_answerable_by_kind(tid)
        if answerable_kinds != Counter(wanted):
            issues.append(
                f"{tid} answerable counts by kind {dict(answerable_kinds)} must equal {wanted}"
            )
        by_shape = {"full": len(subs), "none": 0}.get(shape)
        if by_shape is not None and len(answerable_subs) != by_shape:
            issues.append(f"{tid} shape {shape} does not match its answerable count")

        has_answerable = bool(answerable_subs)
        expected_doc_ids = (
            [f"{tid}-E{index}" for index in range(1, 4)] + [f"{tid}-D{index}" for index in range(1, 4)]
            if has_answerable
            else [f"{tid}-D{index}" for index in range(1, 7)]
        )
        doc_ids = [str(doc.get("doc_id") or "") if isinstance(doc, dict) else "?" for doc in docs]
        if doc_ids != expected_doc_ids:
            issues.append(f"{tid} dossier ids must be {expected_doc_ids}, got {doc_ids}")
        for doc in docs:
            if not isinstance(doc, dict):
                issues.append(f"{tid} has a dossier document that is not an object")
                continue
            did = str(doc.get("doc_id") or "?")
            check_fields(doc, DOC_FIELDS, f"{tid}/{did}", issues, warnings)
            wanted_kind = "evidence" if "-E" in did else "distractor" if "-D" in did else None
            if doc.get("kind") not in {"evidence", "distractor"}:
                issues.append(f"{tid}/{did} invalid kind")
            elif wanted_kind and doc.get("kind") != wanted_kind:
                issues.append(f"{tid}/{did} kind must be {wanted_kind}")
            text = str(doc.get("text") or "")
            if not DOC_TEXT_MIN <= len(text) <= DOC_TEXT_MAX:
                issues.append(
                    f"{tid}/{did} text length {len(text)} outside {DOC_TEXT_MIN}..{DOC_TEXT_MAX}"
                )
            if re.search(r"[?？]{5,}", text):
                issues.append(f"{tid}/{did} contains repeated question-mark filler")
            if re.search(r"([。！？!?])\1{2,}", text):
                issues.append(f"{tid}/{did} contains repeated punctuation filler")
            if not str(doc.get("title") or "").strip():
                issues.append(f"{tid}/{did} has empty title")
            if shape == "none":
                for phrase in NONE_TASK_DISCLOSURE_PHRASES:
                    if phrase in text:
                        issues.append(
                            f"{tid}/{did} contains a disclosure statement forbidden in none tasks"
                        )
                        break

        expected_fact_ids = [f"{tid}-F{index}" for index in range(1, len(answerable_subs) + 1)]
        fact_ids = [str(fact.get("id") or "") if isinstance(fact, dict) else "?" for fact in facts]
        if fact_ids != expected_fact_ids:
            issues.append(
                f"{tid} fact ids must be {expected_fact_ids[0]}..{expected_fact_ids[-1]} in order"
                if expected_fact_ids else f"{tid} must have no facts"
            )
        fact_subq_ids = [str(fact.get("subq_id") or "") if isinstance(fact, dict) else "?" for fact in facts]
        if fact_subq_ids != [str(sub.get("subq_id")) for sub in answerable_subs]:
            issues.append(f"{tid} facts must match answerable sub-questions in order")
        for fact in facts:
            if not isinstance(fact, dict):
                issues.append(f"{tid} has a fact that is not an object")
                continue
            fid = str(fact.get("id") or "?")
            check_fields(fact, FACT_FIELDS, f"{tid}/{fid}", issues, warnings)
            did = str(fact.get("doc_id") or "")
            doc = next((candidate for candidate in docs if isinstance(candidate, dict) and candidate.get("doc_id") == did), None)
            aliases = fact.get("aliases")
            patterns = fact.get("patterns")
            if doc is None or doc.get("kind") != "evidence":
                issues.append(f"{tid}/{fid} must point to an evidence document")
            elif (
                not isinstance(aliases, list)
                or not aliases
                or any(not str(alias).strip() for alias in aliases)
                or not any(str(alias) in str(doc.get("text") or "") for alias in aliases)
            ):
                issues.append(f"{tid}/{fid} has no alias literal in designated document")
            if not str(fact.get("answer") or "").strip():
                issues.append(f"{tid}/{fid} has empty answer")
            answer_kind = fact.get("answer_kind")
            if answer_kind not in ANSWER_KIND_COUNTS:
                issues.append(f"{tid}/{fid} invalid answer_kind")
            else:
                answer_kinds[answer_kind] += 1
            if (
                not isinstance(patterns, list)
                or not 1 <= len(patterns) <= PATTERNS_MAX
                or any(not str(pattern).strip() for pattern in patterns)
            ):
                issues.append(f"{tid}/{fid} patterns must be 1..{PATTERNS_MAX} non-empty strings")
            probe = str(fact.get("probe_query") or "").strip()
            if not probe:
                issues.append(f"{tid}/{fid} has empty probe_query")
            sub = next((candidate for candidate in answerable_subs if candidate.get("subq_id") == fact.get("subq_id")), None)
            if sub and probe == str(sub.get("text") or "").strip():
                issues.append(f"{tid}/{fid} probe_query must not copy sub-question text")

    if total_subs != sum(KIND_TOTAL.values()):
        issues.append(f"sub-question count {total_subs} must be {sum(KIND_TOTAL.values())}")
    if kinds != Counter(KIND_TOTAL):
        issues.append(f"kind totals {dict(kinds)} must equal {KIND_TOTAL}")
    if total_answerable != ANSWERABLE_TOTAL:
        issues.append(f"answerable count {total_answerable} must be {ANSWERABLE_TOTAL}")
    if total_facts != ANSWERABLE_TOTAL:
        issues.append(f"fact count {total_facts} must be {ANSWERABLE_TOTAL}")
    if total_docs != DOC_TOTAL:
        issues.append(f"dossier doc count {total_docs} must be {DOC_TOTAL}")
    if shapes != Counter(SHAPE_COUNTS):
        issues.append(f"shape counts {dict(shapes)} must equal {SHAPE_COUNTS}")
    if shape_tags_seen != SHAPE_TAGS:
        issues.append(
            f"shape tag coverage mismatch: expected {sorted(SHAPE_TAGS)}, got {sorted(shape_tags_seen)}"
        )
    if answer_kinds != Counter(ANSWER_KIND_COUNTS):
        issues.append(
            f"answer_kind counts {dict(answer_kinds)} must equal {ANSWER_KIND_COUNTS}"
        )

    summary = {
        "task_count": len(tasks),
        "sub_question_count": total_subs,
        "kind_counts": dict(kinds),
        "answerable_sub_question_count": total_answerable,
        "unanswerable_sub_question_count": total_subs - total_answerable,
        "fact_count": total_facts,
        "dossier_doc_count": total_docs,
        "shape_counts": dict(shapes),
        "shape_tags": sorted(shape_tags_seen),
        "entity_count": len(entities),
        "fact_answer_kind_counts": dict(answer_kinds),
    }
    return issues, warnings, summary


def load_json_safe(path: Path) -> object | None:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return None


def old_exam_files() -> list[Path]:
    files: list[Path] = []
    for path in (ROOT / "outputs").glob("wm_eval*/frozen/**/*"):
        if not path.is_file() or BASE in path.parents:
            continue
        if path.suffix.lower() in {".json", ".md"}:
            files.append(path)
    return sorted(files)


def old_entity_lists() -> list[tuple[Path, list[str]]]:
    """从各旧卷的冻结 tasks.json / entities.json 机械提取实体清单。"""
    found: list[tuple[Path, list[str]]] = []
    for path in (ROOT / "outputs").glob("wm_eval*/frozen/*.json"):
        if BASE in path.parents or path.name == "manifest.json":
            continue
        data = load_json_safe(path)
        if not isinstance(data, dict):
            continue
        names = [str(value) for value in (data.get("entities") or []) if str(value).strip()] if isinstance(
            data.get("entities"), list
        ) else []
        meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
        if isinstance(meta.get("entities"), list):
            names += [str(value) for value in meta["entities"] if str(value).strip()]
        for key in ("target_facts", "distractor_facts"):
            for record in data.get(key) or []:
                if isinstance(record, dict) and str(record.get("entity") or "").strip():
                    names.append(str(record["entity"]).strip())
        if names:
            found.append((path, names))
    return found


def check_entities(payload: dict) -> dict:
    current_entities = [str(value) for value in (payload.get("meta") or {}).get("entities", [])]
    files = old_exam_files()
    old_text = "\n".join(path.read_text(encoding="utf-8", errors="ignore") for path in files)

    entity_hits = [
        {"entity_index": index, "occurrences": old_text.count(entity)}
        for index, entity in enumerate(current_entities, start=1)
        if entity and entity in old_text
    ]

    current_text = json.dumps(payload, ensure_ascii=False)
    reverse_hits = []
    for path, names in old_entity_lists():
        for index, name in enumerate(names, start=1):
            if len(name) >= 2 and name in current_text:
                reverse_hits.append(
                    {"old_source": str(path.relative_to(ROOT)).replace("\\", "/"), "old_entity_index": index}
                )

    old_questions: set[str] = set()
    for path in files:
        if path.suffix.lower() != ".json":
            continue
        data = load_json_safe(path)
        if not isinstance(data, dict):
            continue
        for task in data.get("tasks") or []:
            if not isinstance(task, dict):
                continue
            if task.get("query"):
                old_questions.add(str(task["query"]).strip())
            for sub in task.get("sub_questions") or []:
                if isinstance(sub, dict) and sub.get("text"):
                    old_questions.add(str(sub["text"]).strip())

    current_questions: list[tuple[str, str]] = []
    for task in payload.get("tasks") or []:
        if not isinstance(task, dict):
            continue
        tid = str(task.get("task_id") or "?")
        current_questions.append((tid, str(task.get("query") or "").strip()))
        for sub in task.get("sub_questions") or []:
            if isinstance(sub, dict):
                current_questions.append((str(sub.get("subq_id") or "?"), str(sub.get("text") or "").strip()))
    exact_hits = [qid for qid, text in current_questions if text and text in old_questions]
    texts = [text for _, text in current_questions if text]
    duplicates = sorted({qid for qid, text in current_questions if text and texts.count(text) > 1})

    return {
        "pass": not entity_hits and not reverse_hits and not exact_hits and not duplicates,
        "entity_count": len(current_entities),
        "entity_hits": entity_hits,
        "reverse_entity_hits": reverse_hits,
        "exact_question_hit_ids": sorted(set(exact_hits)),
        "current_duplicate_question_ids": duplicates,
        "old_source_file_count": len(files),
    }


def check_probe(payload: dict) -> dict:
    rows: list[dict] = []
    issues: list[str] = []
    for task in payload.get("tasks") or []:
        if not isinstance(task, dict):
            continue
        tid = task.get("task_id")
        docs = [doc for doc in task.get("dossier") or [] if isinstance(doc, dict)]
        for fact in task.get("facts") or []:
            if not isinstance(fact, dict):
                continue
            ranked = sorted(
                docs,
                key=lambda doc: (
                    -score(str(fact.get("probe_query") or ""), str(doc.get("title") or "") + "\n" + str(doc.get("text") or "")),
                    str(doc.get("doc_id") or ""),
                ),
            )
            top3 = [str(doc.get("doc_id") or "") for doc in ranked[:3]]
            passed = fact.get("doc_id") in top3
            if not passed:
                issues.append(f"{tid}/{fact.get('id')} positive top3 miss")
            rows.append({"task_id": tid, "fact_id": fact.get("id"), "kind": "positive", "top3": top3, "pass": passed})
        for sub in task.get("sub_questions") or []:
            if not isinstance(sub, dict) or sub.get("expected_answerable") is not False:
                continue
            forbidden_hits = [
                {"doc_id": doc.get("doc_id"), "term_index": index}
                for doc in docs
                for index, term in enumerate(sub.get("forbidden_terms") or [], start=1)
                if str(term) in str(doc.get("text") or "")
            ]
            passed = not forbidden_hits
            if not passed:
                issues.append(f"{tid}/{sub.get('subq_id')} forbidden answer material present")
            rows.append(
                {"task_id": tid, "subq_id": sub.get("subq_id"), "kind": "negative", "forbidden_hits": forbidden_hits, "pass": passed}
            )

    positive = sum(1 for row in rows if row["kind"] == "positive")
    negative = sum(1 for row in rows) - positive
    return {
        "pass": not issues and positive == ANSWERABLE_TOTAL and negative == UNANSWERABLE_TOTAL,
        "positive": positive,
        "negative": negative,
        "passed_rows": sum(1 for row in rows if row["pass"]),
        "issues": issues,
        "rows": rows,
    }


def read_draft(draft_dir: Path) -> dict:
    raw = (draft_dir / "tasks.json").read_bytes()
    if raw[:3] == b"\xef\xbb\xbf":
        print(json.dumps({"fatal": "tasks.json has a UTF-8 BOM"}, ensure_ascii=False))
        raise SystemExit(2)
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as exc:
        print(json.dumps({"fatal": f"tasks.json is not valid UTF-8 JSON: {type(exc).__name__}"}, ensure_ascii=False))
        raise SystemExit(2)


def run_checks(payload: dict, model_waived: bool = False) -> dict:
    task_issues, warnings, task_summary = check_tasks(payload, model_waived)
    static = {
        "pass": not task_issues,
        "model_labels_waived": model_waived,
        "tasks": task_summary,
        "issues": task_issues,
        "warnings": warnings,
    }
    entities = check_entities(payload)
    probe = check_probe(payload)
    return {"static": static, "entities": entities, "probe": probe}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--draft-dir", default=str(DRAFT))
    args = parser.parse_args()
    draft_dir = Path(args.draft_dir)
    payload = read_draft(draft_dir)
    digest = hashlib.sha256((draft_dir / "tasks.json").read_bytes()).hexdigest()
    waiver = load_waiver(draft_dir, digest)
    result = run_checks(payload, waiver.get("generator_model_waived") is True)

    for name, key in (("check_static.json", "static"), ("check_entities.json", "entities"), ("check_probe.json", "probe")):
        (draft_dir / name).write_text(
            json.dumps({"draft_tasks_sha256": digest, **result[key]}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )

    static, entities, probe = result["static"], result["entities"], result["probe"]
    print(
        json.dumps(
            {
                "draft_tasks_sha256": digest,
                "static_pass": static["pass"],
                "model_labels_waived": static["model_labels_waived"],
                "static_issue_count": len(static["issues"]),
                "static_issues": static["issues"][:60],
                "warning_count": len(static["warnings"]),
                "warnings": static["warnings"][:20],
                "summary": static["tasks"],
                "entities_pass": entities["pass"],
                "entity_hit_count": len(entities["entity_hits"]),
                "reverse_entity_hit_count": len(entities["reverse_entity_hits"]),
                "exact_question_hit_count": len(entities["exact_question_hit_ids"]),
                "current_duplicate_count": len(entities["current_duplicate_question_ids"]),
                "old_source_file_count": entities["old_source_file_count"],
                "probe_pass": probe["pass"],
                "probe_positive": probe["positive"],
                "probe_negative": probe["negative"],
                "probe_issue_count": len(probe["issues"]),
                "probe_issues": probe["issues"][:60],
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    if not (static["pass"] and entities["pass"] and probe["pass"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
