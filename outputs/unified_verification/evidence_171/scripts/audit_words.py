# -*- coding: utf-8 -*-
"""独立出题后的词面反查：用题面实词表检查产品代码改动是否命中题目专名/实体词。"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[2]


def main() -> int:
    wordlist = json.loads((HERE / "exam_frozen" / "wordlist.json").read_text(encoding="utf-8"))
    words: list[str] = []
    if isinstance(wordlist, dict):
        for value in wordlist.values():
            if isinstance(value, list):
                words.extend(str(x) for x in value if str(x).strip())
            elif isinstance(value, dict):
                for v in value.values():
                    if isinstance(v, list):
                        words.extend(str(x) for x in v if str(x).strip())
    elif isinstance(wordlist, list):
        words = [str(x) for x in wordlist if str(x).strip()]
    words = sorted(set(words), key=lambda x: (-len(x), x))
    # 计划 111/115/117 的产品改动范围：从 106 之后到当前 HEAD（只取 gpt_researcher/）
    diff = subprocess.run(
        ["git", "diff", "e3aac7e..HEAD", "--", "gpt_researcher/"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    added_lines = [ln[1:] for ln in diff.stdout.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
    hits = []
    for word in words:
        if len(word) < 2:
            continue
        matched = [ln for ln in added_lines if word.lower() in ln.lower()]
        if matched:
            hits.append({"word": word, "lines": matched[:5]})
    result = {
        "date": "2026-12-22",
        "range": "e3aac7e..HEAD -- gpt_researcher/",
        "word_count": len(words),
        "added_lines": len(added_lines),
        "hits": hits,
        "passed": not hits,
    }
    (HERE / "word_audit.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"word_count": len(words), "added_lines": len(added_lines), "hits": len(hits), "passed": not hits}, ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
