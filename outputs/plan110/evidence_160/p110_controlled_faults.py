# -*- coding: utf-8 -*-
"""plan/110 任务 6：受控故障六项（改动前/后各一遍）。

六项全部用计划 §8.4 的场景（缺密钥、接口空结果、HTTP 500、HTTP 429、一切正常、自定义检索器路径）。
LLM/抓取/嵌入用确定性替身（构造/替身，p110_research_harness.py）；检索器、适配器、
执行器、账本、补查循环是所选提交的真实产品代码。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PYTHON = str(ROOT / ".venv" / "Scripts" / "python.exe")
HARNESS = HERE / "p110_research_harness.py"
DOSSIER_SCRIPT = HERE / "p152_dossier_server.py"
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5r2" / "frozen"
SCENARIOS = ("key_missing", "empty", "http500", "http429", "normal", "custom")


def _base_env() -> dict[str, str]:
    env = os.environ.copy()
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)
    env.update(
        {
            "NO_PROXY": "localhost,127.0.0.1,::1",
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env


def _start_dossier(port: int, work: Path, log_path: Path):
    work.mkdir(parents=True, exist_ok=True)
    log = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            PYTHON,
            str(DOSSIER_SCRIPT),
            "--frozen",
            str(FROZEN),
            "--work",
            str(work),
            "--port",
            str(port),
        ],
        cwd=str(ROOT),
        env=_base_env(),
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    import httpx

    deadline = time.time() + 30
    while time.time() < deadline:
        try:
            r = httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=2, trust_env=False)
            if r.status_code == 200:
                return proc, log
        except Exception:
            pass
        time.sleep(0.5)
    try:
        proc.kill()
    except Exception:
        pass
    raise RuntimeError(f"dossier server on {port} not ready")


def _stop(proc) -> None:
    if proc is None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=8)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("before", "after"), required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--commit", default="")
    parser.add_argument("--dossier-port", type=int, default=8792)
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    raw_dir = HERE / f"controlled_faults_{args.phase}_raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    scenarios = [s for s in SCENARIOS if not args.only or s == args.only]
    started = time.time()
    combined = {
        "phase": args.phase,
        "repo": args.repo,
        "commit": args.commit,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "harness_note": "LLM/抓取/嵌入为确定性替身（构造/替身）；检索器、适配器、执行器、账本、补查循环为真实产品代码",
        "scenarios": {},
    }
    dossier_proc = None
    dossier_log = None
    try:
        if "custom" in scenarios:
            dossier_proc, dossier_log = _start_dossier(
                args.dossier_port,
                HERE / "work" / f"dossier_{args.phase}",
                raw_dir / "dossier_server.log",
            )
        for scenario in scenarios:
            out_json = raw_dir / f"{scenario}.json"
            log_path = raw_dir / f"{scenario}.log"
            cmd = [
                PYTHON,
                str(HARNESS),
                "--repo",
                args.repo,
                "--phase",
                args.phase,
                "--scenario",
                scenario,
                "--commit",
                args.commit,
                "--out",
                str(out_json),
                "--dossier-port",
                str(args.dossier_port),
            ]
            env = _base_env()
            if scenario == "custom":
                env["PYTHONPATH"] = str(Path(args.repo).resolve())
            t0 = time.time()
            with open(log_path, "w", encoding="utf-8") as log:
                proc = subprocess.run(
                    cmd,
                    cwd=str(Path(args.repo).resolve()),
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    timeout=180,
                )
            item = {
                "returncode": proc.returncode,
                "seconds": round(time.time() - t0, 2),
                "log_file": log_path.relative_to(HERE).as_posix(),
                "result_file": out_json.relative_to(HERE).as_posix() if out_json.is_file() else None,
            }
            if out_json.is_file():
                item["result"] = json.loads(out_json.read_text(encoding="utf-8"))
            combined["scenarios"][scenario] = item
            print(
                json.dumps(
                    {
                        "phase": args.phase,
                        "scenario": scenario,
                        "returncode": proc.returncode,
                        "zero_reason": (item.get("result") or {}).get("zero_reason_distribution"),
                        "warnings": len((item.get("result") or {}).get("warnings") or []),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
    finally:
        _stop(dossier_proc)
        if dossier_log is not None:
            try:
                dossier_log.close()
            except Exception:
                pass
    combined["finished_at"] = datetime.now().isoformat(timespec="seconds")
    combined["wall_sec"] = round(time.time() - started, 2)
    out = HERE / f"controlled_faults_{args.phase}.json"
    out.write_text(json.dumps(combined, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"phase": args.phase, "scenarios": list(combined["scenarios"]), "wall_sec": combined["wall_sec"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
