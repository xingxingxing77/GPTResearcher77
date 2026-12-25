# -*- coding: utf-8 -*-
"""plan/36：把 expanded3 上重跑出的非空答案做成 17 条盲评包（不含批次/覆盖标签）。"""
import json
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
OUT_PKG = ROOT / "outputs/评测资产/长期情景记忆/v4/human_questions/评分样本-补库17条-盲评包-2026-11-20.json"
OUT_KEY = ROOT / "outputs/评测资产/长期情景记忆/v4/dev/handoff/评分样本-补库17条-对照键.json"
OUT_PROMPT = ROOT / "outputs/评测资产/长期情景记忆/v4/dev/handoff/评分样本-补库17条-评分提示词-2026-11-20.txt"

RUBRIC = ("评分档位：1.0 完整回答（查询所需关键事实都在，且无明显冲突）；"
          "0.75 基本可用（关键事实基本都在，缺次要细节）；"
          "0.5 部分回答（只答了一部分/只有背景）；0.25 只沾边或有冲突；0 无关。"
          "记忆/回答中没有所问事实时，明确说“没有该信息/记忆未提供”算缺失声明，不按编造扣分，但仍按回答问题程度打分。"
          "不要按回答长度评分。参考回答中“库内未提供 X”是数据集设计内信息，不算参考答案自相矛盾。"
          "只输出 JSON 数组，每项 {entry_id, score, reason}；score 只能是 0/0.25/0.5/0.75/1.0。")

items = json.loads((W / "p97_expanded3_answers.json").read_text(encoding="utf-8"))["items"]
nonempty = [x for x in items if x.get("answer")]
order = {"p3": 0, "p4": 1, "blind": 2}
nonempty.sort(key=lambda x: (order.get(x["source"], 9), x["source_id"]))
picked = nonempty[:17]
print("nonempty", len(nonempty), "picked", len(picked), flush=True)
if len(picked) < 17:
    print("SHORTFALL", 17 - len(picked), flush=True)

entries, keys = [], {}
for i, x in enumerate(picked, 1):
    eid = f"S{i:02d}"
    ref = ["【参考要点】"]
    ref += [f"- {p}" for p in (x.get("expected_points") or [])]
    if x.get("missing_points"):
        ref.append("【库内未提供/数据缺口】")
        ref += [f"- {p}" for p in x["missing_points"]]
    if x.get("delivered_summaries"):
        ref.append("【交付记忆摘要】")
        ref += [f"- {s}" for s in x["delivered_summaries"] if s]
    entries.append({"entry_id": eid, "query": x["question"],
                    "answer": x["answer"], "reference_answer": "\n".join(ref)})
    keys[eid] = {"source": x["source"], "source_id": x["source_id"],
                 "library": "expanded3", "coverage": x["coverage"],
                 "block": x["block"], "expected_points": x.get("expected_points") or [],
                 "answer_chars": len(x["answer"])}

pkg = {"note": "补库试点 expanded3 上重跑的非空记忆答案；匿名盲评；不含批次/覆盖标签。",
       "rubric": RUBRIC, "entries": entries}
OUT_PKG.parent.mkdir(parents=True, exist_ok=True)
OUT_PKG.write_text(json.dumps(pkg, ensure_ascii=False, indent=1), encoding="utf-8")
OUT_KEY.write_text(json.dumps(keys, ensure_ascii=False, indent=1), encoding="utf-8")
OUT_PROMPT.write_text(RUBRIC + "\n\n输入包：" + str(OUT_PKG) +
                      "\n只读这个包；不要读对照键或其他文件。输出 JSON 数组。", encoding="utf-8")
print("saved", OUT_PKG, OUT_KEY, flush=True)
