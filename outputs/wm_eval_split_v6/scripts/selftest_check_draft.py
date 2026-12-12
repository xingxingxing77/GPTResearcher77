# -*- coding: utf-8 -*-
"""check_draft.py 和 check_manifest.py 的自测：用程序拼一份结构合规的假数据，
确认该过的过；再逐项制造违规，确认每一条都拦得住。

假数据全是占位字，不是考卷，也不存盘。打开真卷之前先跑这一遍。

用法：
    .venv/Scripts/python.exe selftest_check_draft.py
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_draft as cd  # noqa: E402
import check_manifest as cm  # noqa: E402

FILLER = "甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉戌亥"


def make_text(marker: str) -> str:
    out = [marker]
    step = 0
    while sum(len(part) for part in out) < 170:
        out.append("".join(FILLER[(step + offset) % len(FILLER)] for offset in range(10)) + "。")
        step += 3
    return "".join(out)


def build_payload() -> dict:
    entities: list[str] = []
    tasks: list[dict] = []
    fact_no = 0

    def take_kind(index: int) -> str:
        if index < 3:
            return "present"
        if index < 6:
            return "absent"
        if index < 10:
            return "uncertain_existence"
        return "ordinary"

    tags_by_task = {
        "PG01": ["no_year"], "PG02": ["no_metric"], "PG03": ["open_ended"],
        "PG05": ["multi_entity", "no_year"], "PG06": ["multi_entity"],
    }
    for tid in cd.TASK_IDS:
        has_answerable = cd.SHAPE_BY_TASK[tid] != "none"
        names = [f"合成主体{tid}"] + ([f"合成主体{tid}乙"] if tid in cd.MULTI_ENTITY_REQUIRED else [])
        entities.extend(names)
        layout = ["E1", "E2", "E3", "D1", "D2", "D3"] if has_answerable else ["D1", "D2", "D3", "D4", "D5", "D6"]
        docs = []
        markers: dict[str, str] = {}
        for code in layout:
            marker = f"独有标记{tid[2:]}{code}"
            markers[code] = marker
            docs.append({"doc_id": f"{tid}-{code}", "kind": "evidence" if code.startswith("E") else "distractor",
                         "title": f"资料{code}", "text": make_text(marker)})
        subs = []
        facts = []
        number = 0
        evidence_cycle = ["E1", "E2", "E3"]
        wanted = cd.expected_answerable_by_kind(tid)
        for kind, count in cd.KIND_BY_TASK[tid].items():
            left_answerable = wanted.get(kind, 0)
            for _ in range(count):
                number += 1
                sid = f"{tid}-S{number}"
                if left_answerable > 0:
                    left_answerable -= 1
                    subs.append({"subq_id": sid, "text": f"{sid}的问题", "kind": kind,
                                 "expected_answerable": True, "forbidden_terms": []})
                    code = evidence_cycle[(number - 1) % 3]
                    facts.append({"id": f"{tid}-F{len(facts) + 1}", "subq_id": sid, "doc_id": f"{tid}-{code}",
                                  "answer": f"答案{markers[code]}", "answer_kind": take_kind(fact_no),
                                  "aliases": [markers[code]], "patterns": [markers[code]],
                                  "probe_query": f"{markers[code]}是什么"})
                    fact_no += 1
                else:
                    subs.append({"subq_id": sid, "text": f"{sid}的问题", "kind": kind,
                                 "expected_answerable": False, "forbidden_terms": [f"禁用词{tid[2:]}{number}"]})
        tasks.append({"task_id": tid, "shape": cd.SHAPE_BY_TASK[tid], "query": "、".join(names) + "的情况",
                      "sub_questions": subs, "dossier": docs, "facts": facts,
                      "shape_tags": tags_by_task.get(tid, ["no_year"])})
    return {"meta": {"volume": cd.VOLUME, "model": cd.MODEL, "reasoning_effort": "low",
                     "generation_method": "selftest", "entities": entities}, "tasks": tasks}


def expect(label: str, condition: bool) -> None:
    print(("通过  " if condition else "没拦住  ") + label)
    if not condition:
        raise SystemExit(1)


def static_issues(payload: dict) -> list[str]:
    return cd.check_tasks(payload)[0]


def main() -> None:
    base = build_payload()
    issues, warnings, summary = cd.check_tasks(base)
    expect("合规的假数据格式检查没有问题项", not issues)
    probe = cd.check_probe(base)
    expect("合规的假数据检索预检通过（34 正、12 反）", probe["pass"] and probe["positive"] == 34 and probe["negative"] == 12)

    def mutate(label: str, changer) -> None:
        payload = copy.deepcopy(base)
        changer(payload)
        expect(label, bool(static_issues(payload)) if label.startswith("格式") else bool(cd.check_probe(payload)["issues"]))

    def find(payload: dict, tid: str) -> dict:
        return next(task for task in payload["tasks"] if task["task_id"] == tid)

    mutate("格式：把一条小问的类型改错", lambda p: find(p, "PG02")["sub_questions"][0].__setitem__("kind", "open"))
    mutate("格式：删掉一条事实", lambda p: find(p, "PG01")["facts"].pop())
    mutate("格式：资料正文太短", lambda p: find(p, "PG03")["dossier"][0].__setitem__("text", "太短"))
    mutate("格式：题的 shape 写错", lambda p: find(p, "PG01").__setitem__("shape", "partial"))
    mutate("格式：答案类型条数不对", lambda p: find(p, "PG11")["facts"][0].__setitem__("answer_kind", "present"))
    mutate("格式：整题无答案的题标成了能答", lambda p: find(p, "PG09")["sub_questions"][0].__setitem__("expected_answerable", True))
    mutate("格式：多实体题没带 multi_entity", lambda p: find(p, "PG05").__setitem__("shape_tags", ["no_year"]))
    mutate("格式：事实没指向证据资料", lambda p: find(p, "PG01")["facts"][0].__setitem__("doc_id", "PG01-D1"))
    mutate("格式：小问编号顺序乱", lambda p: find(p, "PG05")["sub_questions"].reverse())
    mutate("格式：整题无答案的题里写了替用户作答的说明",
           lambda p: find(p, "PG09")["dossier"][0].__setitem__("text", find(p, "PG09")["dossier"][0]["text"] + "该信息未披露。"))
    mutate("格式：meta.entities 有重复", lambda p: p["meta"].__setitem__("entities", p["meta"]["entities"] + [p["meta"]["entities"][0]]))
    mutate("检索：能答小问的查找句找不到所在资料",
           lambda p: find(p, "PG01")["facts"][0].__setitem__("probe_query", "完全无关的查找句"))
    mutate("检索：不能答小问的禁用词出现在资料里",
           lambda p: find(p, "PG09")["dossier"][1].__setitem__("text", find(p, "PG09")["dossier"][1]["text"] + "禁用词091。"))

    # 模型门与“读过哪些文件”
    designated = "You are powered by the model named opencode-go-chat/deepseek-v4.1-flash"
    other = "You are powered by the model named account:zai-start-plan/GLM-5.4"
    expect("模型门：带通道名的指定模型算通过", cm.model_is_designated(designated))
    expect("模型门：别的模型不通过", not cm.model_is_designated(other))
    expect("模型门：没有那一行不通过", not cm.model_is_designated(""))
    files = cm.review_files_read(
        [
            "outputs/wm_eval_split_v6/spec/exam_spec.md",
            r"E:\GPT Researcher\outputs\wm_eval_split_v6\spec\schema.json",
            "outputs/wm_eval_partial_v5/frozen/tasks.json",
            "outputs/wm_eval_split_v6/draft/tasks.json",
        ],
        cm.GENERATOR_ALLOWED,
    )
    expect("读过的文件：许可范围内的路径通过", files["pass"] and files["counts"].get("old_exam_tasks") == 1)
    files = cm.review_files_read(
        ["gpt_researcher/stages/researcher.py", "方案/Plan/06-后续机制修复/81-计划拆分保留用户原问法-2026-12-11.md"],
        cm.GENERATOR_ALLOWED,
    )
    expect("读过的文件：读了产品代码和计划 81 不通过，且列出两条", not files["pass"] and len(files["outside_allowed"]) == 2)
    files = cm.review_files_read(["outputs/wm_eval_partial_v5/frozen/tasks.json"], cm.REVIEWER_ALLOWED, cm.REVIEWER_ALLOWED_PATHS)
    expect("审卷者：读旧考卷不通过", not files["pass"])
    files = cm.review_files_read(
        ["outputs/wm_eval_split_v6/draft/tasks.json", "outputs/wm_eval_split_v6/draft/review_v6.json"],
        cm.REVIEWER_ALLOWED, cm.REVIEWER_ALLOWED_PATHS,
    )
    expect("审卷者：只读草卷和自己的产出通过", files["pass"])
    expect("读过的文件：空清单不通过", not cm.review_files_read([], cm.GENERATOR_ALLOWED)["pass"])
    print(json.dumps({"selftest": "ok", "summary": summary}, ensure_ascii=False))


if __name__ == "__main__":
    main()
