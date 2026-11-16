# -*- coding: utf-8 -*-
"""从 p56_c..h 派生处理臂（T1+meta）全链 p67_*；输入判定用 frozen_v8_judge_t_final.json。"""
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
S = Path(__file__).parent
STAGES = {"c": "deliver", "d": "answers", "e": "package", "f": "rater2", "g": "adjudicate", "h": "scorecard"}
SUBS = [
    ("frozen_v8_judge_result.json", "frozen_v8_judge_t_final.json"),
    ("frozen_v8_selector", "frozen_v8_t_selector"),
    ("frozen_v8_s3_deliver", "frozen_v8_t_s3_deliver"),
    ("frozen_v8_answers", "frozen_v8_t_answers"),
    ("frozen_v8_scoring_key", "frozen_v8_t_scoring_key"),
    ("frozen_v8_rater2_key", "frozen_v8_t_rater2_key"),
    ("frozen_v8_merge_status", "frozen_v8_t_merge_status"),
    ("frozen_v8_adjudication_key", "frozen_v8_t_adjudication_key"),
    ("frozen_v8_final_scores", "frozen_v8_t_final_scores"),
    ("frozen_v8_scorecard", "frozen_v8_t_scorecard"),
    ("v8_answers", "v8_t_answers"),
    ("v8_scores", "v8_t_scores"),
    ("v8_adjudication", "v8_t_adjudication"),
    ("v8 判定结果", "v8 处理臂判定结果"),
    ("v5 交付层", "v8 处理臂交付层"),
    ("v5 答案盲评 key", "v8 处理臂答案盲评 key"),
    ("v5 答案最终分", "v8 处理臂答案最终分"),
    ("v5 部分查询分组", "v8 处理臂部分查询分组"),
    ("v8 答案盲评", "v8 处理臂答案盲评"),
]
for letter, stage in STAGES.items():
    src = S / f"p56_{letter}_frozen_v8_{stage}.py"
    text = src.read_text(encoding="utf-8")
    for old, new in SUBS:
        text = text.replace(old, new)
    out = S / f"p67_{letter}_t_{stage}.py"
    out.write_text(text, encoding="utf-8")
    print(f"[OK] {out.name}")
print("[done]")
