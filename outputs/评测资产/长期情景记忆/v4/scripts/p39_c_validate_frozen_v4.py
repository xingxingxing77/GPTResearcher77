# -*- coding: utf-8 -*-
import hashlib, json, sys
from collections import Counter
from pathlib import Path
ROOT = Path(r"E:\GPT Researcher")
FROZEN = ROOT / "outputs/评测资产/长期情景记忆/v4/frozen"
WORK = FROZEN / "work"
DEV = ROOT / "outputs/评测资产/长期情景记忆/v4/dev"
v4 = json.loads((WORK / "frozen_set_v4.json").read_text(encoding="utf-8"))
bank = json.loads((WORK / "memory_bank_for_generator_v4.json").read_text(encoding="utf-8"))
ids = {m["memory_id"] for m in bank["memories"]}
qs = v4["queries"]; errors = []
if len(qs) != 80: errors.append(f"length {len(qs)}")
counts = Counter(q["label"] for q in qs)
if counts != {"direct": 40, "partial": 16, "irrelevant": 24}: errors.append(f"label {counts}")
layers = Counter(q.get("layer") for q in qs if q["label"] == "irrelevant")
if layers != {"L1": 6, "L2": 6, "L3": 6, "L4": 6}: errors.append(f"layers {layers}")
if len({q["id"] for q in qs}) != 80: errors.append("dup ids")
for q in qs:
    if q["label"] in ("direct", "partial"):
        if not q.get("evidence"): errors.append(f"{q['id']} no evidence")
        for e in q.get("evidence", []):
            if e not in ids: errors.append(f"{q['id']} evidence {e} not in bank")
    if q["label"] == "partial" and not q.get("missing"): errors.append(f"{q['id']} no missing")
    if q["label"] == "irrelevant":
        if q.get("evidence"): errors.append(f"{q['id']} irrelevant evidence")
        if q.get("layer") not in ("L1", "L2", "L3", "L4"): errors.append(f"{q['id']} bad layer")
texts = {q["q"].strip() for q in qs}
for name, path in [("dev", DEV/"dev_set_v2.json"), ("v1", FROZEN/"frozen_set_v1.json"), ("v2", FROZEN/"frozen_set_v2.json"), ("v3", WORK/"frozen_set_v3.json")]:
    if path.exists():
        other = json.loads(path.read_text(encoding="utf-8"))
        dup = texts & {x["q"].strip() for x in other["queries"]}
        if dup: errors.append(f"dup with {name}: {len(dup)}")
used = Counter()
for q in qs:
    for e in q.get("evidence", []): used[e] += 1
if len(used) < 72: errors.append(f"distinct {len(used)} < 72")
if used and max(used.values()) > 3: errors.append(f"max uses {max(used.values())}")
files = [str(x) for x in v4.get("meta", {}).get("files_accessed", [])]
if files not in (["memory_bank_for_generator_v4.json"], ["generation_prompt_v4.md", "memory_bank_for_generator_v4.json"]):
    errors.append(f"files_accessed {files}")
sha = hashlib.sha256((WORK / "frozen_set_v4.json").read_bytes()).hexdigest()
man = {"set": "frozen_set_v4", "path": str(WORK/"frozen_set_v4.json"), "sha256": sha, "count": len(qs),
       "counts": dict(counts), "layers": dict(layers), "distinct_memories_used": len(used),
       "max_uses_per_memory": max(used.values()) if used else 0,
       "themes": len({q.get("theme") for q in qs}), "validation_errors": errors, "meta": v4.get("meta", {})}
(FROZEN / "frozen_set_v4_manifest.json").write_text(json.dumps(man, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({k: man[k] for k in ["sha256","count","counts","layers","distinct_memories_used","max_uses_per_memory","themes","validation_errors"]}, ensure_ascii=False, indent=1))
if errors: raise SystemExit(1)
