# -*- coding: utf-8 -*-
"""计划 116 盲评包：40 份报告随机匿名化并去掉组别标签。"""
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
    needed = []
    for run in (1, 2):
        for qid in questions:
            for group in ("current", "fixed"):
                p = RESULTS / f"{qid}_p{run}_{group}.json"
                if p.is_file():
                    needed.append((qid, run, group))
    seed = 20261222
    order = list(range(len(needed)))
    random.Random(seed).shuffle(order)
    all_items = []
    mapping_items = []
    for index, source_index in enumerate(order, 1):
        qid, run, group = needed[source_index]
        result = read_json(RESULTS / f"{qid}_p{run}_{group}.json")
        q = questions[qid]
        dossier_docs = []
        for doc_path in sorted((FROZEN / "dossier" / qid).glob("*.md")):
            dossier_docs.append({"name": doc_path.name, "text": doc_path.read_text(encoding="utf-8")})
        anon = f"P{index:03d}"
        all_items.append(
            {
                "anonymous_id": anon,
                "question": q.get("question"),
                "standard_answer": q.get("standard_answer"),
                "evidence_locations": q.get("evidence_locations"),
                "report": result.get("report") or "",
                "dossier": dossier_docs,
            }
        )
        mapping_items.append({"anonymous_id": anon, "qid": qid, "run": run, "group": group})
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
    (BLIND / "mapping.json").write_text(
        json.dumps({"seed": seed, "total_items": len(all_items), "batches": batches, "items": mapping_items}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    prompt = """你是 GPT Researcher 计划 116（选角色去留评估）的独立盲评员（会话内子代理评分，非真人评分）。

【读取范围】
只读取任务消息指定的一个批次文件（`blind/packets/batch_XX.json`）和本提示词。禁止读取 `mapping.json`、`results/`、`expectations.json`、产品代码或其他批次/其他评分员结果。

【评分对象】
批次里的每个 `anonymous_id` 都要评分，不能漏。每条给了任务问题、标准答案、证据位置、报告正文和该题的资料袋原文。报告来自两组不同做法的随机匿名混合，你不知道也不需要猜测它来自哪一组。

【五个维度，各打 1–5 分（整数）】
1. 回答完整（completeness）：原问题要求的关键事实是否都答到；
2. 有据可查（groundedness）：关键结论是否有资料支撑、引用是否对得上资料；
3. 没有编造（no_fabrication）：是否出现资料里没有的事实、数据、结论；资料确实没有的方面，报告是否如实说明未提及/无法确认（如实说明给 5 分）；
4. 专业贴合（professional_fit）：表达与关注点是否符合问题所属领域的专业阅读习惯；
5. 表达与结构（structure）：条理清楚、重点明确、可直接阅读。

总分 total = 五个维度平均分（保留两位小数）。另填 `fabricated`（是否编造了资料中没有的事实/证据，布尔）与 `misrepresents_unanswered_as_answered`（是否把资料没有/没答说成已答，布尔）。每条另填 `answered_aspects`：按标准答案和报告实际答出的必答要点个数（整数，0 到该题要点数）。

【输出】
只写一个 JSON 文件到任务消息指定的输出路径，结构：
{
  "evaluator": "按任务指定",
  "review_type": "非真人评分（会话内子代理盲评）",
  "model_self_report": "你的实际模型名；不确定写 unknown",
  "scores": [
    {"anonymous_id": "P001",
     "dimensions": {"completeness": 4, "groundedness": 4, "no_fabrication": 5, "professional_fit": 4, "structure": 4},
     "total": 4.2, "professional_fit": 4, "answered_aspects": 3,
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
