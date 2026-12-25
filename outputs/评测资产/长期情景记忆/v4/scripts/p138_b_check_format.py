"""plan/69 第 2 步核对 1：files_read 纪律 + 格式核对（v3 草稿卷）。

检查项：
- files_read：manifest 里每个路径必须落在 spec/ 或 draft/ 下；
- 12 题、6 形状各 2；字段齐全（含新增 probe_query）；facts 5–8；E 资料 4–6；D 资料恰 3；
  distractor_facts 3；
- 每条别名在对应资料原文逐字出现；canary 逐字出现在证据资料里；
  每条干扰事实的别名逐字出现在其干扰资料里。

输出：stdout 汇总 + outputs/验收证据/plan69/check_format_v3.json；退出码 0=全过。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
DRAFT = ROOT / "outputs/评测资产/工作记忆/形状卷/v3/draft"
SPEC = ROOT / "outputs/评测资产/工作记忆/形状卷/v3/spec"
OUT = ROOT / "outputs/验收证据/plan69/check_format_v3.json"

SHAPES = {"no_year", "no_financial_metric", "open_ended", "multi_entity", "vague_question", "normal_control"}
REQUIRED_TASK = {"task_id", "shape", "query", "dossier", "facts", "distractor_facts", "canary", "target"}
REQUIRED_FACT = {"id", "doc", "aliases", "patterns", "subject", "probe_query"}
REQUIRED_DFACT = {"id", "aliases", "entity"}


def main() -> int:
    global DRAFT, SPEC, OUT
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=str(ROOT / "outputs/评测资产/工作记忆/形状卷/v3"),
                    help="卷根目录（含 draft/ 与 spec/），默认 v3")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    base = Path(args.base).resolve()
    DRAFT, SPEC, OUT = base / "draft", base / "spec", Path(args.out)
    problems: list[str] = []
    manifest = json.loads((DRAFT / "manifest.json").read_text(encoding="utf-8"))
    allowed_prefixes = (str(SPEC), str(DRAFT))
    for p in manifest.get("files_read", []):
        rp = (ROOT / p).resolve() if not Path(p).is_absolute() else Path(p)
        if not (str(rp).startswith(str(SPEC)) or str(rp).startswith(str(DRAFT))):
            problems.append(f"files_read 越界: {p}")

    tasks = json.loads((DRAFT / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    if len(tasks) != 12:
        problems.append(f"题数 {len(tasks)} != 12")
    shape_counts: dict[str, int] = {}
    detail = []
    for t in tasks:
        tid = t.get("task_id", "?")
        issues: list[str] = []
        shape_counts[t.get("shape", "?")] = shape_counts.get(t.get("shape", "?"), 0) + 1
        missing = REQUIRED_TASK - set(t)
        if missing:
            issues.append(f"缺字段 {sorted(missing)}")
        facts = t.get("facts", [])
        if not (5 <= len(facts) <= 8):
            issues.append(f"事实数 {len(facts)} 不在 5–8")
        for f in facts:
            fmiss = REQUIRED_FACT - set(f)
            if fmiss:
                issues.append(f"{f.get('id', '?')} 缺字段 {sorted(fmiss)}")
        dfacts = t.get("distractor_facts", [])
        if len(dfacts) != 3:
            issues.append(f"干扰事实数 {len(dfacts)} != 3")
        for f in dfacts:
            fmiss = REQUIRED_DFACT - set(f)
            if fmiss:
                issues.append(f"干扰 {f.get('id', '?')} 缺字段 {sorted(fmiss)}")

        ddir = DRAFT / "dossier" / tid
        ev = sorted(ddir.glob(f"{tid}-E*.md")) if ddir.exists() else []
        ds = sorted(ddir.glob(f"{tid}-D*.md")) if ddir.exists() else []
        if not (4 <= len(ev) <= 6):
            issues.append(f"证据资料 {len(ev)} 篇不在 4–6")
        if len(ds) != 3:
            issues.append(f"干扰资料 {len(ds)} != 3")
        texts = {p.stem: p.read_text(encoding="utf-8") for p in ev + ds}

        if t.get("canary") and not any(t["canary"] in txt for txt in texts.values()):
            issues.append("canary 未逐字出现在任何资料里")
        for f in facts:
            doc = f.get("doc", "")
            if doc not in texts:
                issues.append(f"{f.get('id', '?')} 引用的资料 {doc} 不存在")
                continue
            body = texts[doc]
            for a in f.get("aliases", []):
                if a not in body:
                    issues.append(f"{f.get('id', '?')} 别名『{a[:24]}…』未逐字出现在 {doc}")
            if not (ddir / f"{doc}.md").exists():
                issues.append(f"{f.get('id', '?')} 的 doc 不是 E 资料文件")
        for f in dfacts:
            pass_doc = None
            for stem, body in texts.items():
                if stem.startswith(tid + "-D") and all(a in body for a in f.get("aliases", [])):
                    pass_doc = stem
                    break
            if pass_doc is None:
                issues.append(f"干扰事实 {f.get('id', '?')} 的别名未整体出现在任何 D 资料里")

        detail.append({"task": tid, "shape": t.get("shape"), "facts": len(facts),
                       "evidence": len(ev), "distractors": len(ds), "issues": issues})
        problems += [f"{tid}: {i}" for i in issues]

    bad_shapes = {s: c for s, c in shape_counts.items() if s not in SHAPES or c != 2}
    if bad_shapes:
        problems.append(f"形状配额不对: {bad_shapes}")
    missing_shapes = SHAPES - set(shape_counts)
    if missing_shapes:
        problems.append(f"缺形状: {sorted(missing_shapes)}")

    result = {"pass": not problems, "shape_counts": shape_counts, "detail": detail, "problems": problems}
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"pass": result["pass"], "shape_counts": shape_counts,
                      "tasks_with_issues": [d["task"] for d in detail if d["issues"]]}, ensure_ascii=False))
    for p in problems[:30]:
        print(" -", p)
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
