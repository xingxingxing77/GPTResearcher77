# -*- coding: utf-8 -*-
"""第1步：把 34 条 <0.75 查询按“数据缺口 / 能力缺口”分诊，输出 JSON + Markdown。

只读评测数据；不改任何记忆文本或参考答案。
分类依据：
- missing 声明非空 → 该查询的核心事实被数据集声明为语料缺失，≥0.75 不可达；0.5 是上限。
- 若候选池/选择器候选里有已评 0.5 的证据记忆，但最终返回 0.25 → 选择器能力缺口（0.5 可救）。
- 若证据记忆本身只有 0.25、或根本不在候选里 → 数据缺口（0.5 也未必可达）。
- 无 missing 但记忆摘要不完整/冲突 → 写侧能力缺口（0.75 可达）。
"""
import json
import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
DEV = ROOT / "outputs/memory_eval_v4/dev"

raw = json.loads((DEV / "p27_below075_raw.json").read_text(encoding="utf-8"))
old = {}
for r in json.loads((DEV / "p24_empty225_final_scores_after_fix.json").read_text(encoding="utf-8"))["rows"]:
    old[(r["qid"], r["memory_id"])] = float(r["final_score"])
for r in json.loads((DEV / "p18_p_full200_final_scores.json").read_text(encoding="utf-8"))["rows"]:
    old.setdefault((r["qid"], r["memory_id"]), float(r["final_score"]))

special = {
    "D014": dict(category="selector_error", ceiling=0.5, capability=True,
                 best_candidate="62800267", best_candidate_score=0.5,
                 note="选择器候选 C 是 62800267（旧分 0.5），5 遍中 4 票选了 B=79f5f513（0.25，误读交叉编码器）。"),
    "D033": dict(category="selector_error", ceiling=0.5, capability=True,
                 best_candidate="22b9c36a", best_candidate_score=0.5,
                 note="选择器候选 D 是 22b9c36a（旧分 0.5，欧洲汇总事实），5/5 票选了 A=deafec54（0.25）。"),
    "D153": dict(category="selector_error", ceiling=0.5, capability=True,
                 best_candidate="b6aed7d3", best_candidate_score=0.5,
                 note="选择器候选 E 是 b6aed7d3（旧分 0.5，先进封装背景），5/5 票选了 A=056ab5eb（0.25）。"),
    "D173": dict(category="selector_error", ceiling=0.5, capability=True,
                 best_candidate="43677f56", best_candidate_score=0.5,
                 note="选择器候选 C 是 43677f56（旧分 0.5，碳市场扩容情景），5/5 票选了 D=197e9a9e（0.25）。"),
    "D070": dict(category="write_side_conflict", ceiling=1.0, capability=True,
                 best_candidate="f3b4dbaf", best_candidate_score=0.25,
                 note="记忆同时写 202/3.5 与 182/16 两组光热数；两位评估员按关键数字冲突封顶 0.25。事实在库，缺的是口径收敛。"),
    "D192": dict(category="write_side_completeness", ceiling=1.0, capability=True,
                 best_candidate="b9400a90", best_candidate_score=0.25,
                 note="来源页（畜牧兽医学报 2024 综述）有 spegRNA/apegRNA/epegRNA、PE-P2/P3>59%、PEmax>30%、PE4/PE5>60% 等设计规则；现有记忆只有 PBS/RTT 结构。"),
    "D146": dict(category="write_side_completeness", ceiling=1.0, capability=True,
                 best_candidate="5af13502", best_candidate_score=0.5,
                 note="来源页（清华 CISS）列了两党共识、政治正确、极化与选民情绪等国内政治因素；记忆摘要只写了“国内政治也是重要推手”。"),
    "D034": dict(category="mixed_data_and_write_side", ceiling=0.5, capability=True,
                 best_candidate="720485b5", best_candidate_score=0.25,
                 note="2026 分厂商预测语料没有（数据缺口）；2025 排名记忆 720485b5 正文有排名、结尾却说“未说明前三名”（写侧自相矛盾）。"),
    "D093": dict(category="data_gap_no_partial", ceiling=0.25, capability=False,
                 best_candidate="74ed0bcd", best_candidate_score=0.25,
                 note="两条证据记忆都没有金属丰度数值；0.25 已是当前库能给的最高档，需扩语料。"),
    "D154": dict(category="data_gap_no_partial", ceiling=0.25, capability=False,
                 best_candidate="73d8f415", best_candidate_score=None,
                 note="证据 73d8f415 讲全球半导体供应链，未涉 ASML/EUV 出口；关键词第 30 未进候选，且即使返回也缺 EUV 事实。"),
}

rows = []
for r in raw:
    qid = r["qid"]
    s = special.get(qid)
    if s is None:
        s = dict(category="data_gap_ceiling_reached", ceiling=0.5, capability=False,
                 best_candidate=None, best_candidate_score=None,
                 note="missing 声明核心事实语料缺失；当前返回已是 0.5 部分回答，0.5 是上限。")
    rows.append({**r, **s})

from collections import Counter
summary = Counter(r["category"] for r in rows)
print("34 条分诊:", dict(summary))
print("能力缺口条数:", sum(1 for r in rows if r["capability"]))
print("数据缺口条数:", sum(1 for r in rows if not r["capability"]))

(DEV / "p27_gap_diagnosis.json").write_text(json.dumps({
    "note": "第1步只读分诊：34 条 <0.75 查询按数据缺口/能力缺口分类。不改记忆文本与参考答案。",
    "summary": dict(summary),
    "rows": rows,
}, ensure_ascii=False, indent=1), encoding="utf-8")

lines = ["| qid | 类型 | 当前最高 | 上限 | 分类 | 说明 |", "|---|---|---:|---:|---|---|"]
for r in rows:
    lines.append(f"| {r['qid']} | {r['label']} | {r['max']} | {r['ceiling']} | {r['category']} | {r['note'].replace('|','/')} |")
(DEV / "p27_gap_diagnosis.md").write_text("\n".join(lines), encoding="utf-8")
print("wrote p27_gap_diagnosis.json/.md")
