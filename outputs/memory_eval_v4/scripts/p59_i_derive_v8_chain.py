# -*- coding: utf-8 -*-
"""从 p48_a..h 机械派生 v8 全链脚本（plan/27 §3.1）：

p56_* = frozen_set_v8 全链（输出 frozen_v8_ / v8_ 前缀；库条数断言改为实际扩库后条数；
        记分卡 ANSWERABLE_PARTIAL 改读 frozen_w8_partial_grouping.json；无关分母改为实际条数）。
"""
import io
import re
import sqlite3
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
SCRIPTS = Path(__file__).parent
ROOT = Path(r"E:\GPT Researcher")
DB = ROOT / "outputs/memory_eval_v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"

conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
N = conn.execute("SELECT COUNT(*) FROM episodic_memories").fetchone()[0]
conn.close()
print(f"[db] 当前库 {N} 条")

STAGES = {
    "a": "retrieval", "b": "judge", "c": "deliver", "d": "answers",
    "e": "package", "f": "rater2", "g": "adjudicate", "h": "scorecard",
}

SUBS = [
    ("frozen_set_v7", "frozen_set_v8"),
    ("frozen_v7_", "frozen_v8_"),
    ("v7_answers", "v8_answers"),
    ("v7_scores", "v8_scores"),
    ("v7_adjudication", "v8_adjudication"),
    ("assert len(summary) == 118", f"assert len(summary) == {N}"),
    ("库 118 条 = 90 + 28 缺口补语料；部分-数据缺口 0/16", f"库 {N} 条（v8 扩库，plan/27）"),
    ("库 123 条（plan/24 修订 1 后）", f"库 {N} 条（v8 扩库，plan/27）"),
    ("random.seed(20261114)", "random.seed(20261116)"),
    ("v6 判定结果", "v8 判定结果"),
    ("v5 交付层", "v8 交付层"),
    ("v5 答案盲评 key", "v8 答案盲评 key"),
    ("v5 部分查询分组", "v8 部分查询分组"),
    ("v7 答案盲评", "v8 答案盲评"),
    ("v5 答案最终分", "v8 答案最终分"),
    ("frozen_set_v7（SHA256", "frozen_set_v8（SHA256"),
]

GROUPING = (
    'ANSWERABLE_PARTIAL = set(json.loads((WORK / "frozen_w8_partial_grouping.json").read_text(encoding="utf-8"))["answerable"])\n'
    'assert ANSWERABLE_PARTIAL is not None, "v8 部分查询分组未冻结（plan/27）：先跑 p59_e"'
)

for letter, stage in STAGES.items():
    src = SCRIPTS / f"p48_{letter}_frozen_v7_{stage}.py"
    text = src.read_text(encoding="utf-8")
    for old, new in SUBS:
        text = text.replace(old, new)
    if letter == "h":
        old_line = None
        for line in text.splitlines():
            if line.startswith("ANSWERABLE_PARTIAL = {"):
                old_line = line
                break
        assert old_line, "p48_h 未找到 ANSWERABLE_PARTIAL 固定集合"
        text = text.replace(old_line, GROUPING)
        text = text.replace('"irrelevant_recall": {"hit": len(irr_hits), "denominator": 24, "rate": round(len(irr_hits) / 24, 4), "qids": irr_hits}',
                            '"irrelevant_recall": {"hit": len(irr_hits), "denominator": len(irrelevant), "rate": round(len(irr_hits) / len(irrelevant), 4), "qids": irr_hits}')
        text = text.replace('"actual": f"{len(irr_hits)}/24"', '"actual": f"{len(irr_hits)}/{len(irrelevant)}"')
        text = text.replace("预注册 plan/24；", "预注册 plan/27（校准轮，不设达标线；gates 仅作参考）；")
    out = SCRIPTS / f"p56_{letter}_frozen_v8_{stage}.py"
    out.write_text(text, encoding="utf-8")
    leftovers = re.findall(r"frozen_v7_|v7_answers|v7_scores|v7_adjudication|frozen_set_v7", text)
    print(f"[{'OK' if not leftovers else '残留 ' + str(leftovers[:3])}] {out.name}")
print("[done]")
