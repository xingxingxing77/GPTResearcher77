# -*- coding: utf-8 -*-
"""从 p48_a..h 机械派生两套 S3 链路脚本（plan/26 §2）：

p51_* = frozen_set_v7 同状态重跑（库 123 条；输出全部用 frozen_v7r_ / v7r_ 前缀，不碰封存件）
p52_* = frozen_set_w1 全链（输出 frozen_w1_ / w1_ 前缀；部分分组改读冻结文件）

替换规则见脚本内 SUBS；生成后自检残留。
"""
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
SCRIPTS = Path(__file__).parent

STAGES = {
    "a": "retrieval", "b": "judge", "c": "deliver", "d": "answers",
    "e": "package", "f": "rater2", "g": "adjudicate", "h": "scorecard",
}

W1_GROUPING = (
    'ANSWERABLE_PARTIAL = set(json.loads((WORK / "frozen_w1_partial_grouping.json").read_text(encoding="utf-8"))["answerable"])\n'
    'assert ANSWERABLE_PARTIAL, "W1 部分查询分组未冻结（plan/26）：先核实 missing 声明并写 frozen_w1_partial_grouping.json"'
)

SUBS_COMMON = [
    ("assert len(summary) == 118", "assert len(summary) == 123"),
    ("库 118 条 = 90 + 28 缺口补语料；部分-数据缺口 0/16", "库 123 条（plan/24 修订 1 后）"),
]

SUBS_V7R = SUBS_COMMON + [
    ("frozen_v7_", "frozen_v7r_"),
    ("v7_answers", "v7r_answers"),
    ("v7_scores", "v7r_scores"),
    ("v7_adjudication", "v7r_adjudication"),
]

SUBS_W1 = SUBS_COMMON + [
    ("frozen_set_v7", "frozen_set_w1"),
    ("frozen_v7_", "frozen_w1_"),
    ("v7_answers", "w1_answers"),
    ("v7_scores", "w1_scores"),
    ("v7_adjudication", "w1_adjudication"),
]

SET_KEY = {"p51": "v7r", "p52": "w1"}
for prefix, subs in (("p51", SUBS_V7R), ("p52", SUBS_W1)):
    for letter, stage in STAGES.items():
        src = SCRIPTS / f"p48_{letter}_frozen_v7_{stage}.py"
        text = src.read_text(encoding="utf-8")
        for old, new in subs:
            text = text.replace(old, new)
        if prefix == "p52" and letter == "h":
            old_line = None
            for line in text.splitlines():
                if line.startswith("ANSWERABLE_PARTIAL = "):
                    old_line = line
                    break
            assert old_line, "p48_h 未找到 ANSWERABLE_PARTIAL 行"
            text = text.replace(old_line, W1_GROUPING)
        out = SCRIPTS / f"{prefix}_{letter}_frozen_{SET_KEY[prefix]}_{stage}.py"
        out.write_text(text, encoding="utf-8")
        # 自检：两套新脚本都不得残留旧输出前缀
        leftovers = []
        leftovers += re.findall(r"frozen_v7_", text)
        for pat in ("v7_answers", "v7_scores", "v7_adjudication"):
            if pat in text:
                leftovers.append(pat)
        status = "OK" if not leftovers else f"残留 {leftovers[:5]}"
        print(f"[{status}] {out.name}")
print("[done]")
