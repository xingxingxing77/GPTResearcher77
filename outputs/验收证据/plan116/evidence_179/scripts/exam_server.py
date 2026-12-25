# -*- coding: utf-8 -*-
"""本地资料袋服务包装：把考卷目录按题提供给产品检索（评测工装，不改产品）。"""
from __future__ import annotations

import argparse
import importlib.util
from http.server import ThreadingHTTPServer
from pathlib import Path


def _find_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        target = parent / "outputs" / "memory_eval_v4" / "scripts" / "p130_b_wm_dossier_server.py"
        if target.is_file():
            return parent
    raise RuntimeError("cannot find repo root")


ROOT = _find_root()
SERVER_SCRIPT = ROOT / "outputs" / "memory_eval_v4" / "scripts" / "p130_b_wm_dossier_server.py"


def load_server_module():
    spec = importlib.util.spec_from_file_location("p130_b_wm_dossier_server_exam", SERVER_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load dossier server module")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frozen", action="append", required=True)
    parser.add_argument("--work", required=True)
    parser.add_argument("--port", type=int, default=8790)
    args = parser.parse_args()
    frozen_dirs = [Path(value).resolve() for value in args.frozen]
    for path in frozen_dirs:
        if not (path / "tasks.json").is_file():
            raise SystemExit(f"{path} 里没有 tasks.json")
    work = Path(args.work).resolve()
    module = load_server_module()
    work.mkdir(parents=True, exist_ok=True)
    module.FROZEN = frozen_dirs[0]
    module.WORK = work
    module.LOG_PATH = work / "server.jsonl"
    module.DOSSIER = module.Dossier(frozen_dirs)
    module.DOSSIER.port = args.port
    server = ThreadingHTTPServer(("127.0.0.1", args.port), module.Handler)
    print(f"dossier server on 127.0.0.1:{args.port} frozen={[str(p) for p in frozen_dirs]}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
