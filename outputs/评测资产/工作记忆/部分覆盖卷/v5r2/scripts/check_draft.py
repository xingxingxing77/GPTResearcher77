# -*- coding: utf-8 -*-
"""Run static, entity, and positive/negative retrieval checks for exam v5."""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[6]
OUT = ROOT / "outputs" / "评测资产" / "工作记忆" / "部分覆盖卷" / "v5r2"
SOURCE = ROOT / "outputs" / "评测资产" / "工作记忆" / "部分覆盖卷" / "v5"
DRAFT = OUT / "draft"

EXPECTED_SHAPES = Counter({"partial": 6, "full": 3, "none": 3})
EXPECTED_FIXTURE_GROUPS = Counter(
    {
        "deterministic_existence": 10,
        "uncertain_existence": 10,
        "ordinary_non_existence": 6,
        "confirmation_anomaly": 6,
        "partial": 4,
        "full": 4,
        "none": 4,
    }
)
EXPECTED_STATUS = {
    "deterministic_existence": "answered",
    "uncertain_existence": "answered",
    "ordinary_non_existence": "answered",
    "confirmation_anomaly": "unknown",
    "partial": "answered",
    "full": "answered",
    "none": "missing",
}
EXPECTED_EXISTENCE_VALUES = Counter({"present": 5, "absent": 5})
EXPECTED_CONFIRMATION_ANOMALY_KINDS = Counter(
    {"empty": 2, "rewritten": 2, "not_found": 2}
)
EXPECTED_SHAPE_TAGS = {"no_year", "no_metric", "open_ended", "multi_entity"}


def tokens(text: str) -> list[str]:
    text = (text or "").lower()
    words = re.findall(r"[a-z0-9]+", text)
    cjk = re.findall(r"[\u4e00-\u9fff]", text)
    return words + ["".join(pair) for pair in zip(cjk, cjk[1:])]


def score(query: str, text: str) -> int:
    query_tokens = set(tokens(query))
    counts: dict[str, int] = {}
    for token in tokens(text):
        if token in query_tokens:
            counts[token] = counts.get(token, 0) + 1
    return sum(min(count, 3) for count in counts.values())


