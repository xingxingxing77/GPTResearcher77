# -*- coding: utf-8 -*-
"""plan/27 §2.4：v8 全卷校验与封存（13 个子批 → 替换（如有）→ 全卷检查 → SHA256）。

校验：条数/编号连续/label 归批/evidence ⊆ allowed/双记忆配对全局不重复/
      单记忆池内不复用/频次 ≤3/不同记忆 ≥150/部分 missing/无关分层 20×4/近重复（≥0.5 打回）。
任一不过 → 写 problems 文件并退出码 1（由 p59_g 做定向替换后重跑本脚本）。
通过 → frozen/work/frozen_set_v8.json + frozen/frozen_set_v8_manifest.json。
"""
import hashlib
import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
BASE = ROOT / "outputs/评测资产/长期情景记忆/v4"
WORK = BASE / "frozen/work"
FROZEN = BASE / "frozen"

BANK = WORK / "memory_bank_for_generator_v8.json"
ALLOC = WORK / "v8_memory_allocation.json"
AVOID = WORK / "v8_avoid_list.json"
PROBLEMS = WORK / "w8_validation_problems.json"
REPLACE_FILES = [WORK / "w8_raw_replace_r1.json", WORK / "w8_raw_replace_r2.json"]

alloc = json.loads(ALLOC.read_text(encoding="utf-8"))
bank_ids = {m["memory_id"] for m in json.loads(BANK.read_text(encoding="utf-8"))["memories"]}
assert len(bank_ids) == alloc["db_total"], (len(bank_ids), alloc["db_total"])

errors, problems = [], []


def add_err(qid, msg):
    e = f"{qid}: {msg}" if qid else msg
    errors.append(e)
    problems.append({"qid": qid, "reason": msg})


def extract_json(text):
    t = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", (text or "").strip())
    s, e = t.find("{"), t.rfind("}")
    if s < 0 or e <= s:
        return None
    try:
        return json.loads(t[s:e + 1])
    except Exception as ex:
        errors.append(f"JSON 解析失败: {ex}")
        return None


def norm(s):
    return re.sub(r"\s+", "", s).lower()


def ngrams(s, n=3):
    return {s[i:i + n] for i in range(max(0, len(s) - n + 1))} if len(s) >= n else {s}


def load_hist():
    qs = {}
    for p in (FROZEN / "frozen_set_v1.json", FROZEN / "frozen_set_v2.json",
              WORK / "frozen_set_v5.json", WORK / "frozen_set_v6.json", WORK / "frozen_set_v7.json",
              WORK / "frozen_set_w1.json", BASE / "dev/dev_set_v2.json"):
        if not p.exists():
            continue
        for q in json.loads(p.read_text(encoding="utf-8"))["queries"]:
            qs[f"{p.stem}:{q['id']}"] = norm(q["q"])
    return qs


hist = load_hist()
hist_grams = {k: ngrams(v) for k, v in hist.items()}

# 阶段一：加载 13 个子批
merged = []
raw_hashes = {}
for batch, spec in alloc["batches"].items():
    rf = WORK / f"w8_raw_{batch}.json"
    if not rf.exists():
        add_err(None, f"缺少原始响应 {rf.name}")
        continue
    raw_hashes[batch] = hashlib.sha256(rf.read_bytes()).hexdigest()
    data = extract_json(json.loads(rf.read_text(encoding="utf-8")).get("response_text", ""))
    if data is None:
        add_err(None, f"批次 {batch}: 响应里找不到合法 JSON")
        continue
    qs = data.get("queries")
    lo, hi = spec["id_range"]
    n_expect = int(hi[1:]) - int(lo[1:]) + 1
    if not isinstance(qs, list) or len(qs) != n_expect:
        add_err(None, f"批次 {batch}: queries 数量 {len(qs) if isinstance(qs, list) else '非列表'} != {n_expect}")
        continue
    for q in qs:
        q["_batch"] = batch
        merged.append(q)

# 阶段二：应用定向替换（按 id 覆盖）
revised = {}
for rf in REPLACE_FILES:
    if rf.exists():
        data = extract_json(rf.read_text(encoding="utf-8"))
        for q in (data or {}).get("queries", []):
            revised[q.get("id")] = q
