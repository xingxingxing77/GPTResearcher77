"""plan/69 第 2 步核对 2：专有名词零重复（v3 考卷 vs 全部既有考卷）。

范围（7 个目录）：
outputs/{wm_eval/frozen, wm_eval_long/frozen, wm_eval_long/frozen_holdout,
wm_eval_shapes/frozen, wm_eval_shapes_v2/frozen, wm_eval_domains/frozen,
wm_eval_domains/holdout}
比对：精确相等或任一方向包含（禁用子串）。脚本读，主代理不读题面。

用法：
    .venv/Scripts/python.exe p138_c_check_entities.py [--draft <卷目录>] [--out <结果json>]
    --draft 默认 outputs/评测资产/工作记忆/形状卷/v3/draft；草稿目录已清理时传 frozen 目录（实体清单相同）。

2026-12-05 修复读取缺陷：旧版只认"平铺"的 entities.json（{targets:[...], distractors:[...]}），
且只要文件存在就不回头读任务文件。领域卷的 entities.json 是按题号分组的两层结构，
留出卷的任务文件叫 holdout_tasks.json——这两份此前各读出 0 个实体，等于没参与比对。
现在的读法：entities.json 里所有字符串列表全收（不分层数）＋ 任务文件（tasks.json /
holdout_tasks.json）里 target 与 distractor_facts[].entity 全收，两路取并集。
输出新增 per_volume，写明每个目录各路各读到多少个；终端只打印计数与打码的命中项，
实体原文只写进结果 json。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
OUT = ROOT / "outputs/验收证据/plan69/check_entities_v3.json"
EXISTING = [
    "outputs/评测资产/工作记忆/标准卷/frozen",
    "outputs/评测资产/工作记忆/长任务卷/frozen",
    "outputs/评测资产/工作记忆/长任务卷/frozen_holdout",
    "outputs/评测资产/工作记忆/形状卷/v1/frozen",
    "outputs/评测资产/工作记忆/形状卷/v2/frozen",
    "outputs/评测资产/工作记忆/领域卷/frozen",
    "outputs/评测资产/工作记忆/领域卷/holdout",
]


def _collect_strings(node, out: set[str]) -> None:
    """递归收集任意层级里字符串列表中的非空字符串。"""
    if isinstance(node, list):
        for item in node:
            if isinstance(item, str):
                if item.strip():
                    out.add(item.strip())
            else:
                _collect_strings(item, out)
    elif isinstance(node, dict):
        for value in node.values():
            _collect_strings(value, out)


def load_entities_with_sources(frozen: Path) -> tuple[set[str], dict]:
    """返回 (实体集合, 各来源计数)。两路取并集：实体清单文件 ＋ 任务文件里的目标/干扰实体。"""
    from_lists: set[str] = set()
    ej = frozen / "entities.json"
    if ej.exists():
        _collect_strings(json.loads(ej.read_text(encoding="utf-8")), from_lists)
    from_tasks: set[str] = set()
    task_files = 0
    for name in ("tasks.json", "holdout_tasks.json"):
        tj = frozen / name
        if not tj.exists():
            continue
        task_files += 1
        payload = json.loads(tj.read_text(encoding="utf-8"))
        tasks = payload.get("tasks", []) if isinstance(payload, dict) else payload
        for t in tasks:
            if t.get("target") and str(t["target"]).strip():
                from_tasks.add(str(t["target"]).strip())
            for d in t.get("distractor_facts", []) or []:
                if d.get("entity") and str(d["entity"]).strip():
                    from_tasks.add(str(d["entity"]).strip())
    return from_lists | from_tasks, {
        "entities_json": len(from_lists),
        "task_files": task_files,
        "from_tasks": len(from_tasks),
        "only_in_tasks": len(from_tasks - from_lists),
    }


def load_entities(frozen: Path) -> set[str]:
    """某卷的全部实体（供反查等其他脚本调用）。"""
    return load_entities_with_sources(frozen)[0]


def _mask(text: str) -> str:
    """终端展示用：只留首字与长度，实体原文只进结果文件。"""
    return f"{text[:1]}{'*' * (len(text) - 1)}（{len(text)} 字）" if text else ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--draft", default=str(ROOT / "outputs/评测资产/工作记忆/形状卷/v3/draft"))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--extra-volume", action="append", default=[],
                    help="额外参与比对的既有卷目录（可重复），如 v4 造卷时加 outputs/评测资产/工作记忆/形状卷/v3/frozen")
    args = ap.parse_args()
    draft_dir = Path(args.draft)
    draft = load_entities(draft_dir)
    problems: list[dict] = []
    per_dir: dict[str, int] = {}
    per_volume: dict[str, dict] = {}
    for rel in list(EXISTING) + list(args.extra_volume):
        existing, sources = load_entities_with_sources(ROOT / rel)
        per_dir[rel] = len(existing)
        per_volume[rel] = sources
        for d in draft:
            for e in existing:
                if d == e or d in e or e in d:
                    problems.append({"volume": rel, "exam_entity": d, "existing_entity": e})
    # 考卷内部：targets 与 distractors 无交集
    ej_path = draft_dir / "entities.json"
    overlap = set()
    if ej_path.exists():
        ej = json.loads(ej_path.read_text(encoding="utf-8"))
        overlap = set(ej.get("targets") or []) & set(ej.get("distractors") or [])
    for name in sorted(overlap):
        problems.append({"volume": "考卷内部", "exam_entity": name, "existing_entity": name})
    result = {"pass": not problems, "draft_entities": len(draft), "draft_dir": str(draft_dir),
              "existing_counts": per_dir, "per_volume": per_volume,
              "targets_distractors_overlap": len(overlap), "problems": problems}
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"pass": result["pass"], "draft_entities": len(draft),
                      "existing_counts": per_dir, "per_volume": per_volume,
                      "hits": len(problems)}, ensure_ascii=False, indent=1))
    for p in problems[:20]:
        print(f" - {p['volume']}: 考卷实体 {_mask(p['exam_entity'])} "
              f"与既有实体 {_mask(p['existing_entity'])} 重合")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
