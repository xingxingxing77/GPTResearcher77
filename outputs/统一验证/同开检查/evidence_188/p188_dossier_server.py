# -*- coding: utf-8 -*-
"""plan/81 验收用的本地资料袋服务：把存档考卷的资料袋按题提供给产品检索。

做法沿用报告 120（outputs/plan80/evidence_123/p150_c_dossier_server_p80.py，
底层是 outputs/memory_eval_v4/scripts/p130_b_wm_dossier_server.py），
只把考卷目录、工作目录和端口做成参数。纯本地词面打分，不调用模型、不连库。

用法：
    .venv/Scripts/python.exe p125_f_dossier_server.py --frozen <存档考卷目录> [--frozen <另一个>] --work <工作目录> --port 8767
"""
from __future__ import annotations

import argparse
import importlib.util
from http.server import ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parents[4]  # outputs/统一验证/同开检查/evidence_188 -> repo root
SERVER_SCRIPT = ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts" / "p130_b_wm_dossier_server.py"


def load_server_module():
    spec = importlib.util.spec_from_file_location("p130_b_wm_dossier_server_plan81", SERVER_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load dossier server module")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frozen", action="append", required=True, help="存档考卷目录；可重复")
    parser.add_argument("--work", required=True, help="工作目录（服务日志写在这里）")
    parser.add_argument("--port", type=int, default=8767)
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