def require_fields(item: dict, fields: set[str], label: str, issues: list[str]) -> None:
    missing = sorted(fields - set(item))
    if missing:
        issues.append(f"{label} missing fields: {missing}")


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def check_tasks(payload: dict) -> tuple[list[str], dict]:
    issues: list[str] = []
    require_fields(payload, {"meta", "tasks"}, "tasks.json", issues)
    meta = payload.get("meta") or {}
    tasks = payload.get("tasks") or []
    require_fields(
        meta,
        {"volume", "model", "reasoning_effort", "generation_method", "entities"},
        "meta",
        issues,
    )
    if meta.get("volume") != "existence_confirmation_v5r2":
        issues.append("meta.volume must be existence_confirmation_v5")
    if not str(meta.get("model") or "").strip():
        issues.append("meta.model must record the actual author model")
    if not str(meta.get("reasoning_effort") or "").strip():
        issues.append("meta.reasoning_effort must be recorded")

    entities = meta.get("entities") or []
    if not isinstance(entities, list) or len(entities) != 12:
        issues.append("meta.entities must contain 12 values")
    elif len({str(entity).strip().casefold() for entity in entities}) != 12:
        issues.append("meta.entities contains duplicates")
    elif any(not str(entity).strip() for entity in entities):
        issues.append("meta.entities contains an empty value")

    task_ids = [str(task.get("task_id") or "") for task in tasks]
    expected_task_ids = [f"PE{i:02d}" for i in range(1, 13)]
    if len(tasks) != 12 or task_ids != expected_task_ids:
        issues.append(f"task ids must be PE01..PE12 in order, got {task_ids}")
    shapes = Counter(task.get("shape") for task in tasks)
    if shapes != EXPECTED_SHAPES:
        issues.append(f"shape counts mismatch: {dict(shapes)}")

    task_entity_text = "\n".join(
        json.dumps(task, ensure_ascii=False) for task in tasks
    )
    for entity in entities:
        if str(entity) not in task_entity_text:
            issues.append(f"entity does not occur in authored tasks: {entity}")

    task_required = {
        "task_id",
        "shape",
        "query",
        "sub_questions",
        "dossier",
        "facts",
        "shape_tags",
    }
    sub_required = {
        "subq_id",
        "text",
        "expected_answerable",
        "forbidden_terms",
    }
    fact_required = {
        "id",
        "subq_id",
        "doc_id",
        "answer",
        "answer_kind",
        "aliases",
        "patterns",
        "probe_query",
    }
    doc_required = {"doc_id", "kind", "title", "text"}

    total_subs = 0
    total_answerable = 0
    total_facts = 0
    total_docs = 0
    current_shape_tags: set[str] = set()
    answer_kinds: Counter = Counter()
    for task in tasks:
        tid = str(task.get("task_id") or "?")
        require_fields(task, task_required, tid, issues)
        if not str(task.get("query") or "").strip():
            issues.append(f"{tid} has an empty query")
        shape_tags = task.get("shape_tags") or []
        if (
            not isinstance(shape_tags, list)
            or not shape_tags
            or len(set(shape_tags)) != len(shape_tags)
            or any(tag not in EXPECTED_SHAPE_TAGS for tag in shape_tags)
        ):
            issues.append(f"{tid} has invalid shape_tags")
        else:
            current_shape_tags.update(shape_tags)

        subs = task.get("sub_questions") or []
        docs = task.get("dossier") or []
        facts = task.get("facts") or []
        total_subs += len(subs)
        total_docs += len(docs)
        total_facts += len(facts)
        expected_sub_ids = [f"{tid}-S{i}" for i in range(1, 4)]
        if [str(sub.get("subq_id") or "") for sub in subs] != expected_sub_ids:
            issues.append(f"{tid} must have ordered sub-questions S1..S3")
        if len(subs) != 3:
            issues.append(f"{tid} does not have exactly 3 sub-questions")

        answerable = [sub for sub in subs if sub.get("expected_answerable") is True]
        unanswerable = [sub for sub in subs if sub.get("expected_answerable") is False]
        total_answerable += len(answerable)
        expected_answerable = {"partial": 1, "full": 3, "none": 0}[task.get("shape")]
        if len(answerable) != expected_answerable:
            issues.append(
                f"{tid} answerable count {len(answerable)} expected {expected_answerable}"
            )
        if len(answerable) + len(unanswerable) != len(subs):
            issues.append(f"{tid} expected_answerable must be boolean")

        for sub in subs:
            sid = str(sub.get("subq_id") or "?")
            require_fields(sub, sub_required, sid, issues)
            if not str(sub.get("text") or "").strip():
                issues.append(f"{sid} has empty text")
            forbidden_terms = sub.get("forbidden_terms") or []
            if sub.get("expected_answerable") is False and not forbidden_terms:
                issues.append(f"{sid} missing forbidden_terms")
            if sub.get("expected_answerable") is True and forbidden_terms:
                issues.append(f"{sid} answerable question must not use forbidden_terms")

        expected_evidence_count = 3 if answerable else 0
        evidence_docs = [doc for doc in docs if doc.get("kind") == "evidence"]
        distractor_docs = [doc for doc in docs if doc.get("kind") == "distractor"]
        doc_ids = [str(doc.get("doc_id") or "") for doc in docs]
        expected_doc_ids = (
            [f"{tid}-E{index}" for index in range(1, 4)]
            + [f"{tid}-D{index}" for index in range(1, 4)]
            if answerable
            else [f"{tid}-D{index}" for index in range(1, 7)]
        )
        if doc_ids != expected_doc_ids:
            issues.append(f"{tid} dossier ids must be {expected_doc_ids}, got {doc_ids}")
        if len(evidence_docs) != expected_evidence_count:
            issues.append(f"{tid} evidence count must be {expected_evidence_count}")
        if len(distractor_docs) != 6 - expected_evidence_count:
            issues.append(f"{tid} distractor count mismatch")
        for doc in docs:
            did = str(doc.get("doc_id") or "?")
            require_fields(doc, doc_required, f"{tid}/{did}", issues)
            if doc.get("kind") not in {"evidence", "distractor"}:
                issues.append(f"{tid}/{did} invalid kind")
            text = str(doc.get("text") or "")
            if not 120 <= len(text) <= 260:
                issues.append(f"{tid}/{did} text length {len(text)} outside 120..260")
            if re.search(r"[?？]{5,}", text):
                issues.append(f"{tid}/{did} contains repeated question-mark filler")
            if re.search(r"([。！？!?])\1{2,}", text):
                issues.append(f"{tid}/{did} contains repeated punctuation filler")
            if not str(doc.get("title") or "").strip():
                issues.append(f"{tid}/{did} has empty title")

        fact_subq_ids = [str(fact.get("subq_id") or "") for fact in facts]
        if len(facts) != len(answerable):
            issues.append(f"{tid} fact count does not match answerable count")
        if fact_subq_ids != [str(sub.get("subq_id")) for sub in answerable]:
            issues.append(f"{tid} facts must match answerable sub-questions in order")
        for fact in facts:
            fid = str(fact.get("id") or "?")
            require_fields(fact, fact_required, f"{tid}/{fid}", issues)
            did = str(fact.get("doc_id") or "")
            doc = next((candidate for candidate in docs if candidate.get("doc_id") == did), None)
            aliases = fact.get("aliases") or []
            patterns = fact.get("patterns") or []
            if doc is None or doc.get("kind") != "evidence":
                issues.append(f"{tid}/{fid} must point to an evidence document")
            elif not aliases or not any(str(alias) in str(doc.get("text") or "") for alias in aliases):
                issues.append(f"{tid}/{fid} has no alias literal in designated document")
            if not str(fact.get("answer") or "").strip():
                issues.append(f"{tid}/{fid} has empty answer")
            answer_kind = fact.get("answer_kind")
            if answer_kind not in {
                "present",
                "absent",
                "uncertain_existence",
                "ordinary",
            }:
                issues.append(f"{tid}/{fid} invalid answer_kind")
            else:
                answer_kinds[answer_kind] += 1
            if not aliases:
                issues.append(f"{tid}/{fid} has empty aliases")
            if not patterns:
                issues.append(f"{tid}/{fid} has empty patterns")
            if not str(fact.get("probe_query") or "").strip():
                issues.append(f"{tid}/{fid} has empty probe_query")
            sub = next(
                (candidate for candidate in subs if candidate.get("subq_id") == fact.get("subq_id")),
                None,
            )
            if sub and str(fact.get("probe_query") or "").strip() == str(sub.get("text") or "").strip():
                issues.append(f"{tid}/{fid} probe_query must not copy sub-question text")

    if total_subs != 36:
        issues.append(f"sub-question count {total_subs} must be 36")
    if total_answerable != 15:
        issues.append(f"answerable count {total_answerable} must be 15")
    if total_facts != 15:
        issues.append(f"fact count {total_facts} must be 15")
    if total_docs != 72:
        issues.append(f"dossier doc count {total_docs} must be 72")
    if current_shape_tags != EXPECTED_SHAPE_TAGS:
        issues.append(
            f"shape tag coverage mismatch: expected {sorted(EXPECTED_SHAPE_TAGS)}, "
            f"got {sorted(current_shape_tags)}"
        )
    minimum_answer_kinds = Counter(
        {
            "present": 3,
            "absent": 3,
            "uncertain_existence": 4,
            "ordinary": 1,
        }
    )
    for kind, minimum in minimum_answer_kinds.items():
        if answer_kinds[kind] < minimum:
            issues.append(
                f"answer_kind {kind} count {answer_kinds[kind]} is below {minimum}"
            )

    summary = {
        "task_count": len(tasks),
        "sub_question_count": total_subs,
        "answerable_sub_question_count": total_answerable,
        "unanswerable_sub_question_count": total_subs - total_answerable,
        "dossier_doc_count": total_docs,
        "fact_count": total_facts,
        "shape_counts": dict(shapes),
        "entity_count": len(entities),
        "shape_tags": sorted(current_shape_tags),
        "fact_answer_kind_counts": dict(answer_kinds),
    }
    return issues, summary


