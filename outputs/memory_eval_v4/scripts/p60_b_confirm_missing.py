# -*- coding: utf-8 -*-
"""补确认单条代理题（默认 M17）：同一 GLM-5.3-flash 确认口径，成功后并入确认版。

用法：python -I p60_b_confirm_missing.py M17
"""
import asyncio
import io
import json
import os
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
os.environ["NO_PROXY"] = "localhost,127.0.0.1,::1"
import httpx

ROOT = Path(r"E:\GPT Researcher")
HQ = ROOT / "outputs/memory_eval_v4/human_questions"
DRAFT = HQ / "代理题-2026-11-16.json"
BANK = HQ / "记忆摘要包-123条-2026-11-15.json"
OUT = HQ / "代理题-确认版-2026-11-16.json"
REPORT = HQ / "代理题-确认报告-2026-11-16.json"
TARGET = sys.argv[1] if len(sys.argv) > 1 else "M17"
TIMEOUT_S = 240.0

draft = json.loads(DRAFT.read_text(encoding="utf-8"))
bank = json.loads(BANK.read_text(encoding="utf-8"))["memories"]
by_id = {m["memory_id"]: m for m in bank}
all_sum = {m["memory_id"]: m["summary"] for m in bank}
q = next(x for x in draft["queries"] if x["id"] == TARGET)
all_q = [{"id": x["id"], "label": x["label"], "q": x["q"]} for x in draft["queries"]]


def load_key():
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(ARK_API_KEY|ARK_BASE_URL|ARK_GATE_MODEL)=(.*)$", line.strip())
        if m:
            os.environ.setdefault(m.group(1), m.group(2).strip())
    return (os.environ["ARK_API_KEY"],
            os.environ.get("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/coding"),
            os.environ.get("ARK_GATE_MODEL", "glm-5.3-flash"))


KEY, BASE, MODEL = load_key()

ev_texts = "\n\n".join(f"[{m}] {all_sum.get(m, '（库里没有这个编号）')}" for m in q.get("evidence", []))
user = f"""给你 30 条待确认的测试题，以及整个记忆库的全部 123 条摘要。请逐条核对并只输出一个 JSON。

判定规则：
- direct_single：evidence 恰好 1 条，且该摘要能**完整回答**查询的所有关键事实；不够或有多条都算不通过。
- direct_double：evidence 恰好 2 条，查询问的两个事实分别落在两条摘要里，**缺一不可**；任一条单独就能答全、或只有一条包含关键事实，都算不通过。
- partial：evidence 1–2 条能回答查询的一部分；`missing` 必须如实说明库里缺什么，且该缺失内容在全部 123 条摘要里确实不存在；若库里其实有，算不通过。
- irrelevant：全库没有任何记忆能提供有用信息；若某条摘要能回答或部分回答，算不通过。
- 另外检查：问题是否自然、是否与 30 条中的另一条语义重复。

待确认题目（30 条）：
{json.dumps(all_q, ensure_ascii=False, indent=0)}

当前题（{q['id']}）：
{json.dumps({'id': q['id'], 'label': q['label'], 'q': q['q'], 'evidence': q.get('evidence', []), 'missing': q.get('missing')}, ensure_ascii=False)}

当前题标注的证据摘要（完整）：
{ev_texts}

全部 123 条摘要：
{json.dumps({k: all_sum[k] for k in sorted(all_sum)}, ensure_ascii=False, indent=0)}

只输出 JSON：
{{"id": "{q['id']}", "verdict": "keep|fix|drop", "label_ok": true/false, "evidence_ok": true/false,
  "missing_ok": true/false/null, "natural_ok": true/false, "duplicate_of": [],
  "corrected_label": "direct_single|direct_double|partial|irrelevant", "corrected_evidence": [],
  "corrected_missing": null, "reason": "一句话说明"}}"""


async def main():
    body = {"model": MODEL, "max_tokens": 16384, "temperature": 0.0,
            "system": "你是独立的人工题核验员，只依据摘要判断，只输出 JSON。",
            "messages": [{"role": "user", "content": user}]}
    async with httpx.AsyncClient(trust_env=False, timeout=TIMEOUT_S) as client:
        out = None
        for _ in range(3):
            r = await client.post(f"{BASE}/v1/messages", headers={"x-api-key": KEY, "anthropic-version": "2023-06-01"},
                                  json=body, timeout=TIMEOUT_S)
            if r.status_code == 200:
                text = "".join(b.get("text", "") for b in r.json().get("content", [])
                               if isinstance(b, dict) and b.get("type") == "text")
                m = re.search(r"\{[\s\S]*\}", text)
                if m:
                    try:
                        out = json.loads(m.group(0))
                        break
                    except Exception:
                        pass
            await asyncio.sleep(5)
    if out is None:
        raise SystemExit(f"[FAIL] {TARGET} 确认仍失败")
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if out["verdict"] == "drop":
        raise SystemExit(f"[DROP] {TARGET}: {out.get('reason')}——不并入，保持 29 条")
    cand = dict(q)
    if out["verdict"] == "fix":
        cand = {**q, "label": out.get("corrected_label") or q["label"],
                "evidence": out.get("corrected_evidence") or q.get("evidence", []),
                "missing": out.get("corrected_missing", q.get("missing"))}
    ev = cand.get("evidence", [])
    assert cand["label"] in ("direct_single", "direct_double", "partial", "irrelevant")
    assert all(m in by_id for m in ev)
    assert (cand["label"] != "direct_single" or len(ev) == 1)
    assert (cand["label"] != "direct_double" or len(ev) == 2)
    assert (cand["label"] != "partial" or (1 <= len(ev) <= 2 and cand.get("missing")))
    assert (cand["label"] != "irrelevant" or not ev)

    doc = json.loads(OUT.read_text(encoding="utf-8"))
    doc["queries"] = sorted([x for x in doc["queries"] if x["id"] != TARGET] + [cand], key=lambda x: x["id"])
    con = doc.setdefault("confirmation", {})
    con["kept"] = len(doc["queries"])
    con["note"] = con.get("note", "") + f"；{TARGET} 补确认并入"
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")

    rep = json.loads(REPORT.read_text(encoding="utf-8"))
    rep["counts"]["keep"] = len(doc["queries"])
    rep["dropped"] = [d for d in rep.get("dropped", []) if d.get("id") != TARGET]
    if out["verdict"] == "fix":
        rep["fixed"].append({"id": TARGET, "before": q, "after": cand, "reason": out.get("reason")})
    rep["rows"] = [r for r in rep.get("rows", []) if r.get("id") != TARGET] + [{"id": TARGET, **out}]
    REPORT.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[OK] {TARGET} 并入，确认版共 {len(doc['queries'])} 条")


asyncio.run(main())
