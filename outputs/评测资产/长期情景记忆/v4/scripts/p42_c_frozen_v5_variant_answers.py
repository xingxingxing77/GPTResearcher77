# -*- coding: utf-8 -*-
"""设计实验：变体配对答案生成。只对"交付发生变化的查询"生成变体臂答案；
现状臂答案复用 frozen_v5_answers.json（同模型同提示词；缺失则补生成一次）。

输出：frozen/work/frozen_v5_variant_answers.json
"""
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
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
MAX_TOKENS = 4096
ARK = "https://ark.cn-beijing.volces.com/api/coding"
MODEL = "glm-5.3-flash"

SYSTEM = ("你是记忆问答助手。只依据提供的记忆回答用户查询；记忆没有所问事实时，明确说“记忆中没有该信息”，不要编造。"
          "回答要简洁，保留关键数字、年份、实体名。")

v5 = json.loads((WORK / "frozen_set_v5.json").read_text(encoding="utf-8"))
v5q = {q["id"]: q for q in v5["queries"]}
vd = json.loads((WORK / "frozen_v5_variant_deliver.json").read_text(encoding="utf-8"))
changed = vd["changed_vs_A"]
base_answers = json.loads((WORK / "frozen_v5_answers.json").read_text(encoding="utf-8"))

conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()


def load_key():
    if os.environ.get("ARK_API_KEY"):
        return os.environ["ARK_API_KEY"], os.environ.get("ARK_BASE_URL", ARK).rstrip("/"), os.environ.get("ARK_GATE_MODEL", MODEL)
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(ARK_API_KEY|ARK_BASE_URL|ARK_GATE_MODEL)=(.*)$", line.strip())
        if m:
            os.environ.setdefault(m.group(1), m.group(2).strip())
    return os.environ["ARK_API_KEY"], os.environ.get("ARK_BASE_URL", ARK).rstrip("/"), os.environ.get("ARK_GATE_MODEL", MODEL)


KEY, BASE, MODEL = load_key()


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
    results = {}
    out_path = WORK / "frozen_v5_variant_answers.json"
    if out_path.exists():
        results = json.loads(out_path.read_text(encoding="utf-8"))
    todo = []
    for variant in ("B1", "B2", "B3"):
        for qid in changed[variant]:
            q = v5q[qid]
            mems_v = [summary[m] for m in (vd["variants"][qid][variant] or []) if m in summary]
            mems_a = [summary[m] for m in (vd["variants"][qid]["A"] or []) if m in summary]
            todo.append((variant, qid, q["q"], mems_a, mems_v))
    print(f"[pairs] {len(todo)} 变体-查询配对")
    skipped_pairs = []
    with httpx.Client(trust_env=False, timeout=200.0) as client:
        for idx, (variant, qid, query, mems_a, mems_v) in enumerate(todo, 1):
            slot = results.setdefault(variant, {})
            rec = slot.get(qid, {})
            # 现状臂：优先复用 v5 主评答案；缺则补生成一次
            if not rec.get("A"):
                prior = base_answers.get(qid, {})
                if prior.get("answer") and vd["variants"][qid]["A"] == prior.get("delivered"):
                    rec["A"], rec["error_A"] = prior["answer"], ""
                else:
                    rec["A"], rec["error_A"] = ask(client, query, mems_a)
                    time.sleep(0.3)
            # 变体臂
            if not rec.get("V"):
                rec["V"], rec["error_V"] = ask(client, query, mems_v)
                time.sleep(0.3)
            rec.update({"query": query, "delivered_A": vd["variants"][qid]["A"],
                        "delivered_V": vd["variants"][qid][variant]})
            slot[qid] = rec
            ok_a = "ok" if rec.get("A") else (rec.get("error_A") or "?")[:24]
            ok_v = "ok" if rec.get("V") else (rec.get("error_V") or "?")[:24]
            print(f"[{idx}/{len(todo)}] {variant} {qid} A={ok_a} V={ok_v}", flush=True)
            out_path.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    for variant in ("B1", "B2", "B3"):
        for qid in changed[variant]:
            rec = results.get(variant, {}).get(qid, {})
            if not rec.get("A") or not rec.get("V"):
                skipped_pairs.append(f"{variant}/{qid}")
    (WORK / "frozen_v5_variant_answers.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[done] 配对缺失（剔除并报告）: {skipped_pairs or '无'}")


if __name__ == "__main__":
    main()
