# -*- coding: utf-8 -*-
"""frozen_set_v8 答案生成：交付记忆（≤3 条）→ glm-5.3-flash 合成答案。

提示词与设计实验（报告 37 / p40_a）逐字相同：同一模型、temperature 0、
"只依据提供的记忆回答；没有所问事实时明确说没有，不要编造；保留关键数字/年份/实体名"。
输出：frozen/work/frozen_v8_t_answers.json
"""
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

import httpx

os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
WORK = ROOT / "outputs/memory_eval_v4/frozen/work"
DB = ROOT / "outputs/memory_eval_v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
MAX_TOKENS = 4096

SYSTEM = ("你是记忆问答助手。只依据提供的记忆回答用户查询；记忆没有所问事实时，明确说“记忆中没有该信息”，不要编造。"
          "回答要简洁，保留关键数字、年份、实体名。")

v5 = json.loads((WORK / "frozen_set_v8.json").read_text(encoding="utf-8"))
v5q = {q["id"]: q for q in v5["queries"]}
deliver = json.loads((WORK / "frozen_v8_t_s3_deliver.json").read_text(encoding="utf-8"))["rows"]

conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()

# 封存校验（评估前校验 #2，与交付层重复执行以防文件在两步之间被动过）
sha = hashlib.sha256((WORK / "frozen_set_v8.json").read_bytes()).hexdigest()
expect = json.loads((ROOT / "outputs/memory_eval_v4/frozen/frozen_set_v8_manifest.json").read_text(encoding="utf-8"))["sha256"]
assert sha == expect, f"SHA256 mismatch {sha} != {expect}"
print(f"[seal] v5 SHA256 ok {sha[:16]}…")


def load_key():
    if os.environ.get("ARK_API_KEY"):
        return os.environ["ARK_API_KEY"], os.environ.get("ARK_BASE_URL", ARK).rstrip("/"), os.environ.get("ARK_GATE_MODEL", MODEL)
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(ARK_API_KEY|ARK_BASE_URL|ARK_GATE_MODEL)=(.*)$", line.strip())
        if m:
            os.environ.setdefault(m.group(1), m.group(2).strip())
    return os.environ["ARK_API_KEY"], os.environ.get("ARK_BASE_URL", ARK).rstrip("/"), os.environ.get("ARK_GATE_MODEL", MODEL)


ARK = "https://ark.cn-beijing.volces.com/api/coding"
MODEL = "glm-5.3-flash"


def ask(client, query, mems):
    blocks = "\n\n".join(f"[记忆{i+1}] {mems[i]}" for i in range(len(mems)))
    user = f"用户查询：{query}\n\n可用记忆：\n{blocks}\n\n请只依据上述记忆回答。"
    body = {"model": MODEL, "max_tokens": MAX_TOKENS, "temperature": 0.0, "system": SYSTEM,
            "messages": [{"role": "user", "content": user}]}
    headers = {"x-api-key": KEY, "anthropic-version": "2023-06-01"}
    for attempt in range(2):
        try:
            r = client.post(f"{BASE}/v1/messages", headers=headers, json=body, timeout=180.0)
        except Exception:
            if attempt == 0:
                time.sleep(3)
                continue
            return None, "exception"
        if r.status_code == 200:
            data = r.json()
            text = "".join(b.get("text", "") for b in data.get("content", []) if isinstance(b, dict) and b.get("type") == "text")
            return text.strip(), ""
        if attempt == 0 and r.status_code in (429, 500, 502, 503, 529):
            time.sleep(5)
            continue
        return None, f"http {r.status_code}: {r.text[:120]}"
    return None, "unknown"


def main():
    global KEY, BASE, MODEL
    KEY, BASE, MODEL = load_key()
    targets = []
    for qid in sorted(deliver):
        label = deliver[qid]["label"]
        if label == "irrelevant":
            continue
        mems = [d["memory_id"] for d in deliver[qid]["delivered"]]
        if not mems:
            continue
        targets.append(qid)
    print(f"[answers] relevant queries with returns: {len(targets)}")

    results = {}
    out_path = WORK / "frozen_v8_t_answers.json"
    if out_path.exists():
        results = json.loads(out_path.read_text(encoding="utf-8"))
    with httpx.Client(trust_env=False, timeout=200.0) as client:
        for idx, qid in enumerate(targets, 1):
            if qid in results and results[qid].get("answer"):
                continue
            q = v5q[qid]
            mems = [summary[m] for m in (d["memory_id"] for d in deliver[qid]["delivered"]) if m in summary]
            ans, err = ask(client, q["q"], mems)
            results[qid] = {"query": q["q"], "label": q["label"], "delivered": [d["memory_id"] for d in deliver[qid]["delivered"]],
                            "answer": ans, "error": err}
            print(f"[{idx}/{len(targets)}] {qid} {'ok' if ans else err}", flush=True)
            time.sleep(0.3)
            out_path.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    n_ok = sum(1 for r in results.values() if r.get("answer"))
    n_err = sum(1 for r in results.values() if not r.get("answer"))
    print(f"[done] answers ok={n_ok} missing/error={n_err} -> {out_path}")


if __name__ == "__main__":
    main()
