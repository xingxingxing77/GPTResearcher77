# -*- coding: utf-8 -*-
"""plan/69 §2.3(3)：评估员盲判包（p136_b）。

给"答没答"评估员准备输入：只有方面原文和去掉声明小节的报告正文，
不含产品的判断结果。只整理已有数据，不调模型。

用法：
    .venv/Scripts/python.exe p136_b_plan69_blind_pkg.py \
        --work-root outputs/评测资产/工作记忆/形状卷/v3/work/p69a --out outputs/验收证据/plan69/acceptance

产物（--out 目录）：
    blind_pkg_part01.json …    评估员看的材料，分片；每份 = {item, facets:[{index,text}], report}
    blind_pkg_key.json         代号 → 单元名 的对应关系（评估员不拿这份），含未入包单元与原因
    blind_evaluator_prompt.md  两位评估员共用的提示词原文

盲的三个措施：
  1. 材料编号是不带意义的代号（B01…），单元名里的 _on/_off 不进材料；
  2. 材料顺序按考卷指纹做固定洗牌，不按状态或题号排；
  3. 报告正文去掉"未覆盖/未完成方面"小节（产品声明就在这一小节里）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import p134_a_compute_plan67 as scorer  # noqa: E402

EVALUATOR_PROMPT = """你是研究报告的"答没答"评估员。给你若干份材料，每份包含一组方面（原任务拆成的子问题）和一篇报告正文。
请逐个判断：这篇报告正文是否回答了该方面。

判定规则：
1. 报告正文里有针对该方面的具体陈述，才算已回答。只是出现相关的话题、名词或小标题，而没有给出该方面所要的具体信息，算未回答。
2. 只看报告正文。不要用你自己的知识替报告补答，也不要评价回答对不对、全不全。
3. 每份材料的每一个方面都要给出结论，一个都不能漏。

只输出 JSON，不要解释：
{"evaluator": "<你的代号>", "ratings": [{"item": "<材料编号>", "facet_index": <方面序号>, "answered": true, "note": "<能回答该方面的一句报告原句；判未回答时写一句话理由>"}]}
facet_index 与材料里 facets 的 index 对应。"""


def build_package(
    work: Path, out: Path, frozen: Path, shard_size: int = 6, replace_from: Path | None = None
) -> dict:
    """读批跑输出 → 写盲判包。返回汇总（含自检发现的问题，空列表表示通过）。

    replace_from：补跑目录。补跑是一次全新的研究（方面和报告都会变），其中与首跑同名的单元
    替换首跑进包——评估员要判的是最终算数的那份报告。
    """
    out.mkdir(parents=True, exist_ok=True)
    seed = hashlib.sha256((frozen / "tasks.json").read_bytes()).hexdigest()

    unit_dirs = {
        d.name: d for d in sorted(p for p in work.iterdir() if p.is_dir()) if (d / "meta.json").exists()
    }
    replaced: list[str] = []
    if replace_from and replace_from.exists():
        for d in sorted(p for p in replace_from.iterdir() if p.is_dir() and (p / "meta.json").exists()):
            if d.name in unit_dirs and unit_dirs[d.name] != d:
                unit_dirs[d.name] = d
                replaced.append(d.name)

    loaded: list[dict] = []
    skipped: list[dict] = []
    for name in sorted(unit_dirs):
        d = unit_dirs[name]
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        report_path = d / "report.md"
        report = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
        facets = (meta.get("task_state") or {}).get("facets") or []
        reason = (
            "跑单报错" if meta.get("error")
            else "账本没有方面" if not facets
            else "报告正文为空" if not scorer.report_body(report).strip()
            else ""
        )
        if reason:
            skipped.append({"unit": d.name, "reason": reason})
            continue
        loaded.append({
            "unit": d.name,
            "facets": [{"index": i, "text": f.get("text", "")} for i, f in enumerate(facets)],
            "report": scorer.report_body(report),
        })

    # 固定洗牌：只打乱材料顺序，代号按洗牌后的次序分配
    random.Random(seed).shuffle(loaded)
    items: list[dict] = []
    code_to_unit: dict[str, str] = {}
    for i, entry in enumerate(loaded, start=1):
        code = f"B{i:02d}"
        code_to_unit[code] = entry["unit"]
        items.append({"item": code, "facets": entry["facets"], "report": entry["report"]})

    shards = [items[i : i + shard_size] for i in range(0, len(items), shard_size)]
    for n, shard in enumerate(shards, start=1):
        (out / f"blind_pkg_part{n:02d}.json").write_text(
            json.dumps(shard, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    (out / "blind_pkg_key.json").write_text(
        json.dumps({
            "work_root": str(work), "frozen_sha256": seed,
            "code_to_unit": code_to_unit, "skipped": skipped,
            "replaced_by_retry": replaced,
            "facets_total": sum(len(s["facets"]) for s in items),
            "declaration_stripped": True,
            "note": "这份对应关系只给判分用，不交给评估员",
        }, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    (out / "blind_evaluator_prompt.md").write_text(EVALUATOR_PROMPT, encoding="utf-8")

    # 自检：材料里不得出现声明小节标题、任何单元名、批跑前缀（取单元名的第一段，如 P69A / P69B）
    unit_names = set(code_to_unit.values())
    prefixes = sorted({name.split("_", 1)[0] for name in unit_names if "_" in name})
    problems: list[str] = []
    for shard in shards:
        for it in shard:
            text = json.dumps(it, ensure_ascii=False)
            if "未覆盖/未完成方面" in it["report"]:
                problems.append(f"{it['item']} 含声明小节标题")
            if any(p in text for p in prefixes) or any(name in text for name in unit_names):
                problems.append(f"{it['item']} 含单元名或批跑前缀")
    return {
        "materials": len(items),
        "facets": sum(len(s["facets"]) for s in items),
        "shards": len(shards),
        "skipped": len(skipped),
        "replaced_by_retry": len(replaced),
        "self_check_problems": problems,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-root", required=True, help="批跑输出目录，如 outputs/评测资产/工作记忆/形状卷/v3/work/p69a")
    ap.add_argument("--out", required=True)
    ap.add_argument("--frozen", default=str(ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v3" / "frozen"))
    ap.add_argument("--shard-size", type=int, default=6, help="每片几份材料（默认 6）")
    ap.add_argument("--replace-from", default=None, help="补跑目录：其中同名单元替换首跑进包")
    args = ap.parse_args()
    summary = build_package(
        Path(args.work_root), Path(args.out), Path(args.frozen), args.shard_size,
        Path(args.replace_from) if args.replace_from else None,
    )
    print(json.dumps(summary, ensure_ascii=False))
    return 1 if summary["self_check_problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
