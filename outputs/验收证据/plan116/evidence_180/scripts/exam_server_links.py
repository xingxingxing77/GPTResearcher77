# -*- coding: utf-8 -*-
"""本地资料袋搜索服务（链接版）：搜索只返回链接与标题，正文由 /doc/ 页面提供，供抓取工序真实抓取。

评测工装，不改产品；资料袋格式兼容 plan102/计划 111 的 tasks.json + dossier/<task_id>/*.md。
"""
from __future__ import annotations

import argparse
import html
import importlib.util
import json
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


def _find_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        target = parent / "outputs" / "memory_eval_v4" / "scripts" / "p130_b_wm_dossier_server.py"
        if target.is_file():
            return parent
    raise RuntimeError("cannot find repo root")


ROOT = _find_root()
BASE_SCRIPT = ROOT / "outputs" / "memory_eval_v4" / "scripts" / "p130_b_wm_dossier_server.py"


def _load_base():
    spec = importlib.util.spec_from_file_location("p130_b_wm_dossier_server_links", BASE_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load dossier server module")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BASE = _load_base()
DOSSIER = None
LOG_PATH = None
LOCK = None


class Handler(BaseHTTPRequestHandler):
    server_version = "exam-links/1.0"

    def log_message(self, fmt: str, *args) -> None:
        return

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        qs = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        if parsed.path == "/healthz":
            self._send(200, b"ok", "text/plain")
            return
        if parsed.path == "/search":
            task_id = qs.get("task", "")
            query = qs.get("query", "")
            stage = qs.get("stage", "unknown")
            if task_id not in DOSSIER.tasks:
                self._send(404, b'{"error":"unknown task"}')
                return
            code, results, label = DOSSIER.search(task_id, query, stage, qs.get("sq", ""))
            links = [
                {
                    "url": item["url"],
                    "title": item["url"].rsplit("/", 1)[-1],
                    "href": item["url"],
                }
                for item in results
            ]
            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            with LOG_PATH.open("a", encoding="utf-8") as fh:
                fh.write(
                    json.dumps(
                        {
                            "ts": time.time(),
                            "task": task_id,
                            "query": query,
                            "stage": stage,
                            "sq": qs.get("sq", ""),
                            "returned_doc_ids": [x["title"] for x in links],
                            "status": label,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
            if code == 500:
                self._send(500, b'{"error":"injected failure"}')
                return
            self._send(200, json.dumps(links, ensure_ascii=False).encode("utf-8"))
            return
        match = re.match(r"^/doc/([^/]+)/([^/]+)$", parsed.path)
        if match:
            task_id, doc_id = match.group(1), match.group(2)
            docs = DOSSIER.docs.get(task_id) or {}
            content = docs.get(doc_id)
            if content is None:
                self._send(404, b"not found", "text/plain; charset=utf-8")
                return
            body = (
                "<!doctype html><html><head><meta charset='utf-8'>"
                f"<title>{html.escape(doc_id)}</title></head><body><article>"
                f"{html.escape(content)}</article></body></html>"
            )
            self._send(200, body.encode("utf-8"), "text/html; charset=utf-8")
            return
        self._send(404, b'{"error":"not found"}')


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frozen", action="append", required=True)
    parser.add_argument("--work", required=True)
    parser.add_argument("--port", type=int, default=8790)
    args = parser.parse_args()
    global DOSSIER, LOG_PATH
    frozen_dirs = [Path(v).resolve() for v in args.frozen]
    for path in frozen_dirs:
        if not (path / "tasks.json").is_file():
            raise SystemExit(f"{path} 里没有 tasks.json")
    work = Path(args.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    DOSSIER = BASE.Dossier(frozen_dirs)
    DOSSIER.port = args.port
    LOG_PATH = work / "server.jsonl"
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"exam links server on 127.0.0.1:{args.port} frozen={[str(p) for p in frozen_dirs]}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
