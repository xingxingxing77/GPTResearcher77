# -*- coding: utf-8 -*-
"""plan/95 阈值标定（独立校准例，不用验收样本）：用本地 bge-m3 比较缺口查询与证据切片。"""
from __future__ import annotations

import json
import os
import subprocess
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
FROZEN = ROOT / "outputs" / "wm_eval_partial_v5r2" / "frozen"
OLLAMA_EXE = Path("C:/Users/LUBIYUE/AppData/Local/Programs/Ollama/ollama.exe")
GRID = [0.55, 0.60, 0.62, 0.65, 0.70]

CALIBRATION = [
    {
        "name": "cal_pos",
        "task": "PE01",
        "doc": "PE01-E1",
        "query": "珉岫菌草培育社一次进棚最多能放多少筐菌包？",
        "expected_match": True,
    },
    {
        "name": "cal_neg",
        "task": "PE04",
        "doc": "PE04-E1",
        "query": "涧禾微型气象站是否每周三下午集中更换滤纸？",
        "expected_match": False,
    },
]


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
    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}
    env = os.environ.copy()
    for key in list(env):
        if "PROXY" in key.upper() and key.upper() != "NO_PROXY":
            env.pop(key, None)
    env.update(values)
    env["NO_PROXY"] = "localhost,127.0.0.1,::1"
    env["EMBEDDING"] = "ollama:bge-m3"
    for key, value in env.items():
        if key in ("NO_PROXY", "EMBEDDING", "OLLAMA_BASE_URL"):
            os.environ[key] = value
    return env


def ensure_ollama(env: dict[str, str]):
    if wait_http("http://127.0.0.1:11434/api/tags", 3):
        return None
    log = open(HERE / "ollama_serve.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [str(OLLAMA_EXE), "serve"], cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT
    )
    if not wait_http("http://127.0.0.1:11434/api/tags", 120):
        raise RuntimeError("ollama not ready")
    return proc


def main() -> int:
    env = load_env()
    ollama_proc = ensure_ollama(env)
    try:
        from gpt_researcher.context.semantic_reuse import (
            chunk_evidence_text,
            chunk_is_negative,
            cosine_similarity,
            entity_overlap,
        )
        from gpt_researcher.memory import Memory

        embeddings = Memory("ollama", "bge-m3").get_embeddings()
        case_results = []
        for case in CALIBRATION:
            doc_path = FROZEN / "dossier" / case["task"] / f"{case['doc']}.md"
            evidence_text = doc_path.read_text(encoding="utf-8")
            chunks = chunk_evidence_text(evidence_text)
            texts = [case["query"], *chunks]
            started = time.time()
            vectors = embeddings.embed_documents(texts)
            elapsed = round(time.time() - started, 2)
            query_vec, chunk_vecs = vectors[0], vectors[1:]
            chunk_rows = []
            best = 0.0
            for chunk, vec in zip(chunks, chunk_vecs):
                score = cosine_similarity(query_vec, vec)
                neg = chunk_is_negative(chunk, case["query"])
                ent = entity_overlap(case["query"], evidence_text)
                usable = (not neg) and ent
                chunk_rows.append(
                    {
                        "chunk": chunk[:160],
                        "score": round(score, 4),
                        "negative": neg,
                        "entity_overlap": ent,
                        "usable": usable,
                    }
                )
                if usable and score > best:
                    best = score
            case_results.append(
                {
                    **case,
                    "best_usable_score": round(best, 4),
                    "embedding_seconds": elapsed,
                    "chunks": chunk_rows,
                }
            )
        grid_results = []
        for threshold in GRID:
            outcomes = []
            for row in case_results:
                matched = row["best_usable_score"] >= threshold
                outcomes.append((row["name"], matched, matched == row["expected_match"]))
            grid_results.append(
                {
                    "threshold": threshold,
                    "outcomes": outcomes,
                    "all_correct": all(ok for _, _, ok in outcomes),
                }
            )
        # 按标定规则：取满足全部校准例的最高阈值锁定
        ordered = sorted(grid_results, key=lambda row: -row["threshold"])
        chosen = None
        for row in ordered:
            if row["all_correct"]:
                chosen = row["threshold"]
                break
        payload = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "note": "独立校准例，不用于验收样本调参；选满足全部校准例的最高阈值锁定",
            "grid": GRID,
            "cases": case_results,
            "grid_results": grid_results,
            "locked_threshold": chosen,
        }
        (HERE / "threshold_pilot.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return 0 if chosen is not None else 1
    finally:
        if ollama_proc is not None:
            try:
                ollama_proc.terminate()
                ollama_proc.wait(timeout=10)
            except Exception:
                ollama_proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
