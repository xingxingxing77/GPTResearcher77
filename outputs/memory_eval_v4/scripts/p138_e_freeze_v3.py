"""plan/69 第 2 步收尾：冻结形状卷 v3。

- 计算 tasks.json 的 SHA256 与 frozen 目录内每个文件的 SHA256；
- 写最终 manifest.json（合并草稿 manifest 的 files_read / model_self_report，
  加指纹、生成通道、核对与审卷结果）；manifest 自身不进指纹表；
- 把 outputs/wm_eval_shapes_v3/draft/ 整体改名为 frozen/。
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / "outputs/wm_eval_shapes_v3"
DRAFT = BASE / "draft"
FROZEN = BASE / "frozen"


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    h.update(p.read_bytes())
    return h.hexdigest()


def main() -> None:
    draft_manifest = json.loads((DRAFT / "manifest.json").read_text(encoding="utf-8"))
    tasks_sha = sha256(DRAFT / "tasks.json")

    files = {}
    for p in sorted(DRAFT.rglob("*")):
        if p.is_file() and p.name != "manifest.json":
            rel = p.relative_to(DRAFT).as_posix()
            files[rel] = sha256(p)

    manifest = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "tasks_json_sha256": tasks_sha,
        "files": files,
        "files_read": draft_manifest.get("files_read", []),
        "model_self_report": draft_manifest.get("model_self_report", ""),
        "generated_by": {
            "agent_type": "会话内子代理 general-purpose（主代理不读题面）",
            "model_self_report_note": "模型标识由造卷代理在最终回复第一行与 manifest 逐字自报，与用户裁定要求的 glm-5.3-flash 一致",
        },
        "checks": {
            "format": "pass（p138_b；含 files_read 门）",
            "entities_zero_overlap": "pass（p138_c；对 7 个既有考卷目录，50 实体 0 撞）",
            "probe_precheck": "pass（p138_d；61/61 事实 probe 前 3 篇命中其资料）",
            "review": "pass（独立审卷子代理 12/12；两处小瑕疵已由造卷代理修复后复检）",
            "rounds": "生成 1 次＋单点修复 2 次（SV304 F3 别名逐字；SV307-E1 字数/SV310-E2 重复段）",
        },
    }
    (DRAFT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    os.rename(DRAFT, FROZEN)
    print(json.dumps({
        "frozen": str(FROZEN),
        "tasks_json_sha256": tasks_sha,
        "file_count": len(files),
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
