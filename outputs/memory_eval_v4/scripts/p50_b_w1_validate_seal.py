# -*- coding: utf-8 -*-
"""W1 校验与封存（plan/26 §1 + 修订 3）：加载四个子批 → 应用定向替换 → 全卷校验 → SHA256 封存。

校验顺序：替换文件（如存在）按 id 应用后再做全卷检查；manifest 记录 revised_ids。
通过 → 写 frozen/work/frozen_set_w1.json 与 frozen/frozen_set_w1_manifest.json。
任何校验不过 → 退出码 1 并列出问题。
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
BASE = ROOT / "outputs/memory_eval_v4"
WORK = BASE / "frozen/work"
FROZEN = BASE / "frozen"

BANK = WORK / "memory_bank_for_generator_v7.json"
REPLACE_FILE = WORK / "w1_raw_replace_r3.json"
HISTORICAL = [
    FROZEN / "frozen_set_v1.json", FROZEN / "frozen_set_v2.json",
    WORK / "frozen_set_v5.json", WORK / "frozen_set_v6.json", WORK / "frozen_set_v7.json",
    BASE / "dev/dev_set_v2.json",
]

bank = json.loads(BANK.read_text(encoding="utf-8"))["memories"]
bank_ids = {m["memory_id"][:8] for m in bank}
assert len(bank_ids) == 118, len(bank_ids)

errors = []


def extract_json(text: str):
    t = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text.strip())
    s, e = t.find("{"), t.rfind("}")
    if s < 0 or e <= s:
        return None
    try:
        return json.loads(t[s:e + 1])
    except Exception as ex:
        errors.append(f"JSON 解析失败: {ex}")
        return None


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s).lower()


def ngrams(s: str, n=3):
    return {s[i:i + n] for i in range(max(0, len(s) - n + 1))} if len(s) >= n else {s}


def load_hist():
    qs = {}
    for p in HISTORICAL:
        if not p.exists():
            print(f"[warn] 历史集缺失，近重复检查跳过: {p.name}")
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        for q in d["queries"]:
            qs[f"{p.stem}:{q['id']}"] = norm(q["q"])
    return qs


hist = load_hist()
hist_grams = {k: ngrams(v) for k, v in hist.items()}

# 阶段一：加载四个子批 + 基础检查（编号/label/evidence 形态）
SUBS = (("1a", ("W001", "W020"), frozenset({"direct_single"}), 20),
        ("1b", ("W021", "W040"), frozenset({"direct_double"}), 20),
        ("2a", ("W041", "W056"), frozenset({"partial"}), 16),
        ("2b", ("W057", "W080"), frozenset({"irrelevant"}), 24))
raw_records = {}
merged = []
for batch, id_range, label_range, expect_n in SUBS:
    raw_records[batch] = json.loads((WORK / f"w1_raw_batch{batch}.json").read_text(encoding="utf-8"))
    data = extract_json(raw_records[batch].get("response_text", ""))
    if data is None:
        errors.append(f"批次 {batch}：响应里找不到合法 JSON")
        continue
    queries = data.get("queries")
    if not isinstance(queries, list) or len(queries) != expect_n:
        errors.append(f"批次 {batch}：queries 数量 {len(queries) if isinstance(queries, list) else '非列表'} != {expect_n}")
        continue
    for q in queries:
        qid = q.get("id", "?")
        if not (id_range[0] <= qid <= id_range[1]):
            errors.append(f"{qid}: 编号越界（应在 {id_range[0]}–{id_range[1]}）")
        if q.get("label") not in label_range:
            errors.append(f"{qid}: label {q.get('label')} 不属于本批次 {set(label_range)}")
        if not isinstance(q.get("evidence"), list):
            errors.append(f"{qid}: evidence 非列表")
        merged.append(q)

# 阶段二：应用修订 3 定向替换（r3 → r3b 顺序，后者按 id 覆盖）
REPLACE_FILES = [WORK / "w1_raw_replace_r3.json", WORK / "w1_raw_replace_r3b.json",
                 WORK / "w1_raw_replace_r3c.json"]
revised_ids = []
repq = {}
for rf in REPLACE_FILES:
    if rf.exists():
        for q in json.loads(rf.read_text(encoding="utf-8"))["queries"]:
            repq[q["id"]] = q
if repq:
    for qid, q in repq.items():
        if not isinstance(q.get("evidence"), list):
            errors.append(f"替换题 {qid}: evidence 非列表")
    revised_ids = sorted(repq)
    merged = [repq.get(q["id"], q) for q in merged]
    print(f"[apply] 应用替换 {len(revised_ids)} 题: {revised_ids}")

# 阶段三：全卷校验（evidence 诚实性形态 + 近重复 + 构成 + 频次）
for q in merged:
    qid = q.get("id", "?")
    ev = q.get("evidence", [])
    if any(m not in bank_ids for m in ev):
        errors.append(f"{qid}: evidence 含库外编号 {ev}")
    g = ngrams(norm(q.get("q", "")))
    for k, hg in hist_grams.items():
        inter = len(g & hg)
        union = len(g | hg)
        if union and inter / union >= 0.5:
            errors.append(f"{qid}: 与 {k} 近重复（连续3字重叠率 {inter/union:.2f}）→ {q.get('q','')[:40]}")

by_label = {}
for q in merged:
    by_label.setdefault(q["label"], []).append(q)
counts = {k: len(v) for k, v in by_label.items()}
expect = {"direct_single": 20, "direct_double": 20, "partial": 16, "irrelevant": 24}
for k, v in expect.items():
    if counts.get(k, 0) != v:
        errors.append(f"构成不符: {k}={counts.get(k, 0)} != {v}")

for q in by_label.get("direct_single", []):
    if len(q["evidence"]) != 1:
        errors.append(f"{q['id']}: 单记忆直接 evidence 数 {len(q['evidence'])} != 1")
for q in by_label.get("direct_double", []):
    if len(q["evidence"]) != 2:
        errors.append(f"{q['id']}: 双记忆直接 evidence 数 {len(q['evidence'])} != 2")
pairs = [frozenset(q["evidence"]) for q in by_label.get("direct_double", [])]
if len(set(pairs)) != len(pairs):
    errors.append("双记忆直接存在重复的 evidence 组合")
for q in by_label.get("partial", []):
    if not (1 <= len(q["evidence"]) <= 2):
        errors.append(f"{q['id']}: 部分 evidence 数 {len(q['evidence'])} 不在 1–2")
    if not q.get("missing"):
        errors.append(f"{q['id']}: 部分查询缺 missing 字段")
layers = {}
for q in by_label.get("irrelevant", []):
    if q.get("evidence"):
        errors.append(f"{q['id']}: 无关查询 evidence 非空")
    layers[q.get("layer")] = layers.get(q.get("layer"), 0) + 1
for L in ("L1", "L2", "L3", "L4"):
    if layers.get(L, 0) != 6:
        errors.append(f"无关分层 {L} = {layers.get(L, 0)} != 6")

freq_direct, freq_partial = {}, {}
for q in merged:
    if q["label"] == "irrelevant":
        continue
    tgt = freq_direct if q["label"] in ("direct_single", "direct_double") else freq_partial
    for m in q["evidence"]:
        tgt[m] = tgt.get(m, 0) + 1
for m, c in freq_direct.items():
    if c > 2:
        errors.append(f"记忆 {m} 在直接查询中出现 {c} 次，超过上限 2")
for m, c in freq_partial.items():
    if c > 1:
        errors.append(f"记忆 {m} 在部分查询中出现 {c} 次，超过上限 1")
freq_total = dict(freq_direct)
for m, c in freq_partial.items():
    freq_total[m] = freq_total.get(m, 0) + c
over3 = [m for m, c in freq_total.items() if c > 3]
if over3:
    errors.append(f"记忆全卷超过 3 次: {over3}")
distinct = len(freq_total)
if distinct < 72:
    errors.append(f"不同记忆数 {distinct} < 72")

ids = [q["id"] for q in merged]
if len(set(ids)) != 80 or sorted(ids) != sorted(f"W{i:03d}" for i in range(1, 81)):
    errors.append("W001–W080 编号不完整或有重复")

if errors:
    print("[FAIL] 校验未过，逐条问题：")
    for e in errors:
        print("  -", e)
    sys.exit(1)

# 封存
doc = {
    "comment": "冻结查询集 W1（plan/26，修订 2 拆批 + 修订 3 定向替换）：同蓝图扩样卷，子批 API 隔离生成（请求仅含提示词+118条摘要），未接触任何项目文件与历史读数；修订 3 替换槽位在提示词中获得碰撞题作为避开清单",
    "counts": {"direct_single": 20, "direct_double": 20, "partial": 16, "irrelevant": 24,
               "L1": 6, "L2": 6, "L3": 6, "L4": 6},
    "queries": merged,
    "meta": {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": "glm-5.3-flash（火山引擎 ARK 端点）",
        "generation": "四次拆批 API 调用（plan/26 修订 2：1a 单记忆20/1b 双记忆20/2a 部分16/2b 无关24）+ 修订 3 定向替换；请求上下文=子批提示词文件+memory_bank_for_generator_v7.json，无其他输入",
        "raw_outputs": ["w1_raw_batch1a.json", "w1_raw_batch1b.json", "w1_raw_batch2a.json", "w1_raw_batch2b.json"],
        "revised_ids": revised_ids,
        "distinct_memories": distinct,
        "per_memory_max": max(freq_total.values()),
    },
}
out_set = WORK / "frozen_set_w1.json"
payload = json.dumps(doc, ensure_ascii=False, indent=1).encode("utf-8")
out_set.write_bytes(payload)

inputs = {}
for name, p in [("prompt_1a", WORK / "generation_prompt_w1_batch1a.md"),
                ("prompt_1b", WORK / "generation_prompt_w1_batch1b.md"),
                ("prompt_2a", WORK / "generation_prompt_w1_batch2a.md"),
                ("prompt_2b", WORK / "generation_prompt_w1_batch2b.md"),
                ("bank", BANK),
                ("raw_1a", WORK / "w1_raw_batch1a.json"),
                ("raw_1b", WORK / "w1_raw_batch1b.json"),
                ("raw_2a", WORK / "w1_raw_batch2a.json"),
                ("raw_2b", WORK / "w1_raw_batch2b.json"),
                ("replace_r3", WORK / "w1_raw_replace_r3.json"),
                ("replace_r3b", WORK / "w1_raw_replace_r3b.json")]:
    if p.exists():
        inputs[name] = hashlib.sha256(p.read_bytes()).hexdigest()

manifest = {
    "file": "work/frozen_set_w1.json",
    "sha256": hashlib.sha256(payload).hexdigest(),
    "generated_at": doc["meta"]["generated_at"],
    "model": doc["meta"]["model"],
    "counts": doc["counts"],
    "distinct_memories": distinct,
    "revised_ids": revised_ids,
    "near_dup_check": {"threshold": 0.5, "gram": "连续3字", "covered_sets": [p.name for p in HISTORICAL if p.exists()]},
    "inputs_sha256": inputs,
    "preregistration": "plan/26-扩样第一步与防自测机制预注册.md（含修订 1-3）",
}
(FROZEN / "frozen_set_w1_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"[SEALED] frozen_set_w1.json  80 条  SHA256 {manifest['sha256'][:16]}…  不同记忆 {distinct} 条  单条最多 {max(freq_total.values())} 次")
print("构成:", counts, " 无关分层:", layers, " 替换槽位:", revised_ids)
