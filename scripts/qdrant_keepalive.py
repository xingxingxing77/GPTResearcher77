# -*- coding: utf-8 -*-
"""云端 Qdrant 保活：发一次只读请求，避免免费档闲置 7 天被清空集合。

用法：python scripts/qdrant_keepalive.py
结果追加到 outputs/备份保活/qdrant_backup/keepalive.log（只记时间/集合数/主库点数，不记密钥）。
"""
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import httpx
from dotenv import load_dotenv

load_dotenv(ROOT / ".env")
BASE_URL = (os.environ.get("MEMORY_QDRANT_URL") or "").rstrip("/")
API_KEY = os.environ.get("QDRANT_API_KEY") or None
LOG = ROOT / "outputs" / "备份保活" / "qdrant_backup" / "keepalive.log"
MAIN = "gptr_memory_eval_v4_expanded2"


def main():
    if not BASE_URL:
        print("缺少 MEMORY_QDRANT_URL")
        return 1
    headers = {"api-key": API_KEY} if API_KEY else {}
    try:
        with httpx.Client(base_url=BASE_URL, headers=headers, timeout=30, trust_env=False) as c:
            r = c.get("/collections")
            r.raise_for_status()
            names = [x["name"] for x in r.json()["result"]["collections"]]
            n_main = 0
            if MAIN in names:
                n_main = c.get(f"/collections/{MAIN}").json()["result"].get("points_count", 0)
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} OK collections={len(names)} {MAIN}={n_main}"
        print(line)
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
        return 0
    except Exception as exc:
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} FAIL {type(exc).__name__}: {exc}"
        print(line)
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