if revised:
    merged = [revised.get(q.get("id"), q) for q in merged]
    for q in merged:
        if "_batch" not in q:
            for b, spec in alloc["batches"].items():
                lo, hi = spec["id_range"]
                if lo <= q.get("id", "") <= hi:
                    q["_batch"] = b
                    break
    print(f"[apply] 定向替换 {len(revised)} 题: {sorted(revised)}")
replaced_qids = sorted(revised)

# 阶段三：逐批形态检查
by_id = {}
for q in merged:
    qid = q.get("id", "?")
    if qid in by_id:
        add_err(qid, "编号重复")
    by_id[qid] = q
    batch = q.get("_batch")
    spec = alloc["batches"].get(batch)
    if not spec:
        add_err(qid, f"未知批次 {batch}")
        continue
    lo, hi = spec["id_range"]
    if not (lo <= qid <= hi):
        add_err(qid, f"编号越界（应在 {lo}–{hi}）")
    if q.get("label") != spec["label"]:
        add_err(qid, f"label {q.get('label')} 不属于批次 {batch}（应为 {spec['label']}）")
    ev = q.get("evidence")
    if not isinstance(ev, list):
        add_err(qid, "evidence 非列表")
        ev = []
    allowed = set(spec["allowed"])
    bad = [m for m in ev if m not in allowed]
    if bad:
        add_err(qid, f"evidence 含本批 allowed 之外编号 {bad}")
    if any(m not in bank_ids for m in ev):
        add_err(qid, f"evidence 含库外编号 {ev}")
    q["evidence"] = ev
    if spec["label"] == "direct_single" and len(ev) != 1:
        add_err(qid, f"单记忆直接 evidence 数 {len(ev)} != 1")
    if spec["label"] == "direct_double" and len(ev) != 2:
        add_err(qid, f"双记忆直接 evidence 数 {len(ev)} != 2")
    if spec["label"] == "partial":
        if not (1 <= len(ev) <= 2):
            add_err(qid, f"部分 evidence 数 {len(ev)} 不在 1–2")
        if not q.get("missing"):
            add_err(qid, "部分查询缺 missing 字段")
    if spec["label"] == "irrelevant":
        if ev:
            add_err(qid, "无关查询 evidence 非空")
        if q.get("layer") != spec.get("layer"):
            add_err(qid, f"无关分层 {q.get('layer')} != 本批 {spec.get('layer')}")

# 阶段四：全局约束
ids = sorted(by_id)
if len(ids) != 300 or ids != [f"Z{i:03d}" for i in range(1, 301)]:
    add_err(None, f"编号不完整或有重复（{len(ids)} 条）")

pairs = [tuple(sorted(q["evidence"])) for q in merged
         if q.get("label") == "direct_double" and len(q.get("evidence", [])) == 2]
if len(set(pairs)) != len(pairs):
    seen_pairs = set()
    for q in merged:
        if q.get("label") != "direct_double" or len(q.get("evidence", [])) != 2:
            continue
        p = tuple(sorted(q["evidence"]))
        if p in seen_pairs:
            add_err(q["id"], f"双记忆配对重复: {p}")
        else:
            seen_pairs.add(p)

single_ids = [m for q in merged if q.get("label") == "direct_single" for m in q.get("evidence", [])]
if len(set(single_ids)) != len(single_ids):
    add_err(None, "单记忆直接查询存在复用（池 A 应每题一条不同记忆）")

freq_direct, freq_partial = {}, {}
for q in merged:
    if q.get("label") == "irrelevant":
        continue
    tgt = freq_partial if q.get("label") == "partial" else freq_direct
    for m in q.get("evidence", []):
        tgt[m] = tgt.get(m, 0) + 1
for m, c in freq_partial.items():
    if c > 1:
        add_err(None, f"记忆 {m} 在部分查询出现 {c} 次，超过上限 1")
freq_total = dict(freq_direct)
for m, c in freq_partial.items():
    freq_total[m] = freq_total.get(m, 0) + c
for m, c in freq_total.items():
    if c > 3:
        add_err(None, f"记忆 {m} 全卷出现 {c} 次，超过上限 3")
distinct = len(freq_total)
if distinct < 150:
    add_err(None, f"不同记忆数 {distinct} < 150")

# 近重复：与历史 + v8 内部
grams = {}
for q in merged:
    qid = q.get("id", "?")
    g = ngrams(norm(q.get("q", "")))
    grams[qid] = g
    for k, hg in hist_grams.items():
        inter, union = len(g & hg), len(g | hg)
        if union and inter / union >= 0.5:
            add_err(qid, f"与 {k} 近重复（3字重叠 {inter/union:.2f}）→ {q.get('q','')[:40]}")
