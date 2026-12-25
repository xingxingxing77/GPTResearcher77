# -*- coding: utf-8 -*-
"""多记忆合成 oracle 对照：v4 的 37 条双记忆直接查询，baseline(evidence[0]) vs treatment(evidence[0]+evidence[1])。"""
import json, os, re, sqlite3, sys, time
from pathlib import Path
import httpx
ROOT = Path(r"E:\GPT Researcher")
W = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
OUT = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/multimem"
ARK = "https://ark.cn-beijing.volces.com/api/coding"
MODEL = "glm-5.3-flash"; MAX_TOKENS = 4096
def load_key():
    if os.environ.get("ARK_API_KEY"):
        return os.environ["ARK_API_KEY"], os.environ.get("ARK_BASE_URL", ARK).rstrip("/"), os.environ.get("ARK_GATE_MODEL", MODEL)
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(ARK_API_KEY|ARK_BASE_URL|ARK_GATE_MODEL)=(.*)$", line.strip())
        if m: os.environ.setdefault(m.group(1), m.group(2).strip())
    return os.environ["ARK_API_KEY"], os.environ.get("ARK_BASE_URL", ARK).rstrip("/"), os.environ.get("ARK_GATE_MODEL", MODEL)
v4 = json.loads((W / "frozen_set_v4.json").read_text(encoding="utf-8"))
conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
summary = {r["id"][:8]: r["summary"] for r in conn.execute("SELECT id, summary FROM episodic_memories")}
conn.close()
queries = [q for q in v4["queries"] if q["label"] == "direct" and len(q.get("evidence") or []) == 2]
SYSTEM = ("你是记忆问答助手。只依据提供的记忆回答用户查询；记忆没有所问事实时，明确说“记忆中没有该信息”，不要编造。"
          "回答要简洁，保留关键数字、年份、实体名。")
def ask(client, query, mems, key, base, model):
    blocks = "\n\n".join(f"[记忆{i+1}] {mems[i]}" for i in range(len(mems)))
    user = f"用户查询：{query}\n\n可用记忆：\n{blocks}\n\n请只依据上述记忆回答。"
    body = {"model": model, "max_tokens": MAX_TOKENS, "temperature": 0.0, "system": SYSTEM, "messages": [{"role": "user", "content": user}]}
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    for attempt in range(2):
        try:
            r = client.post(f"{base}/v1/messages", headers=headers, json=body, timeout=180.0)
        except Exception:
            if attempt == 0: time.sleep(3); continue
            return None, "exception"
        if r.status_code == 200:
            data = r.json()
            return "".join(b.get("text", "") for b in data.get("content", []) if isinstance(b, dict) and b.get("type") == "text").strip(), ""
        if attempt == 0 and r.status_code in (429, 500, 502, 503, 529):
            time.sleep(5); continue
        return None, f"http {r.status_code}: {r.text[:120]}"
    return None, "unknown"
def main():
    key, base, model = load_key(); results = {}
    with httpx.Client(trust_env=False, timeout=200.0) as client:
        for idx, q in enumerate(queries, 1):
            qid = q["id"]; ev = [m for m in q.get("evidence") or [] if m in summary]
            if len(ev) < 2:
                print(qid, "skip evidence<2", ev); continue
            b, eb = ask(client, q["q"], [summary[ev[0]]], key, base, model)
            t, et = ask(client, q["q"], [summary[ev[0]], summary[ev[1]]], key, base, model)
            results[qid] = {"query": q["q"], "evidence": ev[:2], "baseline": b, "treatment": t,
                            "error_baseline": eb, "error_treatment": et}
            print(f"[{idx}/{len(queries)}] {qid} base={'ok' if b else eb} treat={'ok' if t else et}", flush=True)
            time.sleep(0.3)
    (OUT / "answers_oracle.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print("done", len(results))
if __name__ == "__main__":
    main()
