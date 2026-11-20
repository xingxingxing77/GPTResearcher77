# -*- coding: utf-8 -*-
"""plan/35：把 3 遍处理的 4 条救回答案做成匿名盲评包（参考沿用 plan/30 的评分包）。"""
import json
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
W = ROOT / "outputs/memory_eval_v4/frozen/work"
H = ROOT / "outputs/memory_eval_v4/dev/handoff"
OUT_PKG = H / "选择器3遍-救回4条-盲评包-2026-11-20.json"
OUT_KEY = H / "选择器3遍-救回4条-对照键.json"
OUT_PROMPT = H / "选择器3遍-救回4条-评分提示词-2026-11-20.txt"

MAP = {"FB-H26": "H26", "FB-20": "20", "FB-27": "27", "FB-28": "28"}
RUBRIC = ("评分档位：1.0 完整回答；0.75 基本可用；0.5 部分回答（只答了一部分/只有背景）；0.25 只沾边或有冲突；0 无关。"
          "记忆中没有所问事实时，明确说“没有该信息/记忆未提供”算缺失声明，不按编造扣分，但仍按回答问题程度打分。"
          "不要按长度评分；参考回答中“库内未提供 X”是数据集设计内信息。"
          "只输出 JSON 数组，每项 {entry_id, score, reason}；score 只能是 0/0.25/0.5/0.75/1.0。")

ref = json.loads((H / "受控兜底救回4条-评分包.json").read_text(encoding="utf-8"))
res = json.loads((W / "selector_3pass_eval.json").read_text(encoding="utf-8"))["results"]["treatment"]
entries, keys = [], {}
for i, e in enumerate(ref["entries"], 1):
    qid = MAP[e["entry_id"]]
    row = res.get(qid, {})
    eid = f"S{i:02d}"
    entries.append({"entry_id": eid, "query": e["query"],
                    "answer": row.get("answer", ""),
                    "reference_answer": e["reference_answer"]})
    keys[eid] = {"qid": qid, "empty": not bool(row.get("answer")),
                 "delivered": row.get("delivered_short"), "source_package": e["entry_id"]}

pkg = {"note": "plan/35 3 遍处理臂的 4 条救回答案；匿名盲评；不含臂/标签信息。",
       "rubric": RUBRIC, "entries": entries}
OUT_PKG.write_text(json.dumps(pkg, ensure_ascii=False, indent=1), encoding="utf-8")
OUT_KEY.write_text(json.dumps(keys, ensure_ascii=False, indent=1), encoding="utf-8")
OUT_PROMPT.write_text(RUBRIC + "\n\n输入包：" + str(OUT_PKG) +
                      "\n只读这个包；不要读对照键或其他文件。输出 JSON 数组。", encoding="utf-8")
print("entries", len(entries), "empty", sum(1 for x in keys.values() if x["empty"]),
      "->", OUT_PKG, flush=True)
