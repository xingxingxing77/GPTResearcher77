# -*- coding: utf-8 -*-
"""plan/36：把 3 对 A/B 的 6 份 B 报告匿名化，生成长期记忆价值盲评包。"""
import json
import shutil
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/lm_value_2026-11-20"
BLIND_DIR = OUT / "blind_reports"
BLIND_DIR.mkdir(parents=True, exist_ok=True)
PKG = OUT / "长期记忆价值-盲评包-2026-11-20.json"
KEY = OUT / "长期记忆价值-对照键.json"
PROMPT = OUT / "长期记忆价值-评分提示词-2026-11-20.txt"

RUBRIC = ("你是独立评分员。只根据“上次报告参考事实”和“B 报告”评分，不知道哪份报告开了记忆、哪份关了。"
          "评分档位：1.0 完整使用了上次报告的关键事实（数字/日期/结论）并给出连贯的采购/合规建议；"
          "0.75 大部分关键事实用上，缺次要细节；0.5 只用了部分事实或只有泛泛背景；0.25 只沾边/有冲突；0 无关或没有用到上次事实。"
          "不要按报告长度评分；报告里如果自己联网查到了相同事实，也算用上（按内容判断，不猜来源）。"
          "只输出 JSON 数组，每项 {entry_id, score, reason}；score 只能是 0/0.25/0.5/0.75/1.0。")

pairs = []
for p in (1, 2, 3):
    a = json.loads((OUT / f"pair{p}_A.json").read_text(encoding="utf-8"))
    w = (a.get("written_points") or [{}])[0]
    ref = str(w.get("summary") or "")
    aq = a.get("query", "")
    for arm in ("on", "off"):
        b = json.loads((OUT / f"pair{p}_B_{arm}.json").read_text(encoding="utf-8"))
        pairs.append({"pair": p, "arm": arm, "query": b.get("query"),
                      "report_path": b.get("report_path"), "a_query": aq,
                      "reference": ref, "supports": b.get("memory_docs_in_context"),
                      "recall": b.get("recall_calls")})

entries, keys = [], {}
for i, x in enumerate(pairs, 1):
    eid = f"R{i:02d}"
    src = Path(x["report_path"])
    dst = BLIND_DIR / f"{eid}.md"
    shutil.copyfile(src, dst)
    entries.append({"entry_id": eid, "query": x["query"],
                    "a_query": x["a_query"], "reference_facts": x["reference"],
                    "report_file": str(dst), "rubric": RUBRIC})
    keys[eid] = {"pair": x["pair"], "arm": x["arm"],
                 "supports": x["supports"], "recall": x["recall"]}

PKG.write_text(json.dumps({"note": "6 份 B 报告；entry 已匿名；report_file 不含开/关信息。",
                           "rubric": RUBRIC, "entries": entries}, ensure_ascii=False, indent=1),
               encoding="utf-8")
KEY.write_text(json.dumps(keys, ensure_ascii=False, indent=1), encoding="utf-8")
PROMPT.write_text(RUBRIC + f"\n\n盲评包：{PKG}\n只读包和 report_file 指向的 6 份报告；"
                  "不要读对照键或其他文件。输出 JSON 数组。", encoding="utf-8")
print("entries", len(entries), "->", PKG, flush=True)
