# -*- coding: utf-8 -*-
"""plan/97 弱证据阈值标定（独立校准例，不用验收样本）：本地 bge-m3 计算查询与来源切片最大余弦。"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5r2" / "frozen" / "dossier"


def wait_http(url: str, timeout_s: int) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            if httpx.get(url, timeout=3, trust_env=False).status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(1.5)
    return False


def load_env() -> dict[str, str]:
    import os

    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    for key in list(os.environ):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            os.environ.pop(key, None)
    env = dict(values)
    env["NO_PROXY"] = "localhost,127.0.0.1,::1"
    os.environ["NO_PROXY"] = env["NO_PROXY"]
    for key in ("EMBEDDING", "OLLAMA_BASE_URL"):
        if key in env:
            os.environ[key] = env[key]
    return env


def main() -> int:
    spec = json.loads((HERE / "calibration_examples.json").read_text(encoding="utf-8"))
    env = load_env()
    if not wait_http("http://127.0.0.1:11434/api/tags", 10):
        raise SystemExit("Ollama 11434 not ready")
    from gpt_researcher.context.model import Origin, SourceDocument
    from gpt_researcher.context.weak_evidence import source_chunks
    from gpt_researcher.memory import Memory

    embeddings = Memory("ollama", "bge-m3").get_embeddings()
    rows = []
    started_all = time.time()
    for example in spec["examples"]:
        doc_path = FROZEN / example["task"] / f"{example['doc']}.md"
        doc = SourceDocument(
            url=doc_path.name,
            title=example["doc"],
            content=doc_path.read_text(encoding="utf-8"),
            origin=Origin.WEB,
        )
        chunks = source_chunks(doc)
        texts = [example["query"], *chunks]
        started = time.time()
        vectors = embeddings.embed_documents(texts)
        elapsed = round(time.time() - started, 2)
        query_vector, chunk_vectors = vectors[0], vectors[1:]
        scores = []
        for chunk, vector in zip(chunks, chunk_vectors):
            dot = sum(a * b for a, b in zip(query_vector, vector))
            na = sum(a * a for a in query_vector) ** 0.5
            nb = sum(b * b for b in vector) ** 0.5
            scores.append(round(dot / (na * nb) if na and nb else 0.0, 4))
        best = max(scores) if scores else 0.0
        rows.append(
            {
                **example,
                "score": best,
                "embedding_seconds": elapsed,
                "chunks": [
                    {"chunk": chunk[:160], "score": score}
                    for chunk, score in zip(chunks, scores)
                ],
            }
        )
    grid_results = []
    for threshold in spec["grid"]:
        outcomes = []
        for row in rows:
            predicted_strong = row["score"] >= threshold
            outcomes.append(
                {
                    "name": row["name"],
                    "score": row["score"],
                    "predicted_strong": predicted_strong,
                    "expected_strong": row["expected_strong"],
                    "correct": predicted_strong == row["expected_strong"],
                }
            )
        grid_results.append(
            {
                "threshold": threshold,
                "all_correct": all(item["correct"] for item in outcomes),
                "outcomes": outcomes,
            }
        )
    chosen = None
    for item in sorted(grid_results, key=lambda item: -item["threshold"]):
        if item["all_correct"]:
            chosen = item["threshold"]
            break
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "dataset": "outputs/wm_eval_partial_v5r2/frozen",
        "embedding": "ollama:bge-m3",
        "note": "独立校准例，不用于验收样本调参；按 selection_rule 取最高正确阈值",
        "grid": spec["grid"],
        "examples": rows,
        "grid_results": grid_results,
        "locked_threshold": chosen,
        "total_seconds": round(time.time() - started_all, 2),
    }
    (HERE / "weak_threshold_pilot.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({k: payload[k] for k in ("generated_at", "locked_threshold", "total_seconds")}, ensure_ascii=False, indent=1))
    for row in rows:
        print(f"{row['name']:14s} score={row['score']:.4f} expected_strong={row['expected_strong']}")
    return 0 if chosen is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
