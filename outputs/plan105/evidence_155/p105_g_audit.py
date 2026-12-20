# -*- coding: utf-8 -*-
"""plan/105：用独立子代理的题面实词表反查产品代码新增行，并检查年份/形状痕迹。"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRODUCT_PATHS = [
    "backend/chat/short_term_memory.py",
    "backend/chat/chat.py",
    "backend/server/app.py",
    "backend/server/server_utils.py",
    "frontend/nextjs/helpers/conversationId.ts",
    "frontend/nextjs/app/page.tsx",
    "frontend/nextjs/app/research/[id]/page.tsx",
]


def load_words(path: Path) -> tuple[list[str], int]:
    data = json.loads(path.read_text(encoding="utf-8"))
    words: list[str] = []
    if isinstance(data, dict):
        for value in data.values():
            if isinstance(value, list):
                for item in value:
                    if isinstance(item, str) and item.strip():
                        words.append(item.strip())
            elif isinstance(value, dict):
                for nested in value.values():
                    if isinstance(nested, list):
                        for item in nested:
                            if isinstance(item, str) and item.strip():
                                words.append(item.strip())
    elif isinstance(data, list):
        words.extend(str(x).strip() for x in data if str(x).strip())
    # 去重并按长度降序，优先报长短语
    unique = sorted(set(words), key=lambda x: (-len(x), x))
    return unique, len(unique)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--words", default=str(HERE / "audit" / "question_words.json"))
    args = parser.parse_args()
    words, word_count = load_words(Path(args.words))
    diff = subprocess.run(
        ["git", "diff", "--unified=0", f"{args.base}..HEAD", "--", *PRODUCT_PATHS],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    hits: list[dict] = []
    year_hits: list[dict] = []
    current_file = ""
    new_line = 0
    for raw in diff.stdout.splitlines():
        if raw.startswith("+++ b/"):
            current_file = raw[6:]
            continue
        m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@", raw)
        if m:
            new_line = int(m.group(1))
            continue
        if raw.startswith("+") and not raw.startswith("+++"):
            line = raw[1:]
            low = line.lower()
            for word in words:
                if len(word) == 1 and not word.isascii():
                    continue
                if word.lower() in low:
                    hits.append({"file": current_file, "line": new_line, "word": word, "text": line.strip()[:300]})
            for match in re.finditer(r"(?<!\d)((?:19|20)\d{2})(?!\d)", line):
                year_hits.append({"file": current_file, "line": new_line, "year": match.group(1), "text": line.strip()[:300]})
            new_line += 1
        elif raw.startswith("-") and not raw.startswith("---"):
            continue
    result = {
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "base": args.base,
        "product_paths": PRODUCT_PATHS,
        "question_words_count": word_count,
        "word_hits": hits,
        "year_hits": year_hits,
        "hits": hits + year_hits,
        "ok": not hits and not year_hits,
    }
    (HERE / "audit_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": result["ok"], "question_words_count": word_count, "hits": len(result["hits"])}, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