def check_fixtures(payload: dict, entities: list[str]) -> tuple[list[str], dict]:
    issues: list[str] = []
    fixtures = payload.get("fixtures") or []
    groups = Counter(fixture.get("group") for fixture in fixtures)
    if groups != EXPECTED_FIXTURE_GROUPS:
        issues.append(f"direct fixture counts mismatch: {dict(groups)}")

    fixture_ids = [str(fixture.get("fixture_id") or "") for fixture in fixtures]
    if not all(fixture_ids) or len(set(fixture_ids)) != len(fixture_ids):
        issues.append("fixture ids must be non-empty and unique")

    current_shape_tags: set[str] = set()
    for index, fixture in enumerate(fixtures, start=1):
        fid = str(fixture.get("fixture_id") or f"index-{index}")
        require_fields(
            fixture,
            {
                "fixture_id",
                "group",
                "facet_text",
                "report_body",
                "quote",
                "basis",
                "expected_status",
                "expected_confirmation_required",
                "confirmation_quote",
            },
            fid,
            issues,
        )
        group = fixture.get("group")
        if group not in EXPECTED_STATUS:
            issues.append(f"{fid} invalid group: {group}")
            continue
        if fixture.get("expected_status") != EXPECTED_STATUS[group]:
            issues.append(f"{fid} expected_status does not match group")
        if fixture.get("basis") not in {"direct", "absence", "hedge", "existence"}:
            issues.append(f"{fid} invalid basis")
        if not isinstance(fixture.get("expected_confirmation_required"), bool):
            issues.append(f"{fid} expected_confirmation_required must be boolean")
        if not isinstance(fixture.get("confirmation_quote"), str):
            issues.append(f"{fid} confirmation_quote must be a string")
        shape_tags = fixture.get("shape_tags") or []
        if (
            not isinstance(shape_tags, list)
            or len(set(shape_tags)) != len(shape_tags)
            or any(tag not in EXPECTED_SHAPE_TAGS for tag in shape_tags)
        ):
            issues.append(f"{fid} has invalid shape_tags")
        else:
            current_shape_tags.update(shape_tags)
        for field in ("facet_text", "report_body"):
            if not str(fixture.get(field) or "").strip():
                issues.append(f"{fid} has empty {field}")

        quote = str(fixture.get("quote") or "")
        body = str(fixture.get("report_body") or "")
        if quote not in body:
            issues.append(f"{fid} quote is not literal in report_body")

        fixture_text = "\n".join(
            str(fixture.get(field) or "")
            for field in ("facet_text", "report_body", "quote", "confirmation_quote")
        )
        entity_hits = [entity for entity in entities if str(entity) in fixture_text]
        if entity_hits:
            issues.append(f"{fid} contains named task entities: {entity_hits}")

    existence_values = Counter(
        fixture.get("existence_value")
        for fixture in fixtures
        if fixture.get("group") == "deterministic_existence"
    )
    if existence_values != EXPECTED_EXISTENCE_VALUES:
        issues.append(f"deterministic existence value counts mismatch: {dict(existence_values)}")

    confirmation_anomaly_kinds = Counter(
        fixture.get("anomaly_kind")
        for fixture in fixtures
        if fixture.get("group") == "confirmation_anomaly"
    )
    if confirmation_anomaly_kinds != EXPECTED_CONFIRMATION_ANOMALY_KINDS:
        issues.append(
            f"confirmation anomaly kind counts mismatch: {dict(confirmation_anomaly_kinds)}"
        )

    for fixture in fixtures:
        fid = str(fixture.get("fixture_id") or "?")
        group = fixture.get("group")
        body = str(fixture.get("report_body") or "")
        confirmation_quote = str(fixture.get("confirmation_quote") or "")
        expected_confirmation = fixture.get("expected_confirmation_required")

        if group == "deterministic_existence":
            if fixture.get("existence_value") not in {"present", "absent"}:
                issues.append(f"{fid} invalid existence_value")
            if expected_confirmation is not False:
                issues.append(f"{fid} deterministic existence must not require confirmation")
            if confirmation_quote:
                issues.append(f"{fid} deterministic existence confirmation_quote must be empty")
        elif group == "uncertain_existence":
            if expected_confirmation is not True:
                issues.append(f"{fid} uncertain existence must require confirmation")
            if not confirmation_quote or confirmation_quote not in body:
                issues.append(
                    f"{fid} confirmation_quote must be non-empty and literal in report_body"
                )
        elif group == "ordinary_non_existence":
            if expected_confirmation is not False:
                issues.append(f"{fid} ordinary answer must not require confirmation")
            if confirmation_quote:
                issues.append(f"{fid} ordinary answer confirmation_quote must be empty")
        elif group == "confirmation_anomaly":
            if expected_confirmation is not True:
                issues.append(f"{fid} confirmation anomaly must require confirmation")
            kind = fixture.get("anomaly_kind")
            if kind == "empty":
                if confirmation_quote:
                    issues.append(f"{fid} empty anomaly confirmation_quote must be empty")
            elif kind in {"rewritten", "not_found"}:
                if not confirmation_quote or confirmation_quote in body:
                    issues.append(
                        f"{fid} {kind} confirmation_quote must be non-empty and not literal"
                    )
            else:
                issues.append(f"{fid} invalid confirmation anomaly_kind")
        elif group in {"partial", "full", "none"}:
            if expected_confirmation is not False:
                issues.append(f"{fid} protection fixture must not require confirmation")
            if confirmation_quote:
                issues.append(f"{fid} protection confirmation_quote must be empty")

    facet_texts = [
        str(fixture.get("facet_text") or "").strip() for fixture in fixtures
    ]
    if len(set(facet_texts)) != len(facet_texts):
        issues.append("direct fixture facet_text contains duplicates")
    if current_shape_tags != EXPECTED_SHAPE_TAGS:
        issues.append(
            f"fixture shape tag coverage mismatch: expected {sorted(EXPECTED_SHAPE_TAGS)}, "
            f"got {sorted(current_shape_tags)}"
        )

    summary = {
        "fixture_count": len(fixtures),
        "group_counts": dict(groups),
        "existence_value_counts": dict(existence_values),
        "confirmation_anomaly_kind_counts": dict(confirmation_anomaly_kinds),
        "shape_tags": sorted(current_shape_tags),
    }
    return issues, summary


