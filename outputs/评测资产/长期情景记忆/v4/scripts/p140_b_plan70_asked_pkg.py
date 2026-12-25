# -*- coding: utf-8 -*-
"""plan/70 §2.3(3)："是不是用户问的"盲判包（p140_b）。

给评估员准备输入：每份材料 = 用户原始问题（题面）＋ 这个单元剪过括号的方面文字。
不含报告正文、不含声明门（产品）的任何结果。只整理已有数据，不调模型。

用法：
    .venv/Scripts/python.exe p140_b_plan70_asked_pkg.py \
        --work-root outputs/评测资产/工作记忆/形状卷/v3/work/p69a --out outputs/验收证据/plan70/gate_calibration

产物（--out 目录，文件名带 asked_ 前缀，与"答没答"盲判包分开）：
    asked_pkg_part01.json …    评估员看的材料，分片；每份 = {item, query, facets:[{index,text}]}
    asked_pkg_key.json         代号 → 单元名 对应关系（评估员不拿这份），含被剪掉/跳过的方面与原因
    asked_evaluator_prompt.md  两位评估员共用的提示词原文（判定标准同 plan/70 附录 B，措辞独立撰写）

盲的措施：代号不带意义（Q01…）、顺序按考卷指纹固定洗牌、材料里只有题面与剪过括号的方面文字。
剪括号用判分器 p134_a.strip_bracketed（与产品实现由测试钉住一致）；
剪完为空或括号不闭合的方面不进材料（它们永远不会印，无需评估），原因记进钥匙文件。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT / "outputs" / "评测资产" / "长期情景记忆" / "v4" / "scripts"))
import p134_a_compute_plan67 as scorer  # noqa: E402

EVALUATOR_PROMPT = """你是研究报告的把关评估员。给你若干份材料，每份包含一个用户的原始问题和一组准备写进报告末尾"未覆盖/未完成方面"小节的条目。
请逐条判断：这条条目问的事，是不是用户原始问题所问的。

判定规则：
1. 一条算"用户问到的"，当且仅当它问的事能由原始问题的字面意思直接展开得到。对"怎么样、如何、有哪些"这类泛问法做通常意义的展开（现状、原因、成效、问题、后续安排等），算用户问到的。
2. 条目里出现了原始问题没有提到的具体事物——具体的项目、产品、业务、事件、地点、机构、数字或专有名称——算"超出"。只看原始问题、不看任何资料就想不出来的具体事物，就是超出。
3. 只依据原始问题和这一条的文字判断，不要用你自己的知识补充，也不要评价这一条问得好不好。
4. 每份材料的每一条都要给出结论，一个都不能漏。

