# -*- coding: utf-8 -*-
"""check_draft.py、check_manifest.py 的自测：用程序拼一份结构合规的假数据，
确认该过的过；再逐项制造违规，确认每一条都拦得住。

假数据全是占位字，不是考卷。分两段：
- 函数段：直接调检查函数，假数据只放在内存里。
- 入口段（2026-12-12 补）：在临时目录里放假的草卷和交接清单，把两个脚本当命令从头跑一遍。
  第一次开真卷时 check_draft.py 在入口处崩了（漏定义一个路径），函数段没测到，所以补这一段。

用法：
    .venv/Scripts/python.exe selftest_check_draft.py
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_draft as cd  # noqa: E402
import check_manifest as cm  # noqa: E402

SCRIPT_DIR = Path(__file__).resolve().parent
FILLER = "甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉戌亥"
DESIGNATED = "You are powered by the model named opencode-go-chat/deepseek-v4.1-flash"
OTHER = "You are powered by the model named account:zai-start-plan/GLM-5.4"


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


def static_issues(payload: dict, model_waived: bool = False) -> list[str]:
    return cd.check_tasks(payload, model_waived)[0]


def find(payload: dict, tid: str) -> dict:
    return next(task for task in payload["tasks"] if task["task_id"] == tid)


def manifest_for(model_line: str, effort: str, files_read: list[str] | None = None) -> dict:
    return {
        "model_self_report": model_line,
        "reasoning_effort": effort,
        "generated_at": "2026-12-12T00:00:00",
        "files_read": files_read if files_read is not None else ["outputs/wm_eval_split_v6/spec/schema.json"],
        "notes": "",
    }


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def write_draft_dir(root: Path, payload: dict, manifest: dict) -> Path:
    draft = root / "draft"
    draft.mkdir(parents=True)
    write_json(draft / "tasks.json", payload)
    write_json(draft / "manifest.json", manifest)
    return draft


def run_script(name: str, draft_dir: Path) -> int:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    done = subprocess.run(
        [sys.executable, str(SCRIPT_DIR / name), "--draft-dir", str(draft_dir)],
        capture_output=True,
        env=env,
    )
    return done.returncode


def waiver_for(draft: Path, **changes) -> dict:
    sha = hashlib.sha256((draft / "tasks.json").read_bytes()).hexdigest()
    return {"ruled_by": "user", "ruled_on": "2026-12-12", "draft_tasks_sha256": sha,
            "generator_model_waived": True, "reviewer_model_waived": False, **changes}


def test_functions() -> None:
    base = build_payload()
    issues, warnings, summary = cd.check_tasks(base)
    expect("合规的假数据格式检查没有问题项", not issues)
    probe = cd.check_probe(base)
    expect("合规的假数据检索预检通过（34 正、12 反）", probe["pass"] and probe["positive"] == 34 and probe["negative"] == 12)

    def mutate(label: str, changer) -> None:
        payload = copy.deepcopy(base)
        changer(payload)
        expect(label, bool(static_issues(payload)) if label.startswith("格式") else bool(cd.check_probe(payload)["issues"]))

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

    # 认答案用的写法：上限 4 个
    four = copy.deepcopy(base)
    find(four, "PG13")["facts"][0].__setitem__("patterns", ["写法一", "写法二", "写法三", "写法四"])
    expect("格式：一条事实给 4 个认答案的写法算合规", not static_issues(four))
    five = copy.deepcopy(base)
    find(five, "PG13")["facts"][0].__setitem__("patterns", ["写法一", "写法二", "写法三", "写法四", "写法五"])
    expect("格式：一条事实给 5 个认答案的写法拦住", any("patterns must be" in item for item in static_issues(five)))

    # 用户破例：只放过模型和思考强度，别的照查
    mislabeled = copy.deepcopy(base)
    mislabeled["meta"]["model"] = "some-other-model"
    mislabeled["meta"]["reasoning_effort"] = "unknown"
    labels = [item for item in static_issues(mislabeled) if "meta.model" in item or "meta.reasoning_effort" in item]
    expect("破例：卷头模型不对、没有破例，格式检查报出两处", len(labels) == 2)
    expect("破例：卷头模型不对、用户已破例，格式检查放行", not static_issues(mislabeled, model_waived=True))
    mislabeled["tasks"][0]["facts"].pop()
    expect("破例：破例只放过模型标注，别的问题照样拦",
           any("facts" in item for item in static_issues(mislabeled, model_waived=True)))

    manifest = manifest_for(OTHER, "unknown")
    plain = cm.check_manifest(manifest)
    expect("破例：交接清单模型不对、没有破例记录，不通过", not plain["pass"] and not plain["model_gate_pass"] and not plain["model_gate_waived"])
    waived = cm.check_manifest(manifest, {"generator_model_waived": True})
    expect("破例：交接清单模型不对、有破例记录，通过且标明是破例放行",
           waived["pass"] and waived["model_gate_waived"] and not waived["model_gate_pass"])
    expect("破例：通过破例也不放过“读了不该读的文件”",
           not cm.check_manifest({**manifest, "files_read": ["gpt_researcher/stages/researcher.py"]},
                                 {"generator_model_waived": True})["pass"])
    verified = cm.check_manifest(manifest_for(DESIGNATED, "low"), {"generator_model_waived": True})
    expect("破例：模型本来就对时，不记成破例", verified["pass"] and verified["model_gate_pass"] and not verified["model_gate_waived"])

    with tempfile.TemporaryDirectory() as tmp:
        holder = Path(tmp)
        write_json(holder / "tasks.json", {"placeholder": True})
        write_json(holder / "waiver.json", waiver_for(holder, draft_tasks_sha256="a" * 64))
        expect("破例：指纹对得上的记录读得到", cm.load_waiver(holder, "a" * 64).get("generator_model_waived") is True)
        expect("破例：指纹对不上的记录读不到", cm.load_waiver(holder, "b" * 64) == {})
        write_json(holder / "waiver.json", waiver_for(holder, ruled_by="agent"))
        expect("破例：不是用户裁定的记录读不到", cm.load_waiver(holder, "a" * 64) == {})
        expect("破例：没有记录文件时读不到", cm.load_waiver(holder / "missing", None) == {})

    # 模型门与“读过哪些文件”
    expect("模型门：带通道名的指定模型算通过", cm.model_is_designated(DESIGNATED))
    expect("模型门：别的模型不通过", not cm.model_is_designated(OTHER))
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
        [
            "outputs/wm_eval_split_v6/spec/exam_spec.md",
            "outputs/wm_eval_split_v6/spec/schema.json",
            cm.REVIEW_SPEC,
            "outputs/wm_eval_split_v6/draft/tasks.json",
            "outputs/wm_eval_split_v6/draft/review_v6.json",
        ],
        cm.REVIEWER_ALLOWED,
        cm.REVIEWER_ALLOWED_PATHS,
    )
    expect("审卷者：只读造卷说明、审卷说明、格式说明、草卷和自己的产出通过",
           files["pass"] and files["counts"].get("spec") == 3 and files["counts"].get("exam_draft") == 1)
    expect("读过的文件：空清单不通过", not cm.review_files_read([], cm.GENERATOR_ALLOWED)["pass"])


def test_entry_points() -> None:
    base = build_payload()
    mislabeled = copy.deepcopy(base)
    mislabeled["meta"]["model"] = "some-other-model"
    mislabeled["meta"]["reasoning_effort"] = "unknown"

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        clean = write_draft_dir(root / "clean", base, manifest_for(DESIGNATED, "low"))
        expect("入口：指定模型的假草卷，交接清单核对正常退出", run_script("check_manifest.py", clean) == 0)
        expect("入口：指定模型的假草卷，格式、查重、检索核对正常退出", run_script("check_draft.py", clean) == 0)
        expect("入口：核对结果里记着卷的指纹",
               json.loads((clean / "check_static.json").read_text(encoding="utf-8")).get("draft_tasks_sha256")
               == hashlib.sha256((clean / "tasks.json").read_bytes()).hexdigest())

        draft = write_draft_dir(root / "waived", mislabeled, manifest_for(OTHER, "unknown"))
        expect("入口：模型不对又没有破例记录，交接清单核对拦住（退出码 2）", run_script("check_manifest.py", draft) == 2)
        expect("入口：卷头模型不对又没有破例记录，格式核对拦住（退出码 1）", run_script("check_draft.py", draft) == 1)

        write_json(draft / "waiver.json", waiver_for(draft))
        expect("入口：模型不对、有用户的破例记录，交接清单核对放行", run_script("check_manifest.py", draft) == 0)
        expect("入口：模型不对、有用户的破例记录，格式核对放行", run_script("check_draft.py", draft) == 0)
        report = json.loads((draft / "check_manifest.json").read_text(encoding="utf-8"))
        expect("入口：放行时结果里写明模型没核实、是破例放行",
               report["pass"] and report["model_gate_waived"] and not report["model_gate_pass"])

        write_json(draft / "waiver.json", waiver_for(draft, draft_tasks_sha256="0" * 64))
        expect("入口：破例记录的指纹和卷对不上，不认（退出码 2）", run_script("check_manifest.py", draft) == 2)
        write_json(draft / "waiver.json", waiver_for(draft, ruled_by="agent"))
        expect("入口：不是用户裁定的记录，不认（退出码 2）", run_script("check_manifest.py", draft) == 2)


def main() -> None:
    test_functions()
    test_entry_points()
    print(json.dumps({"selftest": "ok", "patterns_max": cd.PATTERNS_MAX}, ensure_ascii=False))


if __name__ == "__main__":
    main()
