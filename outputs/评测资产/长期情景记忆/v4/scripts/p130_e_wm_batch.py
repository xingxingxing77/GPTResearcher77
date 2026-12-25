# -*- coding: utf-8 -*-
"""plan/58 P2：工作记忆基线批量运行器（20 单元 × 2 遍）。

用法（资料袋服务 p130_b 需已在 8766 运行）：
    .venv/Scripts/python.exe p130_e_wm_batch.py --pass 1
    .venv/Scripts/python.exe p130_e_wm_batch.py --pass 2

每个单元由独立子进程执行 p130_c（RUN_STATE 每进程重置），
产物：outputs/评测资产/工作记忆/标准卷/work/p2/<unit>/ + log_<unit>.log + batch_pass<N>.json
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
RUNNER = ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts" / "p130_c_wm_runner.py"
WORK = ROOT / "outputs" / "评测资产" / "工作记忆" / "标准卷" / "work" / "p2"
SERVER = "http://127.0.0.1:8766"

# plan/58 §5.1：15 常规 smoke + 2 V1 缺口 + 2 V2 来源不可达 + 1 V3 检索全失败
UNITS: list[tuple[str, str]] = [
    ("WM001", "smoke"),
    ("WM002", "smoke"),
    ("WM003", "smoke"),
    ("WM004", "smoke"),
    ("WM006", "smoke"),
    ("WM007", "smoke"),
    ("WM008", "smoke"),
    ("WM009", "smoke"),
    ("WM010", "smoke"),
    ("WM011", "smoke"),
    ("WM012", "smoke"),
    ("WM013", "smoke"),
    ("WM014", "smoke"),
    ("WM015", "smoke"),
    ("WM016", "smoke"),
    ("WM005", "smoke"),
    ("WM017", "smoke"),
    ("WM003", "v2"),
    ("WM013", "v2"),
    ("WM004", "v3"),
]

UNIT_TIMEOUT_SEC = 1800


def healthz() -> None:
    import httpx

    resp = httpx.get(SERVER + "/healthz", timeout=5)
    resp.raise_for_status()
    print("[batch] dossier server ok")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pass", dest="pass_no", type=int, choices=[1, 2], required=True)
    parser.add_argument("--only", default=None, help="逗号分隔的单元标签，调试用")
    args = parser.parse_args()

    healthz()
    WORK.mkdir(parents=True, exist_ok=True)
    selected = UNITS
    if args.only:
        wanted = {x.strip() for x in args.only.split(",") if x.strip()}
        selected = [u for u in UNITS if f"{u[0]}_{u[1]}" in wanted]
        assert selected, "未匹配到单元"

    env = dict(os.environ)
    env["NO_PROXY"] = "localhost,127.0.0.1,::1"
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)

    rows = []
    for task, scenario in selected:
        tag = f"{task}_{scenario}_p{args.pass_no}"
        log_path = WORK / f"log_{tag}.log"
        started = time.time()
        with log_path.open("wb") as fh:
            proc = subprocess.run(
                [
                    str(PY),
                    str(RUNNER),
                    "--task",
                    task,
                    "--scenario",
                    scenario,
                    "--tag",
                    tag,
                    "--out-root",
                    "p2",
                    "--pass",
                    str(args.pass_no),
                ],
                cwd=str(ROOT),
                env=env,
                stdout=fh,
                stderr=subprocess.STDOUT,
                timeout=UNIT_TIMEOUT_SEC,
            )
        wall = round(time.time() - started, 1)
        meta_path = WORK / tag / "meta.json"
        meta = {}
        if meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        row = {
            "unit": tag,
            "task": task,
            "scenario": scenario,
            "pass": args.pass_no,
            "exit": proc.returncode,
            "wall_sec": wall,
            "error": meta.get("error", ""),
            "report_chars": meta.get("report_chars", 0),
            "cost_usd": meta.get("cost_usd"),
        }
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)

    summary = WORK / f"batch_pass{args.pass_no}.json"
    summary.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    failures = [r["unit"] for r in rows if r["exit"] != 0 or r["error"]]
    print(f"[batch] done pass{args.pass_no}: {len(rows) - len(failures)}/{len(rows)} 正常")
    if failures:
        print("[batch] 异常单元:", ", ".join(failures))
    sys.exit(0 if not failures else 2)


if __name__ == "__main__":
    main()
