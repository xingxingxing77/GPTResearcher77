# -*- coding: utf-8 -*-
"""plan/105：重跑门 1、定向单测、compileall 与前端 tsc，写 gate_checks.json。"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LOGS = HERE / "logs"
PYTHON = os.environ.get("GPTR_VENV_PYTHON", "E:/GPT Researcher/.venv/Scripts/python.exe")


def _summary(output: str) -> str:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    for line in reversed(lines):
        if "passed" in line or "failed" in line or "error" in line.lower():
            return line
    return lines[-1] if lines else ""


def run(name: str, cmd: list[str], cwd: Path | None = None) -> dict:
    env = os.environ.copy()
    env["NO_PROXY"] = "localhost,127.0.0.1,::1"
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        cmd,
        cwd=str(cwd or ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    output = (proc.stdout or "") + (proc.stderr or "")
    log_path = LOGS / f"{name}.log"
    log_path.write_text(output, encoding="utf-8")
    return {
        "ok": proc.returncode == 0,
        "exit_code": proc.returncode,
        "summary": _summary(output),
        "log": str(log_path.relative_to(HERE)).replace("\\", "/"),
    }


def main() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    gate: dict = {"checked_at": datetime.now().isoformat(timespec="seconds")}
    gate["pytest"] = run(
        "pytest_tests_memory",
        [PYTHON, "-m", "pytest", "tests/memory", "-q"],
    )
    gate["short_term_tests"] = run(
        "pytest_short_term_memory",
        [PYTHON, "-m", "pytest", "tests/memory/test_short_term_memory.py", "-q"],
    )
    gate["no_id_compat"] = run(
        "pytest_no_id_compat",
        [
            PYTHON,
            "-m",
            "pytest",
            "tests/memory/test_short_term_memory.py::test_prompt_is_identical_without_state_and_appends_block_with_state",
            "-q",
        ],
    )
    gate["compileall"] = run(
        "compileall",
        [PYTHON, "-m", "compileall", "-q", "backend/chat", "backend/server/app.py", "backend/server/server_utils.py"],
    )
    tsc_name = "tsc.cmd" if os.name == "nt" else "tsc"
    tsc = ROOT / "frontend" / "nextjs" / "node_modules" / ".bin" / tsc_name
    gate["tsc"] = run("tsc_noEmit", [str(tsc), "--noEmit", "--pretty", "false"], cwd=ROOT / "frontend" / "nextjs")
    gate["all_ok"] = all(bool(gate[k].get("ok")) for k in ("pytest", "short_term_tests", "no_id_compat", "compileall", "tsc"))
    (HERE / "gate_checks.json").write_text(json.dumps(gate, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"all_ok": gate["all_ok"], "pytest": gate["pytest"]["summary"], "short_term": gate["short_term_tests"]["summary"], "tsc": gate["tsc"]["ok"]}, ensure_ascii=False))
    return 0 if gate["all_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