只输出 JSON，不要解释：
{"evaluator": "<你的代号>", "ratings": [{"item": "<材料编号>", "facet_index": <条目序号>, "asked_by_user": true, "note": "<一句话理由>"}]}
facet_index 与材料里 facets 的 index 对应。"""


def build_package(works: list[Path], out: Path, frozen: Path, shard_size: int = 6,
                  replace_from: Path | None = None) -> dict:
    """读批跑输出 → 写"是不是用户问的"盲判包。返回汇总（含自检问题，空列表＝通过）。

    works：一个或多个批跑输出目录（旧数据校准 36 个单元跨 p69a 与 p69a_pass2 两个目录，
    合成一个包；新跑验收按遍各建各的包，评估员标签独立成套）。
    replace_from：补跑目录；其中与首跑同名的单元替换首跑进包（补跑是一次全新的研究，
    方面和报告都会变；评估员要判的是最终算数的那份），与 p136_b 同口径。
    """
    out.mkdir(parents=True, exist_ok=True)
    seed = hashlib.sha256(
        b"|plan70-asked-v1|".join(w.as_posix().encode() for w in works)
        + (b"||" + replace_from.as_posix().encode() if replace_from else b"")
        + b"||" + (frozen / "tasks.json").read_bytes()
    ).hexdigest()

    loaded: list[dict] = []
    skipped: list[dict] = []
    excluded_total = 0
    for work in works:
        for d in sorted(p for p in work.iterdir() if p.is_dir()):
            if not (d / "meta.json").exists():
                continue
            if replace_from is not None and (replace_from / d.name / "meta.json").exists():
                continue  # 同名补跑存在：以补跑为准，首跑不进包
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            facets = (meta.get("task_state") or {}).get("facets") or []
            if not facets:
                skipped.append({"unit": d.name, "reason": "账本没有方面"})
                continue
            query = meta.get("query") or ""
            kept = []
            excluded = []
            for i, f in enumerate(facets):  # 与判分器 facet_accounting 同一顺序（列表序，不按 facet_id 排）
                pruned = scorer.strip_bracketed(f.get("text", ""))
                if pruned is None:
                    excluded.append({"facet_index": i, "reason": "unclosed"})
                elif not pruned:
                    excluded.append({"facet_index": i, "reason": "empty"})
                else:
                    kept.append({"index": i, "text": pruned})
            excluded_total += len(excluded)
            if not kept:
                skipped.append({"unit": d.name, "reason": "剪括号后没有可评估条目"})
                continue
            loaded.append({"unit": d.name, "query": query, "facets": kept,
                           "excluded": excluded})
    if replace_from is not None:
        for d in sorted(p for p in replace_from.iterdir() if p.is_dir()):
            if not (d / "meta.json").exists():
                continue
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            facets = (meta.get("task_state") or {}).get("facets") or []
            if not facets:
                skipped.append({"unit": d.name, "reason": "账本没有方面（补跑）"})
                continue
            kept, excluded = [], []
            for i, f in enumerate(facets):
                pruned = scorer.strip_bracketed(f.get("text", ""))
                if pruned is None:
                    excluded.append({"facet_index": i, "reason": "unclosed"})
                elif not pruned:
                    excluded.append({"facet_index": i, "reason": "empty"})
                else:
                    kept.append({"index": i, "text": pruned})
            excluded_total += len(excluded)
            if not kept:
                skipped.append({"unit": d.name, "reason": "剪括号后没有可评估条目（补跑）"})
                continue
            loaded.append({"unit": d.name, "query": meta.get("query") or "",
                           "facets": kept, "excluded": excluded})

    random.Random(seed).shuffle(loaded)
    items: list[dict] = []
    code_to_unit: dict[str, str] = {}
    for i, entry in enumerate(loaded, start=1):
        code = f"Q{i:02d}"
        code_to_unit[code] = entry["unit"]
        items.append({"item": code, "query": entry["query"], "facets": entry["facets"]})

    shards = [items[i : i + shard_size] for i in range(0, len(items), shard_size)]
    for n, shard in enumerate(shards, start=1):
        (out / f"asked_pkg_part{n:02d}.json").write_text(
            json.dumps(shard, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "asked_pkg_key.json").write_text(
        json.dumps({
            "work_roots": [str(w) for w in works], "frozen_sha256": seed,
            "code_to_unit": code_to_unit, "skipped": skipped,
            "excluded_by_unit": {e["unit"]: e["excluded"] for e in loaded if e["excluded"]},
            "facets_total": sum(len(s["facets"]) for s in items),
            "facets_excluded": excluded_total,
            "note": "这份对应关系只给判分用，不交给评估员；材料里没有声明门（产品）的任何结果",
        }, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    (out / "asked_evaluator_prompt.md").write_text(EVALUATOR_PROMPT, encoding="utf-8")

    # 自检：材料里不得出现单元名、批跑前缀、声明小节标题、声明措辞
    unit_names = set(code_to_unit.values())
    prefixes = sorted({name.split("_", 1)[0] for name in unit_names if "_" in name})
    problems: list[str] = []
    for shard in shards:
        for it in shard:
            text = json.dumps(it, ensure_ascii=False)
            if "未覆盖/未完成方面" in text or "报告未回答" in text:
                problems.append(f"{it['item']} 含声明小节标题或措辞")
            if any(p in text for p in prefixes) or any(name in text for name in unit_names):
                problems.append(f"{it['item']} 含单元名或批跑前缀")
    return {
        "materials": len(items),
        "facets": sum(len(s["facets"]) for s in items),
        "facets_excluded": excluded_total,
        "shards": len(shards),
        "skipped": len(skipped),
        "self_check_problems": problems,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-root", required=True,
                    help="批跑输出目录，逗号分隔可给多个（旧数据校准＝p69a,p69a_pass2）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--frozen", default=str(ROOT / "outputs" / "评测资产" / "工作记忆" / "形状卷" / "v3" / "frozen"))
    ap.add_argument("--shard-size", type=int, default=6)
    ap.add_argument("--replace-from", default=None, help="补跑目录：其中同名单元替换首跑进包")
    args = ap.parse_args()
    works = [Path(p) for p in args.work_root.split(",") if p.strip()]
    summary = build_package(works, Path(args.out), Path(args.frozen), args.shard_size,
                            Path(args.replace_from) if args.replace_from else None)
    print(json.dumps(summary, ensure_ascii=False))
    return 1 if summary["self_check_problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
