# -*- coding: utf-8 -*-
"""plan/81 新卷验收：把四位子代理的对号和盲评结果合成最终结论（不调用模型）。

输入（都在本证据目录）：
- mapping/mapping_input.json：题目和小问、产品拆出的小问
- mapping/mapping_a.json、mapping_b.json：两位对号员的结论
- pipeline_eval/p81_v6_glm/ratings_input.json：报告正文和小问
- pipeline_eval/p81_v6_glm/ratings_a.json、ratings_b.json：两位盲评员的结论

第一步（--stage prepare）：逐条比较两位的结论，列出不一致的条目，写成
mapping_disputes.json 和 ratings_disputes.json，交给第三位裁定者。
第二步（--stage finalize）：读第三位的 mapping_c.json / ratings_c.json，和两位一致的条目
合成最终结论，写 mapping/p81_v6_glm.json 和 pipeline_eval/p81_v6_glm/evaluator_results.json。
没有争议时第一步就直接写最终结论，第二步不用跑。

终端只打印条数，不打印题面。
用法：
    .venv/Scripts/python.exe p125_o_assemble_v6.py --stage prepare|finalize
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAPPING = HERE / "mapping"
EVAL = HERE / "pipeline_eval" / "p81_v6_glm"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def key(row: dict) -> str:
    return f"{row.get('task_id')}|{row.get('subq_id')}"


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def expected_keys(inputs: list[dict]) -> list[str]:
    return [f"{task['task_id']}|{sub['subq_id']}" for task in inputs for sub in task["sub_questions"]]


def finalize(name: str, inputs: list[dict], a_rows: list[dict], b_rows: list[dict], c_rows: list[dict], value_of) -> dict:
    expected = expected_keys(inputs)
    by_a = {key(row): value_of(row) for row in a_rows}
    by_b = {key(row): value_of(row) for row in b_rows}
    by_c = {key(row): value_of(row) for row in c_rows}
    consensus = {}
    for item in expected:
        consensus[item] = by_a.get(item) if by_a.get(item) == by_b.get(item) else by_c.get(item)
    return {
        "model": "session subagents (model recorded by each agent, not restricted per user ruling 2026-12-12/13)",
        "identity_source": "each subagent's own report; not a cloud evaluator",
        "method": "两位互不通气的子代理各看一遍，结论不同交第三位子代理裁定",
        "summary": {
            "sub_questions": len(expected),
            "rater_a_complete": sum(1 for item in expected if by_a.get(item) is not None),
            "rater_b_complete": sum(1 for item in expected if by_b.get(item) is not None),
            "agreement": sum(1 for item in expected if by_a.get(item) == by_b.get(item)),
            "disagreement_count": sum(1 for item in expected if by_a.get(item) != by_b.get(item)),
            "consensus_complete": sum(1 for item in expected if consensus.get(item) is not None),
            "consensus": consensus,
        },
        "rater_a_rows": a_rows,
        "rater_b_rows": b_rows,
        "adjudication_rows": c_rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", choices=["prepare", "finalize"], required=True)
    args = parser.parse_args()

    mapping_inputs = load(MAPPING / "mapping_input.json")
    ratings_inputs = load(EVAL / "ratings_input.json")
    mapping_expected = expected_keys(mapping_inputs)
    ratings_expected = expected_keys(ratings_inputs)

    mapping_a = load(MAPPING / "mapping_a.json")["mappings"]
    mapping_b = load(MAPPING / "mapping_b.json")["mappings"]
    ratings_a = load(EVAL / "ratings_a.json")["ratings"]
    ratings_b = load(EVAL / "ratings_b.json")["ratings"]

    map_a = {key(row): sorted(int(i) for i in (row.get("facet_indexes") or [])) for row in mapping_a}
    map_b = {key(row): sorted(int(i) for i in (row.get("facet_indexes") or [])) for row in mapping_b}
    rate_a = {key(row): row.get("answered") for row in ratings_a}
    rate_b = {key(row): row.get("answered") for row in ratings_b}

    mapping_disputes = [item for item in mapping_expected if map_a.get(item) != map_b.get(item)]
    ratings_disputes = [item for item in ratings_expected if rate_a.get(item) != rate_b.get(item)]

    if args.stage == "prepare":
        map_by_task = {task["task_id"]: task for task in mapping_inputs}
        dispute_rows = []
        for item in mapping_disputes:
            task_id, subq_id = item.split("|", 1)
            task = map_by_task[task_id]
            subq = next(row for row in task["sub_questions"] if row["subq_id"] == subq_id)
            dispute_rows.append(
                {
                    "task_id": task_id,
                    "subq_id": subq_id,
                    "subq_text": subq["text"],
                    "facets": task["facets"],
                    "rater_a": map_a.get(item),
                    "rater_b": map_b.get(item),
                }
            )
        write_json(MAPPING / "mapping_disputes.json", {"disputes": dispute_rows})

        rate_by_task = {task["task_id"]: task for task in ratings_inputs}
        rate_rows = []
        for item in ratings_disputes:
            task_id, subq_id = item.split("|", 1)
            task = rate_by_task[task_id]
            subq = next(row for row in task["sub_questions"] if row["subq_id"] == subq_id)
            rate_rows.append(
                {
                    "task_id": task_id,
                    "subq_id": subq_id,
                    "subq_text": subq["text"],
                    "report_body": task["report_body"],
                    "rater_a": rate_a.get(item),
                    "rater_b": rate_b.get(item),
                }
            )
        write_json(EVAL / "ratings_disputes.json", {"disputes": rate_rows})

        print(json.dumps({
            "stage": "prepare",
            "mapping_complete": [len(map_a), len(map_b)],
            "mapping_expected": len(mapping_expected),
            "mapping_disputes": len(mapping_disputes),
            "ratings_complete": [len(rate_a), len(rate_b)],
            "ratings_expected": len(ratings_expected),
            "ratings_disputes": len(ratings_disputes),
        }, ensure_ascii=False, indent=1))

        if not mapping_disputes and not ratings_disputes:
            return run_finalize(mapping_inputs, ratings_inputs, mapping_a, mapping_b, [], ratings_a, ratings_b, [])
        return 0

    mapping_c = load(MAPPING / "mapping_c.json")["mappings"] if (MAPPING / "mapping_c.json").is_file() else []
    ratings_c = load(EVAL / "ratings_c.json")["ratings"] if (EVAL / "ratings_c.json").is_file() else []
    return run_finalize(mapping_inputs, ratings_inputs, mapping_a, mapping_b, mapping_c, ratings_a, ratings_b, ratings_c)


def run_finalize(mapping_inputs, ratings_inputs, mapping_a, mapping_b, mapping_c, ratings_a, ratings_b, ratings_c) -> int:
    mapping_result = finalize(
        "mapping", mapping_inputs, mapping_a, mapping_b, mapping_c,
        lambda row: sorted(int(i) for i in (row.get("facet_indexes") or [])),
    )
    ratings_result = finalize(
        "ratings", ratings_inputs, ratings_a, ratings_b, ratings_c,
        lambda row: row.get("answered"),
    )
    write_json(MAPPING / "p81_v6_glm.json", mapping_result)
    write_json(EVAL / "evaluator_results.json", ratings_result)
    print(json.dumps({
        "stage": "finalize",
        "mapping": mapping_result["summary"],
        "ratings": ratings_result["summary"],
    }, ensure_ascii=False, indent=1))
    ok = (
        mapping_result["summary"]["consensus_complete"] == mapping_result["summary"]["sub_questions"]
        and ratings_result["summary"]["consensus_complete"] == ratings_result["summary"]["sub_questions"]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
