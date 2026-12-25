# -*- coding: utf-8 -*-
"""同开检查：重置隔离集合与工作目录，避免上一轮残留污染本轮对照。"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from dotenv import dotenv_values

from gpt_researcher.memory.qdrant_store import QdrantEpisodicStore


def main() -> int:
    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    os.environ.update(values)
    store = QdrantEpisodicStore(
        collection_name="coexist_eval_187",
        url=(values.get("MEMORY_QDRANT_URL") or "").strip(),
        api_key=(values.get("QDRANT_API_KEY") or "").strip() or None,
        vector_size=1024,
    )
    deleted = store.delete_scope("coexist187")
    work = HERE / "work"
    if work.is_dir():
        shutil.rmtree(work, ignore_errors=True)
    print(json.dumps({"deleted_scope_points": deleted, "work_cleared": True}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