ids_sorted = sorted(grams)
for i, a in enumerate(ids_sorted):
    for b in ids_sorted[i + 1:]:
        ga, gb = grams[a], grams[b]
        union = len(ga | gb)
        if union and len(ga & gb) / union >= 0.5:
            add_err(a, f"与 {b} 卷内近重复（3字重叠 {len(ga & gb)/union:.2f}）")

if errors:
    PROBLEMS.write_text(json.dumps({"errors": errors, "problems": problems,
                                    "revised_ids": replaced_qids}, ensure_ascii=False, indent=1),
                         encoding="utf-8")
    print("[FAIL] 校验未过（问题已写 w8_validation_problems.json）：")
    seen = set()
    for e in errors:
        if e in seen:
            continue
        seen.add(e)
        print("  -", e)
    sys.exit(1)

# 封存
counts = {}
for q in merged:
    counts[q["label"]] = counts.get(q["label"], 0) + 1
layers = {}
for q in merged:
    if q["label"] == "irrelevant":
        layers[q["layer"]] = layers.get(q["layer"], 0) + 1

doc = {
    "comment": "冻结查询集 v8（plan/27）：300 条全尺寸考卷，13 个子批 API 隔离生成（请求仅含子批提示词+全库摘要+allowed 清单+历史避开清单），记忆预分配结构性保证全局约束。",
    "counts": {**counts, **layers},
    "queries": [{k: v for k, v in q.items() if not k.startswith("_")} for q in merged],
    "meta": {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": "glm-5.3-flash（火山引擎 ARK 端点）",
        "generation": "13 次子批调用（S1–S2/D1–D4/P1–P3/I1–I4）+ 定向替换（如有）",
        "raw_outputs": sorted(f"w8_raw_{b}.json" for b in alloc["batches"]),
        "revised_ids": replaced_qids,
        "distinct_memories": distinct,
        "per_memory_max": max(freq_total.values()),
        "db_total": alloc["db_total"],
        "allocation_sha256": hashlib.sha256(ALLOC.read_bytes()).hexdigest(),
        "bank_sha256": hashlib.sha256(BANK.read_bytes()).hexdigest(),
        "avoid_sha256": hashlib.sha256(AVOID.read_bytes()).hexdigest(),
    },
}
out_set = WORK / "frozen_set_v8.json"
payload = json.dumps(doc, ensure_ascii=False, indent=1).encode("utf-8")
out_set.write_bytes(payload)

inputs = {"bank": hashlib.sha256(BANK.read_bytes()).hexdigest(),
          "allocation": hashlib.sha256(ALLOC.read_bytes()).hexdigest(),
          "avoid": hashlib.sha256(AVOID.read_bytes()).hexdigest()}
for batch, h in raw_hashes.items():
    inputs[f"raw_{batch}"] = h
for rf in REPLACE_FILES:
    if rf.exists():
        inputs[rf.stem] = hashlib.sha256(rf.read_bytes()).hexdigest()
for b in alloc["batches"]:
    p = WORK / f"generation_prompt_v8_{b}.md"
    if p.exists():
        inputs[f"prompt_{b}"] = hashlib.sha256(p.read_bytes()).hexdigest()

manifest = {
    "file": "work/frozen_set_v8.json",
    "sha256": hashlib.sha256(payload).hexdigest(),
    "generated_at": doc["meta"]["generated_at"],
    "model": doc["meta"]["model"],
    "counts": doc["counts"],
    "distinct_memories": distinct,
    "revised_ids": replaced_qids,
    "near_dup_check": {"threshold": 0.5, "gram": "连续3字",
                       "covered": "历史 v1/v2/v5/v6/v7/W1/dev_set_v2 + v8 卷内"},
    "inputs_sha256": inputs,
    "preregistration": "plan/27-扩库200条与全尺寸考卷v8预注册.md",
}
(FROZEN / "frozen_set_v8_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                                                     encoding="utf-8")
print(f"[SEALED] frozen_set_v8.json 300 条 SHA256 {manifest['sha256'][:16]}… 不同记忆 {distinct} 条 单条最多 {max(freq_total.values())} 次")
print("构成:", counts, "无关分层:", layers, "替换槽位:", replaced_qids)
