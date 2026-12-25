# -*- coding: utf-8 -*-
"""把 GLM-5.3-flash 代理确认后的 30 条题封存为 frozen_set_m.json。

性质：AI 起草 + AI 代理确认（非真人），只作"代理题臂"，不得当人工题引用。
校验：M01–M30 连续、label 形态、evidence 在 238 条库内、部分有 missing、无关为空。
另记录与 v8/历史题的 3 字最大重叠（只作泄漏参考，不因此拒绝：真人题可能自然撞题）。
输出：frozen/work/frozen_set_m.json + frozen/frozen_set_m_manifest.json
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
SRC = HQ / "代理题-确认版-2026-11-16.json"

doc = json.loads(SRC.read_text(encoding="utf-8"))
queries = doc["queries"]
conn = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
bank = {r[0][:8] for r in conn.execute("SELECT id FROM episodic_memories")}
conn.close()

errors = []
ids = [q["id"] for q in queries]
if ids != [f"M{i:02d}" for i in range(1, 31)]:
    errors.append(f"编号不是 M01–M30 连续: {ids}")
for q in queries:
    qid = q["id"]
    lab, ev = q.get("label"), q.get("evidence")
    if lab not in ("direct_single", "direct_double", "partial", "irrelevant"):
        errors.append(f"{qid}: label {lab}")
    if not isinstance(ev, list) or any(m not in bank for m in ev):
        errors.append(f"{qid}: evidence 不在库内 {ev}")
    if lab == "direct_single" and len(ev) != 1:
        errors.append(f"{qid}: 单记忆 evidence 数 {len(ev)}")
    if lab == "direct_double" and len(ev) != 2:
        errors.append(f"{qid}: 双记忆 evidence 数 {len(ev)}")
    if lab == "partial" and not (1 <= len(ev) <= 2 and q.get("missing")):
        errors.append(f"{qid}: 部分查询 evidence/missing 不合规")
    if lab == "irrelevant" and ev:
        errors.append(f"{qid}: 无关查询 evidence 非空")
    if not str(q.get("q", "")).strip():
        errors.append(f"{qid}: 空问题")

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
          WORK / "frozen_set_w1.json", WORK / "frozen_set_v8.json"):
    if p.exists():
        for q in json.loads(p.read_text(encoding="utf-8"))["queries"]:
            hist.append((p.stem, norm(q["q"])))
hg = [(k, grams(v)) for k, v in hist]
max_ov = []
for q in queries:
    g = grams(norm(q["q"]))
    best = (0.0, None)
    for k, h in hg:
        u = len(g | h)
        if u and len(g & h) / u > best[0]:
            best = (len(g & h) / u, k)
    max_ov.append({"id": q["id"], "max_3gram_jaccard": round(best[0], 3), "vs": best[1]})

counts = {}
for q in queries:
    counts[q["label"]] = counts.get(q["label"], 0) + 1

payload = json.dumps({
    "comment": "30 条代理题（AI 起草 + GLM-5.3-flash 代理确认，非真人）：只作代理题臂，不得当人工题引用。",
    "provenance": "agent_draft_not_human",
    "counts": counts,
    "queries": queries,
    "meta": {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "confirmation_model": "glm-5.3-flash（火山引擎 ARK）",
        "db_total": len(bank),
        "max_history_overlap": sorted(max_ov, key=lambda x: -x["max_3gram_jaccard"])[:5],
        "source": SRC.name,
    },
}, ensure_ascii=False, indent=1).encode("utf-8")
(WORK / "frozen_set_m.json").write_bytes(payload)
sha = hashlib.sha256(payload).hexdigest()
(FROZEN / "frozen_set_m_manifest.json").write_text(json.dumps({
    "file": "work/frozen_set_m.json", "sha256": sha,
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "model": "glm-5.3-flash（代理确认）",
    "provenance": "agent_draft_not_human",
    "counts": counts,
    "db_total": len(bank),
    "note": "30 条代理题；与历史题最大 3 字重叠见 frozen_set_m.json meta，不因此拒绝。",
}, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"[SEALED] frozen_set_m.json 30 条 SHA256 {sha[:16]}… 构成 {counts}")
print("最大历史重叠:", json.dumps(sorted(max_ov, key=lambda x: -x["max_3gram_jaccard"])[:3], ensure_ascii=False))
