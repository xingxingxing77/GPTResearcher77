# -*- coding: utf-8 -*-
"""把人工题-Qoder.json 封存为 frozen_set_q2.json（Qoder 题集，AI 非真人）。

注意：文件自带声明为 AI 撰写，仅作额外题集，不计入真人基线。
ID 从 M01–M30 重映射为 Q01–Q30，source_id 保留原编号。
"""
import hashlib
import io
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
HQ = ROOT / "outputs/评测资产/长期情景记忆/v4/human_questions"
WORK = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen/work"
FROZEN = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen"
DB = ROOT / "outputs/评测资产/长期情景记忆/v4/data_gap_expanded2/mem_v3_expanded2.sqlite3"
SRC = HQ / "Qoder题-确认版-2026-11-16.json"

doc = json.loads(SRC.read_text(encoding="utf-8"))
queries = doc["queries"]
conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
bank = {r[0][:8] for r in conn.execute("SELECT id FROM episodic_memories")}
conn.close()

errors = []
if len(queries) != 30:
    errors.append(f"条数 {len(queries)} != 30")
out = []
for i, q in enumerate(queries, 1):
    qid = f"R{i:02d}"
    lab, ev = q.get("label"), q.get("evidence")
    if not isinstance(ev, list) or any(m not in bank for m in ev):
        errors.append(f"{qid}: evidence 不在库内 {ev}")
    if lab == "direct_single" and len(ev) != 1:
        errors.append(f"{qid}: 单记忆 evidence 数 {len(ev)}")
    if lab == "direct_double" and len(ev) != 2:
        errors.append(f"{qid}: 双记忆 evidence 数 {len(ev)}")
    if lab == "partial" and not (1 <= len(ev) <= 2 and q.get("missing")):
        errors.append(f"{qid}: 部分 evidence/missing 不合规")
    if lab == "irrelevant" and ev:
        errors.append(f"{qid}: 无关 evidence 非空")
    if not str(q.get("q", "")).strip():
        errors.append(f"{qid}: 空问题")
    out.append({"id": qid, "source_id": q.get("id"), "label": lab, "evidence": ev,
                "missing": q.get("missing"), "q": q.get("q")})
if errors:
    print("[FAIL]")
    for e in errors:
        print(" -", e)
    sys.exit(1)


def norm(s):
    return re.sub(r"\s+", "", s).lower()


def grams(s, n=3):
    return {s[i:i + n] for i in range(max(0, len(s) - n + 1))}


hist = []
for p in (FROZEN / "frozen_set_v1.json", FROZEN / "frozen_set_v2.json",
          WORK / "frozen_set_v5.json", WORK / "frozen_set_v6.json", WORK / "frozen_set_v7.json",
          WORK / "frozen_set_w1.json", WORK / "frozen_set_v8.json", WORK / "frozen_set_m.json"):
    if p.exists():
        for q in json.loads(p.read_text(encoding="utf-8"))["queries"]:
            hist.append((p.stem, norm(q["q"])))
hg = [(k, grams(v)) for k, v in hist]
max_ov = []
for q in out:
    g = grams(norm(q["q"]))
    best = (0.0, None)
    for k, h in hg:
        u = len(g | h)
        if u and len(g & h) / u > best[0]:
            best = (len(g & h) / u, k)
    max_ov.append({"id": q["id"], "max_3gram_jaccard": round(best[0], 3), "vs": best[1]})

counts = {}
for q in out:
    counts[q["label"]] = counts.get(q["label"], 0) + 1

payload = json.dumps({
    "comment": "Qoder 30 题确认版：AI 撰写 + GLM-5.3-flash 独立确认（非真人），仅作额外题集；不计入真人基线。",
    "provenance": "agent_authored_not_human__user_knowingly_accepted__glm_confirmed",
    "counts": counts,
    "queries": out,
    "meta": {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": SRC.name,
        "source_author": doc.get("author"),
        "source_disclosure": doc.get("disclosure"),
        "db_total": len(bank),
        "max_history_overlap": sorted(max_ov, key=lambda x: -x["max_3gram_jaccard"])[:5],
    },
}, ensure_ascii=False, indent=1).encode("utf-8")
(WORK / "frozen_set_q2.json").write_bytes(payload)
sha = hashlib.sha256(payload).hexdigest()
(FROZEN / "frozen_set_q2_manifest.json").write_text(json.dumps({
    "file": "work/frozen_set_q2.json", "sha256": sha,
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "model": "（题目由 Qoder 撰写，非真人）",
    "provenance": "agent_authored_not_human__user_knowingly_accepted__glm_confirmed",
    "counts": counts, "db_total": len(bank),
    "note": "Qoder 30 题确认版；不得计入真人基线。",
}, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"[SEALED] frozen_set_q2.json 30 条 SHA256 {sha[:16]}… 构成 {counts}")
print("最大历史重叠:", json.dumps(sorted(max_ov, key=lambda x: -x["max_3gram_jaccard"])[:3], ensure_ascii=False))
