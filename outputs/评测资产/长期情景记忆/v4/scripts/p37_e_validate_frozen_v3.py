# -*- coding: utf-8 -*-
"""方向 A：frozen_set_v3 机械校验与封存（只读 + 写 manifest）。"""
import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(r"E:\GPT Researcher")
FROZEN = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen"
WORK = FROZEN / "work"
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"


def main():
    v3 = json.loads((WORK / "frozen_set_v3.json").read_text(encoding="utf-8"))
    bank = json.loads((WORK / "memory_bank_for_generator_v3.json").read_text(encoding="utf-8"))
    ids = {m["memory_id"] for m in bank["memories"]}
    qs = v3["queries"]
    errors = []

    if len(qs) != 80:
        errors.append(f"length {len(qs)} != 80")
    counts = Counter(q["label"] for q in qs)
    if counts != {"direct": 40, "partial": 16, "irrelevant": 24}:
        errors.append(f"label counts {counts}")
    layers = Counter(q.get("layer") for q in qs if q["label"] == "irrelevant")
    if layers != {"L1": 6, "L2": 6, "L3": 6, "L4": 6}:
        errors.append(f"layer counts {layers}")
    if len({q["id"] for q in qs}) != 80:
        errors.append("duplicate ids")
    for q in qs:
        if q["label"] in ("direct", "partial"):
            if not q.get("evidence"):
                errors.append(f"{q['id']} no evidence")
            for e in q.get("evidence", []):
                if e not in ids:
                    errors.append(f"{q['id']} evidence {e} not in bank")
        if q["label"] == "partial" and not q.get("missing"):
            errors.append(f"{q['id']} partial no missing")
        if q["label"] == "irrelevant":
            if q.get("evidence"):
                errors.append(f"{q['id']} irrelevant has evidence")
            if q.get("layer") not in ("L1", "L2", "L3", "L4"):
                errors.append(f"{q['id']} irrelevant bad layer")

    # 与 dev/v1/v2 同文去重
    texts = {q["q"].strip() for q in qs}
    for name, path in [
        ("dev", DEV / "dev_set_v2.json"),
        ("v1", FROZEN / "frozen_set_v1.json"),
        ("v2", FROZEN / "frozen_set_v2.json"),
    ]:
        if not path.exists():
            continue
        other = json.loads(path.read_text(encoding="utf-8"))
        other_texts = {x["q"].strip() for x in other["queries"]}
        dup = texts & other_texts
        if dup:
            errors.append(f"duplicate query text with {name}: {len(dup)}")

    used = Counter()
    for q in qs:
        for e in q.get("evidence", []):
            used[e] += 1
    if len(used) < 44:
        errors.append(f"distinct memories {len(used)} < 44")
    if used and max(used.values()) > 3:
        errors.append(f"memory used >3: {[k for k, v in used.items() if v > 3]}")

    meta = v3.get("meta", {})
    files = [str(x) for x in meta.get("files_accessed", [])]
    allowed = (["memory_bank_for_generator_v3.json"], ["generation_prompt_v3.md", "memory_bank_for_generator_v3.json"])
    if files not in allowed:
        errors.append(f"meta files_accessed {files}")

    sha = hashlib.sha256((WORK / "frozen_set_v3.json").read_bytes()).hexdigest()
    manifest = {
        "set": "frozen_set_v3",
        "path": str(WORK / "frozen_set_v3.json"),
        "sha256": sha,
        "count": len(qs),
        "counts": dict(counts),
        "layers": dict(layers),
        "distinct_memories_used": len(used),
        "max_uses_per_memory": max(used.values()) if used else 0,
        "themes": len({q.get("theme") for q in qs}),
        "validation_errors": errors,
        "meta": meta,
    }
    (FROZEN / "frozen_set_v3_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
