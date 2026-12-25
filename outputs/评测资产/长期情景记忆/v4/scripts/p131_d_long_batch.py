# -*- coding: utf-8 -*-
"""plan/60：长任务批跑器（LT001/LT002 单轮 + LT001 部分失败，× 2 遍）。

并行约束：
- 不同任务的单元可并行；同一任务的不同注入（LT001 smoke / LT001 v2）必须串行。
- 每跑日志带 run_id，运行器按 run_id 过滤服务日志，避免并发串扰。

用法（资料袋服务已在 8766 运行，且加载 wm_eval_long/frozen 与 wm_eval/frozen 两卷）：
    .venv/Scripts/python.exe p131_d_long_batch.py --pass 1 [--parallel 2]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
RUNNER = ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts" / "p130_c_wm_runner.py"
FROZEN = ROOT / "outputs" / "评测资产" / "工作记忆" / "长任务卷" / "frozen"
WORK = ROOT / "outputs" / "评测资产" / "工作记忆" / "长任务卷" / "work" / "p2long"
SERVER = "http://127.0.0.1:8766"
UNIT_TIMEOUT_SEC = 1800

UNITS: list[tuple[str, str]] = [
    ("LT001", "smoke"),
    ("LT002", "smoke"),
    ("LT001", "v2"),
]

_PRINT_LOCK = threading.Lock()
_TASK_LOCKS = {task: threading.Lock() for task, _ in UNITS}


def run_base(out_root: str) -> Path:
    return WORK if out_root == "p2long" else WORK.parent / out_root


def healthz() -> None:
    import httpx

    resp = httpx.get(SERVER + "/healthz", timeout=5)
    resp.raise_for_status()
    print("[lt-batch] dossier server ok", flush=True)


def run_unit(
    task: str,
    scenario: str,
    pass_no: int,
    env: dict,
    working_memory: bool = False,
    out_root: str = "p2long",
) -> dict:
    base = run_base(out_root)
    tag = f"{task}_{scenario}_p{pass_no}"
    log_path = base / f"log_{tag}.log"
    started = time.time()
    with _TASK_LOCKS[task]:
        with log_path.open("wb") as fh:
            proc = subprocess.run(
                [
                    str(PY),
                    str(RUNNER),
                    "--task",
                    task,
                    "--scenario",
                    scenario,
                    "--frozen",
                    str(FROZEN),
                    "--tag",
                    tag,
                    "--out-root",
                    out_root,
                    "--work-root",
                    str(ROOT / "outputs" / "评测资产" / "工作记忆" / "长任务卷" / "work"),
                    "--pass",
                    str(pass_no),
                ]
                + (["--working-memory"] if working_memory else []),
                cwd=str(ROOT),
                env=env,
                stdout=fh,
                stderr=subprocess.STDOUT,
                timeout=UNIT_TIMEOUT_SEC,
            )
    wall = round(time.time() - started, 1)
    meta_path = base / tag / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    row = {
        "unit": tag,
        "task": task,
        "scenario": scenario,
        "pass": pass_no,
        "exit": proc.returncode,
        "wall_sec": wall,
        "error": meta.get("error", ""),
        "report_chars": meta.get("report_chars", 0),
        "plan_n": len(meta.get("plan", [])),
        "cost_usd": meta.get("cost_usd"),
    }
    with _PRINT_LOCK:
        print(json.dumps(row, ensure_ascii=False), flush=True)
    return row


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pass", dest="pass_no", type=int, choices=[1, 2], required=True)
    parser.add_argument("--only", default=None, help="逗号分隔单元（如 LT001_smoke）")
    parser.add_argument("--parallel", type=int, default=2, help="并行单元数（默认 2）")
    parser.add_argument("--working-memory", action="store_true", help="plan/61 P0 打开账本")
    parser.add_argument("--out-root", default="p2long", help="产物子目录（默认 p2long）")
    args = parser.parse_args()

    healthz()
    base = run_base(args.out_root)
    base.mkdir(parents=True, exist_ok=True)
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

    workers = max(1, min(args.parallel, len(selected)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(
                run_unit, task, scenario, args.pass_no, env, args.working_memory, args.out_root
            )
            for task, scenario in selected
        ]
        results = [f.result() for f in futures]

    order = {f"{t}_{s}": i for i, (t, s) in enumerate(selected)}
    rows = sorted(results, key=lambda r: order[f"{r['task']}_{r['scenario']}"])
    summary = base / f"batch_pass{args.pass_no}.json"
    summary.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    failures = [r["unit"] for r in rows if r["exit"] != 0 or r["error"]]
    print(f"[lt-batch] done pass{args.pass_no}: {len(rows) - len(failures)}/{len(rows)} 正常 (parallel={workers})")
    if failures:
        print("[lt-batch] 异常:", ", ".join(failures))
    sys.exit(0 if not failures else 2)


if __name__ == "__main__":
    main()
