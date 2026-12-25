# -*- coding: utf-8 -*-
"""给证据目录 outputs/plan81/evidence_125 写清单：每个文件的路径、字节数、指纹（AGENTS §0.4）。

清单里同时记下这一轮用到的样本定义（哪份卷、哪个指纹、输入取自哪里）和产品提交号，
以后核对“证据有没有被改过”就看它。清单自己不在清单里。

用法：
    .venv/Scripts/python.exe p125_e_manifest.py
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    files = []
    for path in sorted(HERE.rglob("*")):
        if not path.is_file() or path.name == "MANIFEST.json":
            continue
        files.append(
            {
                "path": str(path.relative_to(HERE)).replace("\\", "/"),
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )
    v5 = ROOT / "outputs" / "wm_eval_partial_v5" / "frozen"
    v6_draft = ROOT / "outputs" / "wm_eval_split_v6" / "draft"
    v6_frozen = ROOT / "outputs" / "wm_eval_split_v6" / "frozen"
    v6_manifest = json.loads((v6_frozen / "manifest.json").read_text(encoding="utf-8"))
    manifest = {
        "evidence": "outputs/plan81/evidence_125",
        "plan": "plan/81（第四修订稿）",
        "written_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "head_at_write": head,
        "sample_definition": {
            "direction_gate_input": "旧第五版卷 12 个任务的查询原文和当时生成的子查询，取自报告 120 的存档 outputs/plan80/evidence_123/work/p80a/P80A_<题号>_on/meta.json",
            "v5_frozen_tasks_sha256": sha256_file(v5 / "tasks.json"),
            "v6_draft_tasks_sha256": sha256_file(v6_draft / "tasks.json"),
            "v6_draft_manifest_sha256": sha256_file(v6_draft / "manifest.json"),
            "v6_frozen_tasks_sha256": v6_manifest.get("tasks_sha256"),
            "v6_frozen_volume_sha256": v6_manifest.get("volume_sha256"),
            "v6_status": "已存档（2026-12-12，修补后重审 14/14；造卷和审卷模型按用户指示放行，清单里写“未核实”）；新卷验收跑到 PG02 后被接口周额度挡住，恢复后继续",
        },
        "file_count": len(files),
        "files": files,
    }
    (HERE / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"files": len(files), "bytes": sum(f["bytes"] for f in files), "head": head}, ensure_ascii=False))


if __name__ == "__main__":
    main()
