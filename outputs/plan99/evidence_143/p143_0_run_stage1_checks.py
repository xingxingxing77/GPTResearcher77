# -*- coding: utf-8 -*-
"""plan/99 阶段一检查执行器：把门1、前端单测/类型检查、编译与形状审计输出存入证据目录。"""
from __future__ import annotations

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
    # 工作树以 core.autocrlf=true 签出，冻结卷 tasks.json 为 CRLF，而考卷指纹按原始 LF 记录；
    # 跑门 1 时临时还原为 LF（与仓库 blob 一致），跑完恢复工作树原样，避免改动冻结数据状态。
    original = FROZEN_V3.read_bytes()
    normalized = original.replace(b"\r\n", b"\n")
    note_path = HERE / "environment_note.txt"
    note_path.write_text(
        "工作树签出把 outputs/wm_eval_shapes_v3/frozen/tasks.json 转成了 CRLF，"
        "门 1 的考卷指纹测试按仓库 blob（LF）校验；运行门 1 前临时换行为 LF，跑完恢复 CRLF。\n",
        encoding="utf-8",
    )
    exits: dict[str, int] = {}
    try:
        if normalized != original:
            FROZEN_V3.write_bytes(normalized)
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
    finally:
        FROZEN_V3.write_bytes(original)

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
        [PYTHON, "outputs/plan99/evidence_143/p143_a_audit.py"],
        ROOT,
    )
    print(exits)
    return 0 if all(code == 0 for code in exits.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
