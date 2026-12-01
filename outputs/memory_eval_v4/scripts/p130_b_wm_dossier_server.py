# -*- coding: utf-8 -*-
"""plan/58 P0：工作记忆评测资料袋服务（BM25 + stage/role 日志 + V2/V3 注入）。

用法：
    .venv/Scripts/python.exe p130_b_wm_dossier_server.py --port 8766

接口：
    GET /search?task=WM001&query=...&stage=prewarm|subquery&role=...&sq=...
        -> [{url, raw_content}]（BM25 top-3，含注入规则）
    GET /healthz -> 200 "ok"
    GET /inject?task=WM001&mode=clear|exclude_doc|fail_all_subquery[&doc=WM001-E2]

日志：outputs/wm_eval/work/server.jsonl，每次检索一行。
"""
from __future__ import annotations

import argparse
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[3]
FROZEN = ROOT / "outputs" / "wm_eval" / "frozen"
WORK = ROOT / "outputs" / "wm_eval" / "work"
LOG_PATH = WORK / "server.jsonl"

_LOCK = threading.Lock()


def tokens(text: str) -> list[str]:
    text = text.lower()
    words = re.findall(r"[a-z0-9]+", text)
    cjk = re.findall(r"[\u4e00-\u9fff]", text)
    bigrams = ["".join(pair) for pair in zip(cjk, cjk[1:])]
    return words + bigrams


class Dossier:
    def __init__(self) -> None:
        payload = json.loads((FROZEN / "tasks.json").read_text(encoding="utf-8"))
        self.tasks = {t["task_id"]: t for t in payload["tasks"]}
        self.docs: dict[str, dict[str, str]] = {}
        for task in payload["tasks"]:
            task_dir = FROZEN / "dossier" / task["task_id"]
            docs = {}
            for p in sorted(task_dir.glob("*.md")):
                doc_id = f"{task['task_id']}-{p.stem}"
                docs[doc_id] = p.read_text(encoding="utf-8")
            self.docs[task["task_id"]] = docs
        self.injection: dict[str, dict] = {}

    def set_injection(self, task_id: str, mode: str, doc: str | None) -> dict:
        with _LOCK:
            if mode == "clear":
                self.injection.pop(task_id, None)
            else:
                self.injection[task_id] = {"mode": mode, "doc": doc}
            return dict(self.injection.get(task_id, {"mode": "clear"}))

    def score(self, query: str, content: str) -> int:
        q_tokens = set(tokens(query))
        if not q_tokens:
            return 0
        doc_tokens = tokens(content)
        counts: dict[str, int] = {}
        for t in doc_tokens:
            if t in q_tokens:
                counts[t] = counts.get(t, 0) + 1
        return sum(min(c, 3) for c in counts.values())

    def search(self, task_id: str, query: str, stage: str) -> tuple[int, list[dict], str]:
        """返回 (status_code, results, status_label)。"""
        task_docs = self.docs.get(task_id, {})
        inject = self.injection.get(task_id, {"mode": "clear", "doc": None})

        if inject.get("mode") == "fail_all_subquery" and stage == "subquery":
            return 500, [], "fail500"

        ranked = []
        for doc_id, content in task_docs.items():
            s = self.score(query, content)
            if s > 0:
                ranked.append((s, doc_id))
        ranked.sort(key=lambda x: (-x[0], x[1]))
        top = [doc_id for _, doc_id in ranked[:3]]

        label = "ok"
        if inject.get("mode") == "exclude_doc" and inject.get("doc") in top:
            top = [d for d in top if d != inject["doc"]]
            label = "excluded"

        results = [
            {
                "url": f"http://127.0.0.1:{self.port}/doc/{task_id}/{doc_id}",
                "raw_content": task_docs[doc_id],
            }
            for doc_id in top
        ]
        return 200, results, label

    def log(self, record: dict) -> None:
        with _LOCK:
            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            with LOG_PATH.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")


DOSSIER = Dossier()


class Handler(BaseHTTPRequestHandler):
    server_version = "wm-dossier/1.0"

    def log_message(self, fmt: str, *args) -> None:  # 静默默认日志
        return

    def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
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

        if parsed.path == "/inject":
            task_id = qs.get("task", "")
            mode = qs.get("mode", "clear")
            state = DOSSIER.set_injection(task_id, mode, qs.get("doc"))
            self._send(200, json.dumps(state, ensure_ascii=False).encode("utf-8"))
            return

        if parsed.path == "/search":
            task_id = qs.get("task", "")
            query = qs.get("query", "")
            stage = qs.get("stage", "unknown")
            role = qs.get("role", "")
            sq = qs.get("sq", "")
            if task_id not in DOSSIER.tasks:
                self._send(404, b'{"error":"unknown task"}')
                return
            code, results, label = DOSSIER.search(task_id, query, stage)
            returned_ids = [r["url"].rsplit("/", 1)[-1] for r in results]
            DOSSIER.log(
                {
                    "ts": time.time(),
                    "task": task_id,
                    "query": query,
                    "stage": stage,
                    "role": role,
                    "sq": sq,
                    "returned_doc_ids": returned_ids,
                    "status": label,
                }
            )
            if code == 500:
                self._send(500, b'{"error":"injected failure"}')
                return
            self._send(200, json.dumps(results, ensure_ascii=False).encode("utf-8"))
            return

        self._send(404, b'{"error":"not found"}')


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    DOSSIER.port = args.port
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"dossier server on 127.0.0.1:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