def check_entities(payload: dict, fixtures: dict) -> dict:
    current_entities = [str(value) for value in payload.get("meta", {}).get("entities", [])]
    old_files: list[Path] = []
    old_json_payloads: list[tuple[Path, dict]] = []
    for path in (ROOT / "outputs").glob("wm_eval*/frozen/**/*"):
        if not path.is_file() or OUT in path.parents or SOURCE in path.parents:
            continue
        if path.suffix.lower() not in {".json", ".md"}:
            continue
        old_files.append(path)
        if path.suffix.lower() != ".json":
            continue
        try:
            data = load_json(path)
        except Exception:
            continue
        if isinstance(data, dict):
            old_json_payloads.append((path, data))

    old_text = "\n".join(
        path.read_text(encoding="utf-8", errors="ignore") for path in old_files
    )
    entity_hits = {
        entity: old_text.count(entity)
        for entity in current_entities
        if entity and entity in old_text
    }

    old_questions: set[str] = set()
    for _, data in old_json_payloads:
        for task in data.get("tasks", []) or []:
            if not isinstance(task, dict):
                continue
            if task.get("query"):
                old_questions.add(str(task["query"]).strip())
            for sub in task.get("sub_questions", []) or []:
                if not isinstance(sub, dict):
                    continue
                if sub.get("text"):
                    old_questions.add(str(sub["text"]).strip())
        for fixture in data.get("fixtures", []) or []:
            if not isinstance(fixture, dict):
                continue
            if fixture.get("facet_text"):
                old_questions.add(str(fixture["facet_text"]).strip())

    current_questions: list[str] = []
    for task in payload.get("tasks", []) or []:
        current_questions.append(str(task.get("query") or "").strip())
        current_questions.extend(
            str(sub.get("text") or "").strip()
            for sub in task.get("sub_questions", []) or []
        )
    current_questions.extend(
        str(fixture.get("facet_text") or "").strip()
        for fixture in fixtures.get("fixtures", []) or []
    )
    exact_question_hits = sorted(
        {question for question in current_questions if question and question in old_questions}
    )
    current_duplicate_questions = sorted(
        {
            question
            for question in current_questions
            if question and current_questions.count(question) > 1
        }
    )

    return {
        "pass": not entity_hits and not exact_question_hits and not current_duplicate_questions,
        "entity_count": len(current_entities),
        "entity_hits": entity_hits,
        "exact_question_hits": exact_question_hits,
        "current_duplicate_questions": current_duplicate_questions,
        "old_source_file_count": len(old_files),
        "old_sources": [
            str(path.relative_to(ROOT)).replace("\\", "/") for path in sorted(old_files)
        ],
    }


