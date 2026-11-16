# -*- coding: utf-8 -*-
"""冻结集封存：机械格式校验 + SHA256 封存为 frozen_set_v1.json。校验只做格式与引用完整性，不做内容判断。"""
import hashlib
import json
import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = Path(r"E:\GPT Researcher")
FROZEN = ROOT / "outputs/memory_eval_v4/frozen"
WORK = FROZEN / "work"

draft = json.loads((WORK / "frozen_set_draft.json").read_text(encoding="utf-8"))
bank = json.loads((WORK / "memory_bank_for_generator.json").read_text(encoding="utf-8"))
mem_ids = {m["memory_id"] for m in bank["memories"]}

errors = []
qs = draft.get("queries", [])
counts = draft.get("counts", {})

# 1) 条数与构成
from collections import Counter
labels = Counter(q.get("label") for q in qs)
layers = Counter(q.get("layer") for q in qs if q.get("label") == "irrelevant")
if len(qs) != 80:
    errors.append(f"条数 {len(qs)} != 80")
if labels.get("direct") != 40:
    errors.append(f"direct {labels.get('direct')} != 40")
if labels.get("partial") != 16:
    errors.append(f"partial {labels.get('partial')} != 16")
if labels.get("irrelevant") != 24:
    errors.append(f"irrelevant {labels.get('irrelevant')} != 24")
if layers.get("L1") != 6 or layers.get("L2") != 6 or layers.get("L3") != 6 or layers.get("L4") != 6:
    errors.append(f"layer 分布 {dict(layers)} != 各6")
for k, v in counts.items():
    actual = labels.get(k, layers.get(k))
    if k in ("L1", "L2", "L3", "L4"):
        actual = layers.get(k)
    elif k in ("direct", "partial", "irrelevant"):
        actual = labels.get(k)
    else:
        continue
    if actual != v:
        errors.append(f"counts[{k}]={v} 与实际 {actual} 不符")

# 2) id 唯一且连续
ids = [q.get("id") for q in qs]
if len(set(ids)) != len(ids):
    errors.append("id 有重复")
if ids != [f"F{i:03d}" for i in range(1, 81)]:
    errors.append("id 不是 F001–F080 连续")

# 3) 必需字段
for q in qs:
    qid = q.get("id")
    if not q.get("q"):
        errors.append(f"{qid} 缺 q")
    if not q.get("theme"):
        errors.append(f"{qid} 缺 theme")
    ev = q.get("evidence")
    if q["label"] in ("direct", "partial"):
        if not ev or not (1 <= len(ev) <= 2):
            errors.append(f"{qid} [{q['label']}] evidence 数量 {ev}")
        for m in ev or []:
            if m not in mem_ids:
                errors.append(f"{qid} evidence 编号不存在: {m}")
    if q["label"] == "partial" and not q.get("missing"):
        errors.append(f"{qid} partial 缺 missing")
    if q["label"] == "irrelevant":
        if ev:
            errors.append(f"{qid} irrelevant evidence 应为空")
        if q.get("layer") not in ("L1", "L2", "L3", "L4"):
            errors.append(f"{qid} layer 非法: {q.get('layer')}")

# 4) meta 声明
meta = draft.get("meta", {})
for k in ("generated_by", "generated_at", "files_accessed", "declaration"):
    if not meta.get(k):
        errors.append(f"meta 缺 {k}")

# 5) 重复问题文本
texts = [q["q"] for q in qs]
if len(set(texts)) != len(texts):
    errors.append("查询文本有重复")

if errors:
    print("格式校验失败：")
    for e in errors:
        print(" -", e)
    raise SystemExit(1)

# 封存：规范 JSON 落盘 + SHA256
sealed_path = FROZEN / "frozen_set_v1.json"
sealed_path.write_text(json.dumps(draft, ensure_ascii=False, indent=1), encoding="utf-8")
sha = hashlib.sha256(sealed_path.read_bytes()).hexdigest()

manifest = {
    "note": "冻结查询集 v1 封存记录。封存后不得修改；评估前用本清单校验 SHA256。",
    "file": "outputs/memory_eval_v4/frozen/frozen_set_v1.json",
    "sha256": sha,
    "sealed_at": "2026-11-11",
    "size_bytes": sealed_path.stat().st_size,
    "counts": {"total": len(qs), **dict(labels), **{f"layer_{k}": v for k, v in dict(layers).items()}},
    "generated_by": meta.get("generated_by"),
    "declaration": meta.get("declaration"),
    "generator_files_accessed": meta.get("files_accessed"),
    "validation": "机械格式校验通过（条数/构成/id连续/字段齐全/引用存在/无重复文本）；未做内容判断（生成者自检 + 评估阶段独立复核）",
}
(FROZEN / "frozen_set_v1_manifest.json").write_text(
    json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
print("格式校验通过，已封存。")
print("SHA256:", sha)
print("counts:", manifest["counts"])
