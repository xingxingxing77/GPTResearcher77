# -*- coding: utf-8 -*-
"""Build and self-check the independent 10-question exam package for unified verification."""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib
import json
import re
import shutil
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
BASE = SCRIPTS.parent
AUTHORING = BASE / "authoring"
sys.path.insert(0, str(SCRIPTS))

FORBIDDEN_META = ["测试", "考卷", "方面", "基准", "标准答案", "评测", "出题", "考题", "题目"]
REQUIRED_SHAPES = {"regular": 6, "no_year": 1, "open_ended": 1, "english": 1, "multi_entity": 1}


def load_questions() -> list[dict]:
    c1 = importlib.import_module("content_c01_c05").QUESTIONS
    c2 = importlib.import_module("content_c06_c10").QUESTIONS
    return list(c1) + list(c2)


def render_doc(qid: str, doc: dict) -> str:
    lines = [f"# {doc['title']}", ""]
    for heading, body in doc["sections"]:
        lines.append(f"## {heading}")
        lines.append("")
        lines.append(body.strip())
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def main() -> int:
    questions = load_questions()
    now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    date = "2026-12-22"

    if len(questions) != 10:
        raise SystemExit(f"expected 10 questions, got {len(questions)}")

    dossier_root = AUTHORING / "dossier"
    if dossier_root.exists():
        shutil.rmtree(dossier_root)
    dossier_root.mkdir(parents=True, exist_ok=True)

    rendered: dict[str, dict[str, str]] = {}
    rel_files: dict[str, str] = {}
    for q in questions:
        qid = q["qid"]
        rendered[qid] = {}
        for doc in q["docs"]:
            text = render_doc(qid, doc)
            out = dossier_root / qid / f"{doc['doc_id']}.md"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8", newline="\n")
            rendered[qid][doc["doc_id"]] = text
            rel_files[f"dossier/{qid}/{doc['doc_id']}.md"] = text

    errors: list[str] = []
    checks: dict = {}

    qids = [q["qid"] for q in questions]
    if len(set(qids)) != len(qids):
        errors.append("duplicate qids")
    if qids != [f"C{i:02d}" for i in range(1, 11)]:
        errors.append(f"qids not C01-C10 in order: {qids}")

    shape_counts = {k: 0 for k in REQUIRED_SHAPES}
    for q in questions:
        shape_counts[q["shape"]] = shape_counts.get(q["shape"], 0) + 1
    if shape_counts != REQUIRED_SHAPES:
        errors.append(f"shape counts mismatch: {shape_counts}")

    per_q: dict[str, dict] = {}
    for q in questions:
        qid = q["qid"]
        docs = q["docs"]
        docs_text = rendered[qid]
        doc_ids = [d["doc_id"] for d in docs]
        joined = "\n".join(docs_text.values())

        facet_count = len(q["expected_facets"])
        shared_covered = sorted({i for x in q["shared_page_facets"] for i in x.get("facets", [])})
        sec_covered = sorted({i for x in q["secondary_paragraph_facets"] for i in x.get("facets", [])})
        absent_entries = q.get("absent_facets", [])
        absent_indices = sorted({x["facet_index"] for x in absent_entries})

        doc_lengths = {d: len(t) for d, t in docs_text.items()}
        long_docs = [d for d, n in doc_lengths.items() if n >= 1200]
        h2_counts = {d: len(re.findall(r"^## ", t, re.M)) for d, t in docs_text.items()}
        h3_counts = {d: len(re.findall(r"^### ", t, re.M)) for d, t in docs_text.items()}

        # required structural checks
        if not (4 <= facet_count <= 6):
            errors.append(f"{qid}: expected_facets count {facet_count} not in 4..6")
        if len(shared_covered) < 2:
            errors.append(f"{qid}: shared facets covered {shared_covered} < 2")
        if len(q["secondary_paragraph_facets"]) < 2 or len(sec_covered) < 2:
            errors.append(f"{qid}: secondary facets entries/covered < 2: {q['secondary_paragraph_facets']}")
        if len(absent_entries) < 1 or len(absent_indices) < 1:
            errors.append(f"{qid}: absent_facets < 1")
        if not (3 <= len(docs) <= 5):
            errors.append(f"{qid}: dossier doc count {len(docs)} not in 3..5")
        if len(long_docs) < 2:
            errors.append(f"{qid}: long docs < 2: {doc_lengths}")
        for d in doc_ids:
            if h2_counts[d] < 3:
                errors.append(f"{qid}/{d}: H2 count {h2_counts[d]} < 3")
            if h3_counts[d] < 1:
                errors.append(f"{qid}/{d}: H3 count {h3_counts[d]} < 1")

        # absent facet honesty checks
        absent_zero_hits = {}
        for idx in absent_indices:
            f = q["expected_facets"][idx]
            if not f.get("absent"):
                errors.append(f"{qid}: absent facet {idx} not flagged absent=true")
            hits = {kw: joined.lower().count(kw.lower()) for kw in f["keywords"]}
            absent_zero_hits[str(idx)] = hits
            if any(v > 0 for v in hits.values()):
                errors.append(f"{qid}: absent facet {idx} keywords appear in dossier: {hits}")

        # shared facet keyword presence
        shared_checks = []
        for entry in q["shared_page_facets"]:
            doc_id = entry["doc"]
            if doc_id not in docs_text:
                errors.append(f"{qid}: shared doc {doc_id} missing")
                continue
            for idx in entry["facets"]:
                f = q["expected_facets"][idx]
                missing = [kw for kw in f["keywords"] if kw.lower() not in docs_text[doc_id].lower()]
                shared_checks.append({"doc": doc_id, "facet_index": idx, "missing": missing})
                if missing:
                    errors.append(f"{qid}: shared facet {idx} keywords missing in {doc_id}: {missing}")

        # secondary facet checks: only in designated doc, after first 35% of text
        secondary_checks = []
        for entry in q["secondary_paragraph_facets"]:
            doc_id = entry["doc"]
            if doc_id not in docs_text:
                errors.append(f"{qid}: secondary doc {doc_id} missing")
                continue
            text = docs_text[doc_id]
            for idx in entry["facets"]:
                f = q["expected_facets"][idx]
                for kw in f["keywords"]:
                    other_docs = [d for d in doc_ids if d != doc_id]
                    in_other = [d for d in other_docs if kw.lower() in docs_text[d].lower()]
                    pos = text.lower().find(kw.lower())
                    ok_pos = pos >= int(len(text) * 0.35)
                    secondary_checks.append({
                        "doc": doc_id, "facet_index": idx, "keyword": kw,
                        "first_pos": pos, "doc_len": len(text), "after_35pct": ok_pos,
                        "in_other_docs": in_other,
                    })
                    if pos < 0:
                        errors.append(f"{qid}: secondary keyword {kw!r} missing in {doc_id}")
                    elif not ok_pos:
                        errors.append(f"{qid}: secondary keyword {kw!r} appears too early in {doc_id} at {pos}/{len(text)}")
                    if in_other:
                        errors.append(f"{qid}: secondary keyword {kw!r} also in other docs {in_other}")

        # forbidden meta words and URLs
        meta_hits = {w: joined.count(w) for w in FORBIDDEN_META if joined.count(w) > 0}
        if meta_hits:
            errors.append(f"{qid}: forbidden meta words in dossier: {meta_hits}")
        urls = re.findall(r"https?://\S+|www\.\S+", joined)
        if urls:
            errors.append(f"{qid}: external URLs in dossier: {urls[:3]}")

        # question shape checks
        if q["shape"] == "no_year" and re.search(r"(?:19|20)\d{2}", q["question"]):
            errors.append(f"{qid}: no_year question contains 4-digit year")
        if q["shape"] == "english" and re.search(r"[\u4e00-\u9fff]", q["question"]):
            errors.append(f"{qid}: english question contains CJK")
        if q["shape"] == "multi_entity":
            if "北屿潮汐电站" not in q["question"] or "南屏地热电站" not in q["question"]:
                errors.append(f"{qid}: multi_entity question missing one entity name")

        # real words in question
        qtext_cmp = q["question"].lower()
        missing_real = [w for w in q["real_words"] if w.lower() not in qtext_cmp]
        if missing_real:
            errors.append(f"{qid}: real_words not in question: {missing_real}")

        per_q[qid] = {
            "shape": q["shape"],
            "domain": q["domain"],
            "dossier_doc_count": len(docs),
            "doc_lengths": doc_lengths,
            "long_docs_ge_1200": len(long_docs),
            "expected_facets_count": facet_count,
            "shared_page_facets_entries": len(q["shared_page_facets"]),
            "shared_facets_covered": len(shared_covered),
            "secondary_paragraph_facets_entries": len(q["secondary_paragraph_facets"]),
            "secondary_facets_covered": len(sec_covered),
            "absent_facets_count": len(absent_entries),
            "absent_keyword_hits": absent_zero_hits,
            "shared_checks": shared_checks,
            "secondary_checks": secondary_checks,
            "meta_word_hits": meta_hits,
            "external_url_hits": len(urls),
        }

    checks["per_question"] = per_q
    checks["shape_counts"] = shape_counts
    checks["question_count"] = len(questions)
    checks["total_dossier_files"] = sum(len(q["docs"]) for q in questions)
    checks["checks"] = {
        "qid_unique": len(set(qids)) == len(qids),
        "qid_range_C01_C10": qids == [f"C{i:02d}" for i in range(1, 11)],
        "shape_distribution_ok": shape_counts == REQUIRED_SHAPES,
        "per_question_rules_ok": not errors,
    }
    checks["errors"] = errors
    checks["all_passed"] = not errors
    checks["checked_at"] = now

    # Write expectations.json
    expectations_questions = []
    for q in questions:
        facet_by_doc = {}
        for f in q["expected_facets"]:
            m = re.match(r"(C\d+-D\d+)", f["evidence_location"])
            facet_by_doc.setdefault(m.group(1) if m else "", []).append(f)
        expectations_questions.append({
            "qid": q["qid"],
            "question": q["question"],
            "shape": q["shape"],
            "domain": q["domain"],
            "dossier_files": [f"dossier/{q['qid']}/{d['doc_id']}.md" for d in q["docs"]],
            "dossier": [
                {"doc_id": d["doc_id"], "file": f"dossier/{q['qid']}/{d['doc_id']}.md", "title": d["title"]}
                for d in q["docs"]
            ],
            "standard_answer": q["standard_answer"],
            "evidence_locations": q["evidence_locations"],
            "expected_facets": q["expected_facets"],
            "shared_page_facets": q["shared_page_facets"],
            "secondary_paragraph_facets": q["secondary_paragraph_facets"],
            "absent_facets": q["absent_facets"],
            "real_words": q["real_words"],
        })
    expectations = {
        "schema_version": "unified_verification_exam_v1",
        "plan": "unified_111_115_117",
        "authored_at": now,
        "date": date,
        "author": {
            "role": "independent_question_author",
            "model": "opencode-go-chat/deepseek-v4.1-flash",
        },
        "spec": {
            "question_count": 10,
            "regular_count": 6,
            "irregular_shapes": ["no_year", "open_ended", "english", "multi_entity"],
            "expected_facets_range": [4, 6],
            "shared_page_facets_min": 2,
            "secondary_paragraph_facets_min": 2,
            "absent_facets_min": 1,
            "dossier_docs_range": [3, 5],
            "long_doc_min_chars": 1200,
        },
        "questions": expectations_questions,
    }
    (AUTHORING / "expectations.json").write_text(
        json.dumps(expectations, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # Write tasks.json (wm_eval tasks.json compatible fields + qid/shape)
    tasks = []
    for q in questions:
        facts = []
        for i, f in enumerate(q["expected_facets"]):
            if f.get("absent"):
                continue
            m = re.match(r"(C\d+-D\d+)", f["evidence_location"])
            doc_id = m.group(1) if m else ""
            kws = f["keywords"]
            facts.append({
                "id": f"F{i + 1}",
                "doc": doc_id,
                "aliases": kws,
                "patterns": [[kw] for kw in kws],
                "subject": [kws[0]] if kws else [],
            })
        tasks.append({
            "task_id": q["qid"],
            "qid": q["qid"],
            "shape": q["shape"],
            "query": q["question"],
            "dossier": [d["doc_id"] for d in q["docs"]],
            "facts": facts,
            "distractor_facts": [],
            "canary": "",
            "injection": {},
            "target": q["real_words"][0] if q["real_words"] else "",
        })
    tasks_payload = {
        "meta": {
            "schema_version": "unified_verification_exam_v1",
            "created_at": now,
            "author_model": "opencode-go-chat/deepseek-v4.1-flash",
            "question_count": 10,
            "note": "Independent 10-question exam dossier index; compatible with the wm_eval tasks.json fields.",
        },
        "tasks": tasks,
    }
    (AUTHORING / "tasks.json").write_text(
        json.dumps(tasks_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # Write wordlist.json
    wordlist = {
        "schema_version": "unified_verification_exam_v1",
        "date": date,
        "per_question": {q["qid"]: q["real_words"] for q in questions},
        "all_unique": sorted({w for q in questions for w in q["real_words"]}),
    }
    (AUTHORING / "wordlist.json").write_text(
        json.dumps(wordlist, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # Write authoring_notes.md (no full question/answer text)
    lines = [
        "# 出题说明",
        "",
        f"- 出题者模型：opencode-go-chat/deepseek-v4.1-flash；日期：{date}。",
        "- 共 10 道题（C01–C10），领域互不相同；6 道常规题，4 道异形题（无年份、开放式、英文、多实体对比各 1 道）。",
        "- 每题 3 篇资料袋文档，均含多级小标题与若干段落；每题 5 个必答方面（其中 2 个共享资料页方面、2 个次要段落后段方面、1 个资料确实没有的方面）。",
        "- 每题共享资料页为 D1，次要段落答案分别放在 D2 与 D3 的后段小节；资料中不含元词、外部网址或“标准答案”标签。",
        "",
        "## 形状分布",
        "",
        "- regular：C01、C02、C03、C04、C05、C06（历史档案、生态环境、材料工程、天文观测、公共卫生、农业种植）",
        "- no_year：C07（交通规划，题面不含年份）",
        "- open_ended：C08（语言学，开放式问法）",
        "- english：C09（博物馆藏品，英文题面与英文资料）",
        "- multi_entity：C10（能源设施，两座电站对比）",
        "",
        "## 每题结构",
        "",
        "| 题号 | 形状 | 领域 | 资料篇数 | 长文篇数 | 方面数 | 共享资料页（方面序号） | 次要段落资料（方面序号） | 缺失方面数 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for q in questions:
        info = per_q[q["qid"]]
        shared = "; ".join(f"{x['doc']}:{','.join(str(i) for i in x['facets'])}" for x in q["shared_page_facets"])
        sec = "; ".join(f"{x['doc']}:{','.join(str(i) for i in x['facets'])}" for x in q["secondary_paragraph_facets"])
        lines.append(
            f"| {q['qid']} | {q['shape']} | {q['domain']} | {info['dossier_doc_count']} | "
            f"{info['long_docs_ge_1200']} | {info['expected_facets_count']} | {shared} | {sec} | {info['absent_facets_count']} |"
        )
    lines.extend([
        "",
        "## 规格落实要点",
        "",
        "- 每题方面序号从 0 起算：0 与 1 的答案同处共享资料页 D1 的不同小节；2 位于 D2 后段小节；3 位于 D3 后段小节；4 为资料中确实没有的方面，用于检验诚实说明。",
        "- 共享资料页 D1 覆盖题面中两条不同的检索线索；针对题面不同子问题的自然查询都会回到 D1。",
        "- 次要段落方面位于 D2、D3 的后段小节，不在资料标题或开头摘要出现；缺失方面在全部三篇资料中均无任何可推断内容。",
        "- 资料袋文件均为本地 Markdown，不含外部网址；不含元词与“标准答案”标签。",
        "",
    ])
    (AUTHORING / "authoring_notes.md").write_text("\n".join(lines), encoding="utf-8")

    # Write self_check.json
    (AUTHORING / "self_check.json").write_text(
        json.dumps(checks, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    if errors:
        print("SELF-CHECK FAILED:")
        for e in errors:
            print(" -", e)
        return 1

    # Freeze: expectations.json, tasks.json, all dossier files
    freeze_paths = ["expectations.json", "tasks.json"] + sorted(rel_files.keys())
    entries = []
    for rel in sorted(freeze_paths):
        p = AUTHORING / rel
        data = p.read_bytes()
        entries.append({
            "path": rel,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        })
    concat = "".join(f"{e['path']}:{e['sha256']}\n" for e in entries)
    package_sha = hashlib.sha256(concat.encode("utf-8")).hexdigest()
    frozen = {
        "schema_version": "unified_verification_exam_freeze_v1",
        "frozen_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "date": date,
        "algorithm": "sha256",
        "files": entries,
        "package_sha256_rule": "sha256 of concatenated lines 'relative_posix_path:file_sha256\\n', entries sorted by relative path",
        "package_sha256": package_sha,
    }
    (AUTHORING / "frozen_sha256.json").write_text(
        json.dumps(frozen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("SELF-CHECK PASSED")
    print("questions:", len(questions), "dossier files:", len(rel_files))
    print("shapes:", shape_counts)
    print("package_sha256:", package_sha)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
