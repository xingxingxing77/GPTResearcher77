# -*- coding: utf-8 -*-
"""Serve the frozen partial-answer v5 dossier."""
from __future__ import annotations

import argparse
import importlib.util
from http.server import ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5" / "frozen"
V4_FROZEN = ROOT / "outputs" / "wm_eval_partial_v4" / "frozen"
WORK = ROOT / "outputs" / "plan80" / "evidence_123" / "work"
SERVER_SCRIPT = ROOT / "outputs" / "memory_eval_v4" / "scripts" / "p130_b_wm_dossier_server.py"


def load_server_module():
    spec = importlib.util.spec_from_file_location("p130_b_wm_dossier_server_v4", SERVER_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load dossier server module")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8767)
    args = parser.parse_args()
    module = load_server_module()
    WORK.mkdir(parents=True, exist_ok=True)
    module.FROZEN = FROZEN
    module.WORK = WORK
    module.LOG_PATH = WORK / "server.jsonl"
    module.DOSSIER = module.Dossier([FROZEN, V4_FROZEN])
    module.DOSSIER.port = args.port
    server = ThreadingHTTPServer(("127.0.0.1", args.port), module.Handler)
    print(f"dossier server on 127.0.0.1:{args.port} frozen={FROZEN}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
