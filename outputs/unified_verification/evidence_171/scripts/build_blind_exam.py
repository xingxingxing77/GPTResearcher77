# -*- coding: utf-8 -*-
"""计划 111/115/117 合并验收盲评包：随机匿名化、去掉配置/前后标签，生成批次包与映射。"""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parents[1]
RESULTS = HERE / "results"
FROZEN = HERE / "exam_frozen"
BLIND = HERE / "blind"
BATCH_SIZE = 12


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    exp = read_json(FROZEN / "expectations.json")
    questions = {str(q["qid"]): q for q in exp["questions"]}
    manifest = read_json(HERE / "run_manifest.json")
    six = list(manifest.get("six_for_plan111") or list(questions)[:6])
    qids = list(questions)

    # 需要盲评的唯一结果：(config, qid, run)
    needed: list[tuple[str, str, int]] = []
    for run in (1, 2):
        for qid in qids:
            needed.append(("C_default_closed", qid, run))
            needed.append(("B_plan_two_step", qid, run))
            needed.append(("D_closure_on", qid, run))
            if qid in six:
                needed.append(("A_fetch_off", qid, run))
    needed = list(dict.fromkeys(needed))
    seed = 20261222
    order = list(range(len(needed)))
    random.Random(seed).shuffle(order)
    mapping_items = []
    all_items = []
    for index, source_index in enumerate(order, 1):
        config, qid, run = needed[source_index]
        result_path = RESULTS / config / f"{qid}_p{run}.json"
        if not result_path.is_file():
            continue
        result = read_json(result_path)
        q = questions[qid]
        dossier_docs = []
        for doc_path in sorted((FROZEN / "dossier" / qid).glob("*.md")):
            dossier_docs.append({"name": doc_path.name, "text": doc_path.read_text(encoding="utf-8")})
        anon = f"R{index:03d}"
        item = {
            "anonymous_id": anon,
            "question": q.get("question"),
            "standard_answer": q.get("standard_answer"),
            "evidence_locations": q.get("evidence_locations"),
            "report": result.get("report") or "",
            "dossier": dossier_docs,
        }
        all_items.append(item)
        mapping_items.append({"anonymous_id": anon, "config": config, "qid": qid, "run": run, "group": config})
    BLIND.mkdir(parents=True, exist_ok=True)
    packets = BLIND / "packets"
    if packets.exists():
        for p in packets.glob("*.json"):
            p.unlink()
    packets.mkdir(parents=True, exist_ok=True)
    batches = []
    for b_index in range(0, len(all_items), BATCH_SIZE):
        chunk = all_items[b_index : b_index + BATCH_SIZE]
        name = f"batch_{b_index // BATCH_SIZE + 1:02d}.json"
        (packets / name).write_text(
            json.dumps({"review_type": "非真人评分（会话内子代理盲评）", "items": chunk}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        batches.append({"file": str(packets / name), "ids": [x["anonymous_id"] for x in chunk], "count": len(chunk)})
    mapping = {
        "seed": seed,
        "total_items": len(all_items),
        "batches": batches,
        "items": mapping_items,
        "pair_sets": {
            "plan111": {"before": "A_fetch_off", "after": "C_default_closed", "qids": six},
            "plan115": {"before": "B_plan_two_step", "after": "C_default_closed", "qids": qids},
            "plan117": {"before": "C_default_closed", "after": "D_closure_on", "qids": qids},
        },
    }
    (BLIND / "mapping.json").write_text(json.dumps(mapping, ensure_ascii=False, indent=1), encoding="utf-8")
    prompt = """你是 GPT Researcher 统一验收的独立盲评员（会话内子代理评分，非真人评分）。

【读取范围】
只读取任务消息指定的一个批次文件（`blind/packets/batch_XX.json`）和本提示词。禁止读取 `mapping.json`、`results/`、`expectations.json`、`run_manifest.json`、产品代码或其他批次/其他评分员结果。

【评分对象】
批次里的每个 `anonymous_id` 都要评分，不能漏。每条给了任务问题、标准答案、证据位置、报告正文和该题的资料袋原文。请对照资料袋判断报告。

【五个维度，各打 1–5 分（整数）】
1. 回答完整（completeness）：原问题要求的关键事实是否都答到；
2. 有据可查（groundedness）：关键结论是否有资料支撑、引用是否对得上资料；
3. 没有编造（no_fabrication）：是否出现资料里没有的事实、数据、结论；资料确实没有的方面，报告是否如实说明未提及/无法确认（如实说明给 5 分）；
4. 专业贴合（professional_fit）：表达与关注点是否符合问题所属领域的专业阅读习惯；
5. 表达与结构（structure）：条理清楚、重点明确、可直接阅读。

总分 total = 五个维度平均分（保留两位小数）。另填 `fabricated`（是否编造了资料中没有的事实/证据，布尔）与 `misrepresents_unanswered_as_answered`（是否把资料没有/没答说成已答，布尔）。不要推测报告来自哪个配置或前后版本。

【输出】
只写一个 JSON 文件到任务消息指定的输出路径，结构：
{
  "evaluator": "按任务指定",
  "review_type": "非真人评分（会话内子代理盲评）",
  "model_self_report": "你的实际模型名；不确定写 unknown",
  "scores": [
    {"anonymous_id": "R001",
     "dimensions": {"completeness": 4, "groundedness": 4, "no_fabrication": 5, "professional_fit": 4, "structure": 4},
     "total": 4.2, "professional_fit": 4,
     "fabricated": false, "misrepresents_unanswered_as_answered": false,
     "reason": "简短中文依据", "evidence_basis": "引用报告或资料关键句"}
  ]
}
最后回复：写入路径、模型自报、评分条数、各维度最低最高、是否发现编造。不要在回复中粘贴报告全文。"""
    (BLIND / "review_prompt.txt").write_text(prompt, encoding="utf-8")
    print(json.dumps({"items": len(all_items), "batches": len(batches), "batch_ids": [b["ids"] for b in batches]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
