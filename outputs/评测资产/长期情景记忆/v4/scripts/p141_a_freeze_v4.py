# -*- coding: utf-8 -*-
"""plan/71 第 1 步收尾：冻结形状卷 v4。

与 p138_e（v3 专用、核对结果写死）不同，本脚本的核对结果从实际检查文件读取，
不写死任何数字；并强制模型自报必须是 deepseek-v4.1-flash。

用法：
    .venv/Scripts/python.exe p141_a_freeze_v4.py \
        --format-json outputs/验收证据/plan71/check_format_v4.json \
        --entities-json outputs/验收证据/plan71/check_entities_v4.json \
        --probe-json outputs/验收证据/plan71/check_probe_v4.json \
        --review-json outputs/验收证据/plan71/review_v4.json

产物：outputs/评测资产/工作记忆/形状卷/v4/frozen/（draft 整体改名），manifest 含指纹、files_read、
model_self_report、各核对结果。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
BASE = ROOT / "outputs/评测资产/工作记忆/形状卷/v4"


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    h.update(p.read_bytes())
    return h.hexdigest()


def _load(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=str(BASE))
    ap.add_argument("--format-json", required=True)
    ap.add_argument("--entities-json", required=True)
    ap.add_argument("--probe-json", required=True)
    ap.add_argument("--review-json", required=True)
    args = ap.parse_args()
    base = Path(args.base)
    draft, frozen = base / "draft", base / "frozen"
    if not draft.exists():
        raise SystemExit(f"草稿目录不存在：{draft}")
    if frozen.exists():
        raise SystemExit(f"冻结目录已存在，拒绝覆盖：{frozen}")

    draft_manifest = _load(str(draft / "manifest.json"))
    model = str(draft_manifest.get("model_self_report") or "")
    if "deepseek-v4.1-flash" not in model:
        raise SystemExit(f"模型自报不是 deepseek-v4.1-flash，拒绝冻结：{model!r}")

    checks = {
        "format": _load(args.format_json),
        "entities_zero_overlap": _load(args.entities_json),
        "probe_precheck": _load(args.probe_json),
        "review": _load(args.review_json),
    }
    failed = [name for name, payload in checks.items() if not payload.get("pass", False)]
    if failed:
        raise SystemExit(f"核对未全过，拒绝冻结：{failed}")

    tasks_sha = sha256(draft / "tasks.json")
    files = {}
    for p in sorted(draft.rglob("*")):
        if p.is_file() and p.name != "manifest.json":
            files[p.relative_to(draft).as_posix()] = sha256(p)

    manifest = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "tasks_json_sha256": tasks_sha,
        "files": files,
        "files_read": draft_manifest.get("files_read", []),
        "model_self_report": model,
        "generated_by": {
            "agent_type": "会话内子代理 general-purpose（主代理不读题面）",
            "model_self_report_note": "模型标识由造卷代理在最终回复第一行与 manifest 逐字自报；用户 2026-12-06 裁定为 deepseek-v4.1-flash",
        },
        "checks": checks,
    }
    (draft / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    os.rename(draft, frozen)
    print(json.dumps({
        "frozen": str(frozen),
        "tasks_json_sha256": tasks_sha,
        "file_count": len(files),
        "model_self_report": model,
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