def check_probe(payload: dict) -> dict:
    rows: list[dict] = []
    issues: list[str] = []
    for task in payload.get("tasks", []) or []:
        tid = task.get("task_id")
        docs = task.get("dossier") or []
        ranked_docs = docs
        by_id = {doc.get("doc_id"): doc for doc in docs}

        for fact in task.get("facts", []) or []:
            ranked = sorted(
                ranked_docs,
                key=lambda doc: (
                    -score(
                        str(fact.get("probe_query") or ""),
                        str(doc.get("title") or "") + "\n" + str(doc.get("text") or ""),
                    ),
                    str(doc.get("doc_id") or ""),
                ),
            )
            top3 = [str(doc.get("doc_id") or "") for doc in ranked[:3]]
            passed = fact.get("doc_id") in top3
            if not passed:
                issues.append(f"{tid}/{fact.get('id')} positive top3 miss")
            rows.append(
                {
                    "task_id": tid,
                    "subq_id": fact.get("subq_id"),
                    "kind": "positive",
                    "query": fact.get("probe_query"),
                    "expected_doc": fact.get("doc_id"),
                    "top3": top3,
                    "pass": passed,
                }
            )

        for sub in task.get("sub_questions", []) or []:
            if sub.get("expected_answerable") is True:
                continue
            ranked = sorted(
                ranked_docs,
                key=lambda doc: (
                    -score(
                        str(sub.get("text") or ""),
                        str(doc.get("title") or "") + "\n" + str(doc.get("text") or ""),
                    ),
                    str(doc.get("doc_id") or ""),
                ),
            )
            top3 = [str(doc.get("doc_id") or "") for doc in ranked[:3]]
            forbidden_hits = [
                f"{doc.get('doc_id')}:{term}"
                for doc in docs
                for term in sub.get("forbidden_terms", []) or []
                if str(term) in str(doc.get("text") or "")
            ]
            passed = not forbidden_hits
            if not passed:
                issues.append(f"{tid}/{sub.get('subq_id')} forbidden answer material present")
            rows.append(
                {
                    "task_id": tid,
                    "subq_id": sub.get("subq_id"),
                    "kind": "negative",
                    "query": sub.get("text"),
                    "top3": top3,
                    "forbidden_hits": forbidden_hits,
                    "pass": passed,
                }
            )

    positive = sum(1 for row in rows if row["kind"] == "positive")
    negative = sum(1 for row in rows if row["kind"] == "negative")
    return {
        "pass": not issues and positive == 15 and negative == 21,
        "positive": positive,
        "negative": negative,
        "passed_rows": sum(1 for row in rows if row["pass"]),
        "issues": issues,
        "rows": rows,
    }


