# -*- coding: utf-8 -*-
"""plan/82 旧卷验收：合成两位对号员和两位盲评员的结论（不调用模型）。

输入：mapping/mapping_input.json、mapping_a/b.json；pipeline_eval/p81_v5_plan82 下的
ratings_input.json、ratings_a/b.json。两位结论不同时，和 v6 一样交第三位裁定；
本脚本先给出 prepare（有争议时写 disputes 文件）和 finalize（合成 consensus）。
终端只打印条数。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAPPING = HERE / "mapping"
EVAL = HERE / "pipeline_eval" / "p81_v5_plan82"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def key(row: dict) -> str:
    return f"{row.get('task_id')}|{row.get('subq_id')}"


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def expected_keys(inputs: list[dict]) -> list[str]:
    return [f"{task['task_id']}|{sub['subq_id']}" for task in inputs for sub in task["sub_questions"]]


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
        print(json.dumps({
            "mapping_complete": [len(map_a), len(map_b)],
            "mapping_expected": len(mapping_expected),
            "mapping_disputes": len(mapping_disputes),
            "ratings_complete": [len(rate_a), len(rate_b)],
            "ratings_expected": len(ratings_expected),
            "ratings_disputes": len(ratings_disputes),
        }, ensure_ascii=False, indent=1))
        if mapping_disputes or ratings_disputes:
            map_by_task = {task["task_id"]: task for task in mapping_inputs}
            rate_by_task = {task["task_id"]: task for task in ratings_inputs}
            write_json(MAPPING / "mapping_disputes.json", {"disputes": [
                {
                    "task_id": item.split("|", 1)[0],
                    "subq_id": item.split("|", 1)[1],
                    "subq_text": next(
                        s["text"] for s in map_by_task[item.split("|", 1)[0]]["sub_questions"]
                        if s["subq_id"] == item.split("|", 1)[1]
                    ),
                    "facets": map_by_task[item.split("|", 1)[0]]["facets"],
                    "rater_a": map_a.get(item),
                    "rater_b": map_b.get(item),
                }
                for item in mapping_disputes
            ]})
            write_json(EVAL / "ratings_disputes.json", {"disputes": [
                {
                    "task_id": item.split("|", 1)[0],
                    "subq_id": item.split("|", 1)[1],
                    "subq_text": next(
                        s["text"] for s in rate_by_task[item.split("|", 1)[0]]["sub_questions"]
                        if s["subq_id"] == item.split("|", 1)[1]
                    ),
                    "report_body": rate_by_task[item.split("|", 1)[0]]["report_body"],
                    "rater_a": rate_a.get(item),
                    "rater_b": rate_b.get(item),
                }
                for item in ratings_disputes
            ]})
            return 0

    mapping_c = load(MAPPING / "mapping_c.json")["mappings"] if (MAPPING / "mapping_c.json").is_file() else []
    ratings_c = load(EVAL / "ratings_c.json")["ratings"] if (EVAL / "ratings_c.json").is_file() else []
    map_c = {key(row): sorted(int(i) for i in (row.get("facet_indexes") or [])) for row in mapping_c}
    rate_c = {key(row): row.get("answered") for row in ratings_c}

    mapping_consensus = {
        item: map_a.get(item) if map_a.get(item) == map_b.get(item) else map_c.get(item)
        for item in mapping_expected
    }
    ratings_consensus = {
        item: rate_a.get(item) if rate_a.get(item) == rate_b.get(item) else rate_c.get(item)
        for item in ratings_expected
    }
    write_json(MAPPING / "p81_v5_plan82.json", {
        "method": "两位互不通气的子代理各看一遍，结论不同交第三位子代理裁定",
        "summary": {
            "sub_questions": len(mapping_expected),
            "agreement": sum(1 for item in mapping_expected if map_a.get(item) == map_b.get(item)),
            "disagreement_count": len(mapping_disputes),
            "consensus_complete": sum(1 for item in mapping_expected if mapping_consensus.get(item) is not None),
            "consensus": mapping_consensus,
        },
    })
    write_json(EVAL / "evaluator_results.json", {
        "method": "两位互不通气的子代理各看一遍，结论不同交第三位子代理裁定",
        "summary": {
            "sub_questions": len(ratings_expected),
            "agreement": sum(1 for item in ratings_expected if rate_a.get(item) == rate_b.get(item)),
            "disagreement_count": len(ratings_disputes),
            "consensus_complete": sum(1 for item in ratings_expected if ratings_consensus.get(item) is not None),
            "answered": sum(1 for value in ratings_consensus.values() if value is True),
            "not_answered": sum(1 for value in ratings_consensus.values() if value is False),
            "consensus": ratings_consensus,
        },
    })
    print(json.dumps({
        "mapping_agreement": sum(1 for item in mapping_expected if map_a.get(item) == map_b.get(item)),
        "mapping_disputes": len(mapping_disputes),
        "ratings_agreement": sum(1 for item in ratings_expected if rate_a.get(item) == rate_b.get(item)),
        "ratings_disputes": len(ratings_disputes),
        "ratings_answered": sum(1 for value in ratings_consensus.values() if value is True),
        "ratings_not_answered": sum(1 for value in ratings_consensus.values() if value is False),
    }, ensure_ascii=False, indent=1))
    ok = (
        all(mapping_consensus.get(item) is not None for item in mapping_expected)
        and all(ratings_consensus.get(item) is not None for item in ratings_expected)
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
