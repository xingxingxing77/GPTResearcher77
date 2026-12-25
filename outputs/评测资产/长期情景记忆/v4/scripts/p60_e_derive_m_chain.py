# -*- coding: utf-8 -*-
"""从 p56_a..h 机械派生 M30 代理题全链（p61_*）。

替换：frozen_set_v8→frozen_set_m；frozen_v8_→frozen_m_；v8_answers→m_answers；
v8_scores→m_scores；v8_adjudication→m_adjudication；分组文件 → frozen_m_partial_grouping。
"""
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
SCRIPTS = Path(__file__).parent
STAGES = {"a": "retrieval", "b": "judge", "c": "deliver", "d": "answers",
          "e": "package", "f": "rater2", "g": "adjudicate", "h": "scorecard"}
SUBS = [
    ("frozen_set_v8", "frozen_set_m"),
    ("frozen_v8_", "frozen_m_"),
    ("v8_answers", "m_answers"),
    ("v8_scores", "m_scores"),
    ("v8_adjudication", "m_adjudication"),
    ("frozen_w8_partial_grouping", "frozen_m_partial_grouping"),
    ("库 238 条（v8 扩库，plan/27）", "库 238 条（M30 代理题）"),
    ("v8 判定结果", "M30 判定结果"),
    ("v8 交付层", "M30 交付层"),
    ("v8 答案盲评 key", "M30 答案盲评 key"),
    ("v8 答案最终分", "M30 答案最终分"),
    ("v8 部分查询分组", "M30 部分查询分组"),
    ("v8 答案盲评", "M30 答案盲评"),
    ("预注册 plan/27（校准轮，不设达标线；gates 仅作参考）；", "30 条代理题（非真人，只作代理题臂）；gates 仅作参考；"),
]
for letter, stage in STAGES.items():
    src = SCRIPTS / f"p56_{letter}_frozen_v8_{stage}.py"
    text = src.read_text(encoding="utf-8")
    for old, new in SUBS:
        text = text.replace(old, new)
    out = SCRIPTS / f"p61_{letter}_frozen_m_{stage}.py"
    out.write_text(text, encoding="utf-8")
    leftovers = re.findall(r"frozen_v8_|v8_answers|v8_scores|v8_adjudication|frozen_set_v8|frozen_w8", text)
    print(f"[{'OK' if not leftovers else '残留 ' + str(leftovers[:3])}] {out.name}")
print("[done]")
