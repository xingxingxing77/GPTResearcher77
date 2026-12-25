# -*- coding: utf-8 -*-
"""plan/99 阶段一检查执行器：把门1、前端单测/类型检查、编译与形状审计输出存入证据目录。"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PYTHON = os.environ.get("GPTR_VENV_PYTHON", "E:/GPT Researcher/.venv/Scripts/python.exe")
FRONTEND = ROOT / "frontend" / "nextjs"
FROZEN_V3 = ROOT / "outputs" / "wm_eval_shapes_v3" / "frozen" / "tasks.json"


def _env() -> dict[str, str]:
    env = os.environ.copy()
    env["NO_PROXY"] = "localhost,127.0.0.1,::1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    return env


def run(name: str, cmd: list[str], cwd: Path) -> int:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        env=_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    output = (proc.stdout or "") + (proc.stderr or "")
    (HERE / name).write_text(f"{output}\nexit={proc.returncode}\n", encoding="utf-8")
    print(f"{name}: exit={proc.returncode}")
    return proc.returncode


def main() -> int:
    # 冻结 JSON 已从主工作区恢复为原始 LF 字节，并用 git update-index --assume-unchanged
    # 保持工作树干净（不提交这些文件）；门 1 直接使用原始文件运行。
    hashes = {}
    for rel in (
        "outputs/wm_eval_shapes_v3/frozen/tasks.json",
        "outputs/wm_eval/frozen/tasks.json",
        "outputs/wm_eval_long/multiturn.json",
    ):
        hashes[rel] = hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()
    (HERE / "frozen_hashes.json").write_text(
        json.dumps(hashes, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (HERE / "environment_note.txt").write_text(
        "工作树冻结 JSON 已按主工作区原始 LF 字节恢复（至少核对 wm_eval_shapes_v3/frozen/tasks.json、"
        "wm_eval/frozen/tasks.json、wm_eval_long/multiturn.json 等），并用 git update-index "
        "--assume-unchanged 保持工作树干净且不提交这些文件；门 1 直接使用恢复后的 LF 文件运行。\n",
        encoding="utf-8",
    )
    exits: dict[str, int] = {}
    exits["gate1"] = run(
        "gate1_stdout.txt",
        [PYTHON, "-m", "pytest", "tests/memory", "-q"],
        ROOT,
    )
    exits["related_backend"] = run(
        "backend_related_tests_stdout.txt",
        [
            PYTHON,
            "-m",
            "pytest",
            "tests/test_websocket_manager.py",
            "tests/test_trace_task_isolation.py",
            "tests/test_multi_agents_partial_replan.py",
            "tests/test_multi_agents_workflow_smoke.py",
            "tests/test_report_type_enum.py",
            "tests/test_localization_zh.py",
            "-q",
        ],
        ROOT,
    )

    npm = shutil.which("npm") or "npm"
    npx = shutil.which("npx") or "npx"
    exits["tsc"] = run("tsc_stdout.txt", [npx, "tsc", "--noEmit"], FRONTEND)
    exits["frontend_unit"] = run("frontend_unit_stdout.txt", [npm, "run", "test:unit"], FRONTEND)
    exits["compileall"] = run(
        "compileall_stdout.txt",
        [
            PYTHON,
            "-m",
            "compileall",
            "-q",
            "multi_agents",
            "backend/server",
            "tests/memory/test_working_memory_multi_agent_task_memory.py",
        ],
        ROOT,
    )
    exits["audit"] = run(
        "audit_stdout.txt",
        [PYTHON, "outputs/plan99/evidence_148/p143_a_audit.py"],
        ROOT,
    )
    print(exits)
    return 0 if all(code == 0 for code in exits.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
