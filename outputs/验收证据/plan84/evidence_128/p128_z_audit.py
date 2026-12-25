# -*- coding: utf-8 -*-
"""plan/81 第 3 节“提交前审计”：题面实词反查、形状审计、连续说法比对（AGENTS §0.5.7）。

前两项沿用 outputs/memory_eval_v4/scripts/p139_a_audit_product_diff.py 的函数，只把考卷范围
换成全部存档考卷（14 份任务文件）加第 6 版卷（已存档用 frozen，没存档用 draft）。
第三项是新写的：把提示词全文和这次改动的新增行，跟每一份考卷的题面、标准小问逐段比对，
列出连续 4 个字以上相同的片段。

脚本读考卷与代码；终端只输出命中片段（片段来自产品这边的新增文字）、题号和计数，不输出题面。
每个命中片段都要在 --explained 指定的文件里有一句解释，缺一条就算不过。

用法（提交前审工作区相对 HEAD 的改动）：
    .venv/Scripts/python.exe p125_a_audit_product_diff.py --explained audit_overlap_explained.json
提交后复核：
    .venv/Scripts/python.exe p125_a_audit_product_diff.py --range <起点>..HEAD --explained ...
返回码：产品代码有实体命中、代码或提示词里有年份、指标词或指代词、或有片段没解释 → 1。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "outputs" / "memory_eval_v4" / "scripts"))
from p138_c_check_entities import load_entities_with_sources  # noqa: E402
from p139_a_audit_product_diff import PRODUCT_PATHS, _count_hits, added_lines, audit  # noqa: E402

HERE = Path(__file__).resolve().parent
V6_FROZEN = ROOT / "outputs" / "wm_eval_split_v6" / "frozen"
V6_DRAFT = ROOT / "outputs" / "wm_eval_split_v6" / "draft"
TEST_PATHS = ["tests/memory/test_working_memory_answer_coverage.py"]
MIN_OVERLAP = 4


def exam_dirs() -> list[Path]:
    dirs = sorted({path.parent for path in (ROOT / "outputs").glob("wm_eval*/frozen*/tasks.json")})
    dirs += sorted({path.parent for path in (ROOT / "outputs").glob("wm_eval*/frozen*/holdout_tasks.json")})
    dirs.append(V6_FROZEN if (V6_FROZEN / "tasks.json").is_file() else V6_DRAFT)
    return dirs


def label(path: Path) -> str:
    return path.resolve().relative_to(ROOT.resolve()).as_posix()


def short(name: str) -> str:
    """终端里用的短名：wm_eval_partial_v5、wm_eval_long/frozen_holdout。"""
    parts = name.split("/")
    return parts[-2] if parts[-1] == "frozen" else f"{parts[-2]}/{parts[-1]}"


def volume_entities(folder: Path) -> set[str]:
    """实体清单文件、任务里的目标与干扰实体、任务文件里登记的实体名，三路取并集。"""
    entities, _ = load_entities_with_sources(folder)
    for name in ("tasks.json", "holdout_tasks.json"):
        path = folder / name
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            continue
        meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
        for value in list(meta.get("entities") or []) + list(data.get("entities") or []):
            if isinstance(value, str) and value.strip():
                entities.add(value.strip())
    return entities


def exam_questions(folder: Path) -> list[tuple[str, str, str]]:
    """(题号, 字段, 文本)：题面和标准小问。"""
    rows: list[tuple[str, str, str]] = []
    for name in ("tasks.json", "holdout_tasks.json"):
        path = folder / name
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        tasks = data.get("tasks") if isinstance(data, dict) else data
        for task in tasks or []:
            if not isinstance(task, dict):
                continue
            tid = str(task.get("task_id") or "?")
            if task.get("query"):
                rows.append((tid, "query", str(task["query"])))
            for sub in task.get("sub_questions") or []:
                if isinstance(sub, dict) and sub.get("text"):
                    rows.append((tid, "sub_question", str(sub["text"])))
    return rows


def common_runs(reference: str, text: str, minimum: int = MIN_OVERLAP) -> set[str]:
    """两段文字里连续相同、长度不低于 minimum 的片段。每个起点都往后延伸到最长，再去掉被更长的片段包住的。"""
    a = re.sub(r"\s+", "", reference or "")
    b = re.sub(r"\s+", "", text or "")
    if len(a) < minimum or len(b) < minimum:
        return set()
    starts: dict[str, list[int]] = {}
    for j in range(len(b) - minimum + 1):
        starts.setdefault(b[j : j + minimum], []).append(j)
    found: set[str] = set()
    for i in range(len(a) - minimum + 1):
        best = 0
        for p in starts.get(a[i : i + minimum], ()):
            size = minimum
            while i + size < len(a) and p + size < len(b) and a[i + size] == b[p + size]:
                size += 1
            best = max(best, size)
        if best:
            found.add(a[i : i + best])
    return {part for part in found if not any(part != other and part in other for other in found)}


def overlap_audit(references: dict[str, str], folders: list[Path]) -> dict:
    segments: dict[str, dict] = {}
    for ref_id, ref_text in references.items():
        for folder in folders:
            for tid, _field, text in exam_questions(folder):
                for part in common_runs(ref_text, text):
                    entry = segments.setdefault(part, {"length": len(part), "refs": set(), "exams": {}})
                    entry["refs"].add(ref_id)
                    entry["exams"].setdefault(label(folder), set()).add(tid)
    for entry in segments.values():
        entry["refs"] = sorted(entry["refs"])
        entry["exams"] = {name: sorted(ids) for name, ids in sorted(entry["exams"].items())}
        entry["exam_count"] = sum(len(ids) for ids in entry["exams"].values())
    return dict(sorted(segments.items(), key=lambda item: (-item[1]["length"], item[0])))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--range", default=None, help="如 abc1234..HEAD；默认审工作区相对 HEAD 的改动")
    parser.add_argument("--explained", default=str(HERE / "audit_overlap_explained.json"))
    parser.add_argument("--out", default=str(HERE / "audit_product_diff.json"))
    args = parser.parse_args()

    folders = exam_dirs()
    entities = {label(folder): volume_entities(folder) for folder in folders}
    product_rows = added_lines(PRODUCT_PATHS, args.range)
    test_rows = added_lines(TEST_PATHS, args.range)
    product = audit(product_rows, entities)
    tests = audit(test_rows, entities)

    from gpt_researcher.stages.researcher import _PLAN_COVERAGE_PROMPT

    references = {"prompt:_PLAN_COVERAGE_PROMPT": _PLAN_COVERAGE_PROMPT}
    for row in product_rows + test_rows:
        references[f"{row['file']}:{row['line']}"] = row["text"]
    segments = overlap_audit(references, folders)

    explained_path = Path(args.explained)
    explained = json.loads(explained_path.read_text(encoding="utf-8")) if explained_path.is_file() else {}
    unexplained = [part for part in segments if not str(explained.get(part) or "").strip()]

    compared = {label(folder): len(exam_questions(folder)) for folder in folders}
    result = {
        "range": args.range or "工作区相对 HEAD",
        "min_overlap": MIN_OVERLAP,
        "volumes": {name: len(values) for name, values in entities.items()},
        "question_strings_compared": compared,
        "product": {"added_lines": len(product_rows), **product, "hit_counts": _count_hits(product)},
        "tests": {"added_lines": len(test_rows), **tests, "hit_counts": _count_hits(tests)},
        "overlap_segments": segments,
        "unexplained_segments": unexplained,
    }
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    print(json.dumps({
        "range": result["range"],
        "考卷文件夹数": len(folders),
        "各卷实体数": {name: (values if values else "无实体清单，靠连续说法比对覆盖") for name, values in result["volumes"].items()},
        "各卷比对的主题面和小问数": compared,
        "产品代码": {"新增行": len(product_rows), "命中": result["product"]["hit_counts"]},
        "测试夹具": {"新增行": len(test_rows), "命中": result["tests"]["hit_counts"]},
        "连续相同片段数": len(segments),
        "没解释的片段数": len(unexplained),
    }, ensure_ascii=False, indent=1))
    for section, name in ((product, "产品代码"), (tests, "测试夹具")):
        for key in ("entity_hits", "year_hits", "metric_hits", "pronoun_hits"):
            for hit in section[key]:
                detail = hit.get("entity") or hit.get("word") or str(hit.get("years"))
                print(f"  [{name}] {key} {detail} @ {hit['file']}:{hit['line']}（{hit['kind']}）")
    for part, entry in segments.items():
        print(f"  [连续相同] {entry['length']} 字「{part}」出现在 {entry['exam_count']} 道题："
              f"{ {short(name): len(ids) for name, ids in entry['exams'].items()} }；产品这边：{entry['refs']}")

    counts = result["product"]["hit_counts"]
    failed = (
        counts["实体"] or counts["指标词"] or counts["指代词"]
        or counts["年份（代码或提示词正文，违规）"] or unexplained
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
