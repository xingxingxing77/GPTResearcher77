# -*- coding: utf-8 -*-
"""plan/97 固定检索桩：按 expectations.json 的 case 规则返回 v5r2 冻结文档内容（不连网、不调模型）。"""
from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent

_LOCK = threading.Lock()
_STATE: dict = {}


def _load_expectations(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _build_rules(spec: dict) -> dict:
    rules: dict[str, dict] = {}
    for case in spec["cases"]:
        exact: dict[str, list[str]] = {}
        if case.get("seed_query"):
            exact[case["seed_query"]] = list(case.get("seed_docs") or [])
        if case.get("gap_query"):
            exact[case["gap_query"]] = list(case.get("gap_weak_docs") or [])
        if case.get("strong_query"):
            exact[case["strong_query"]] = list(case.get("strong_docs") or [])
        rules[case["id"]] = {
            "task": case["task"],
            "exact": exact,
            "fallback": list(case.get("fallback_docs") or []),
        }
    return rules


def _read_doc(frozen_dir: Path, doc_key: str) -> str:
    task, doc_id = doc_key.split("/", 1)
    return (frozen_dir / "dossier" / task / f"{doc_id}.md").read_text(encoding="utf-8")


class Handler(BaseHTTPRequestHandler):
    server_version = "plan97-stub/1.0"

    def log_message(self, fmt: str, *args) -> None:
        return

    def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _log(self, record: dict) -> None:
        log_path: Path = _STATE["log_path"]
        with _LOCK:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        qs = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        if parsed.path == "/healthz":
            self._send(200, b"ok", "text/plain")
            return
        if parsed.path.startswith("/doc/"):
            parts = parsed.path.strip("/").split("/")
            if len(parts) >= 3:
                try:
                    content = _read_doc(_STATE["frozen"], f"{parts[1]}/{parts[2]}")
                except Exception:
                    self._send(404, b"not found", "text/plain")
                    return
                self._send(200, content.encode("utf-8"), "text/markdown; charset=utf-8")
                return
            self._send(404, b"not found", "text/plain")
            return
        if parsed.path == "/search":
            case_id = qs.get("case", "")
            task = qs.get("task", "")
            query = qs.get("query", "")
            rules = _STATE["rules"].get(case_id)
            docs: list[str] = []
            matched = "unknown_case"
            if rules is not None:
                if query in rules["exact"]:
                    docs = list(rules["exact"][query])
                    matched = "exact"
                else:
                    docs = list(rules["fallback"])
                    matched = "fallback"
            results = []
            for doc_key in docs:
                try:
                    content = _read_doc(_STATE["frozen"], doc_key)
                except Exception:
                    continue
                results.append(
                    {
                        "url": f"http://127.0.0.1:{_STATE['port']}/doc/{doc_key}",
                        "raw_content": content,
                    }
                )
            self._log(
                {
                    "ts": time.time(),
                    "case": case_id,
                    "task": task,
                    "query": query,
                    "matched": matched,
                    "returned_docs": docs,
                }
            )
            self._send(200, json.dumps(results, ensure_ascii=False).encode("utf-8"))
            return
        self._send(404, b"not found", "text/plain")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--expectations", required=True)
    parser.add_argument("--frozen", required=True)
    parser.add_argument("--work", required=True)
    parser.add_argument("--port", type=int, default=8791)
    args = parser.parse_args()
    spec = _load_expectations(Path(args.expectations))
    _STATE.update(
        {
            "rules": _build_rules(spec),
            "frozen": Path(args.frozen).resolve(),
            "log_path": Path(args.work).resolve() / "server.jsonl",
            "port": args.port,
        }
    )
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"plan97 stub on 127.0.0.1:{args.port}", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
