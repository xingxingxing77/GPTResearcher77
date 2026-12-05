"""plan/69 第 2 步核对 2：专有名词零重复（v3 草稿 vs 全部既有考卷）。

范围（entities.json 优先，缺则从 tasks.json 的 target/distractor_facts[].entity 机械提取）：
outputs/{wm_eval/frozen, wm_eval_long/frozen, wm_eval_long/frozen_holdout,
wm_eval_shapes/frozen, wm_eval_shapes_v2/frozen, wm_eval_domains/frozen,
wm_eval_domains/holdout}
比对：精确相等或任一方向包含（禁用子串）。脚本读，主代理不读题面。
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DRAFT = ROOT / "outputs/wm_eval_shapes_v3/draft"
OUT = ROOT / "outputs/plan69/check_entities_v3.json"
EXISTING = [
    "outputs/wm_eval/frozen",
    "outputs/wm_eval_long/frozen",
    "outputs/wm_eval_long/frozen_holdout",
    "outputs/wm_eval_shapes/frozen",
    "outputs/wm_eval_shapes_v2/frozen",
    "outputs/wm_eval_domains/frozen",
    "outputs/wm_eval_domains/holdout",
]


def load_entities(frozen: Path) -> set[str]:
    ents: set[str] = set()
    ej = frozen / "entities.json"
    if ej.exists():
        raw = json.loads(ej.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and "targets" in raw:
            ents |= set(raw.get("targets") or []) | set(raw.get("distractors") or [])
        elif isinstance(raw, dict):
            for v in raw.values():
                if isinstance(v, list):
                    ents |= set(v)
        return {e for e in ents if e}
    tj = frozen / "tasks.json"
    if not tj.exists():
        return ents
    for t in json.loads(tj.read_text(encoding="utf-8")).get("tasks", []):
        if t.get("target"):
            ents.add(t["target"])
        for d in t.get("distractor_facts", []) or []:
            if d.get("entity"):
                ents.add(d["entity"])
    return {e for e in ents if e}


def main() -> int:
    draft = load_entities(DRAFT)
    problems: list[str] = []
    per_dir = {}
    for rel in EXISTING:
        existing = load_entities(ROOT / rel)
        per_dir[rel] = len(existing)
        for d in draft:
            for e in existing:
                if d == e or d in e or e in d:
                    problems.append(f"{rel}: 草稿实体『{d}』与既有实体『{e}』重合")
    # 草稿内部：targets 与 distractors 无交集
    ej = json.loads((DRAFT / "entities.json").read_text(encoding="utf-8"))
    overlap = set(ej.get("targets") or []) & set(ej.get("distractors") or [])
    if overlap:
        problems.append(f"草稿 targets 与 distractors 交集: {sorted(overlap)}")
    result = {"pass": not problems, "draft_entities": len(draft),
              "existing_counts": per_dir, "problems": problems[:40]}
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"pass": result["pass"], "draft_entities": len(draft),
                      "existing_counts": per_dir, "hits": len(problems)}, ensure_ascii=False))
    for p in problems[:20]:
        print(" -", p)
    return 0 if not problems else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