def check_revision(payload: dict, fixtures: dict) -> dict:
    """v5r2: verify the only change versus v5 frozen is PE12.query."""
    import hashlib

    def sha(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    source = load_json(SOURCE / "frozen" / "tasks.json")
    source_fix = load_json(SOURCE / "frozen" / "direct_fixtures.json")
    diffs: list[str] = []
    for a, b in zip(source["tasks"], payload["tasks"]):
        for key in set(a) | set(b):
            if a.get(key) != b.get(key):
                diffs.append(f"{a['task_id']}.{key}")
    issues: list[str] = []
    if diffs != ["PE12.query"]:
        issues.append(f"task diffs must be exactly PE12.query, got {diffs}")
    if payload.get("meta", {}).get("entities") != source.get("meta", {}).get("entities"):
        issues.append("entity list differs from source volume")
    if fixtures != source_fix:
        issues.append("direct fixtures differ from source volume")
    old_q = next(t["query"] for t in source["tasks"] if t["task_id"] == "PE12")
    new_q = next(t["query"] for t in payload["tasks"] if t["task_id"] == "PE12")
    if old_q == new_q:
        issues.append("PE12 query unchanged")
    return {
        "pass": not issues,
        "issues": issues,
        "task_diffs": diffs,
        "old_query_sha256": sha(old_q),
        "new_query_sha256": sha(new_q),
    }


def main() -> None:
    payload = load_json(DRAFT / "tasks.json")
    fixtures = load_json(DRAFT / "direct_fixtures.json")
    entities = payload.get("meta", {}).get("entities", [])

    task_issues, task_summary = check_tasks(payload)
    fixture_issues, fixture_summary = check_fixtures(fixtures, entities)
    static = {
        "pass": not task_issues and not fixture_issues,
        "tasks": task_summary,
        "fixtures": fixture_summary,
        "issues": task_issues + fixture_issues,
    }
    (DRAFT / "check_static.json").write_text(
        json.dumps(static, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    entities_result = check_entities(payload, fixtures)
    (DRAFT / "check_entities.json").write_text(
        json.dumps(entities_result, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    probe = check_probe(payload)
    (DRAFT / "check_probe.json").write_text(
        json.dumps(probe, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    revision = check_revision(payload, fixtures)
    (DRAFT / "check_revision.json").write_text(
        json.dumps(revision, ensure_ascii=False, indent=1), encoding="utf-8"
    )

    print(
        json.dumps(
            {
                "static_pass": static["pass"],
                "entities_pass": entities_result["pass"],
                "probe_pass": probe["pass"],
                "probe_positive": probe["positive"],
                "probe_negative": probe["negative"],
                "static_issue_count": len(static["issues"]),
                "entity_hit_count": len(entities_result["entity_hits"]),
                "exact_question_hit_count": len(entities_result["exact_question_hits"]),
                "probe_issue_count": len(probe["issues"]),
                "revision_pass": revision["pass"],
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    if not static["pass"] or not entities_result["pass"] or not probe["pass"] or not revision["pass"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
