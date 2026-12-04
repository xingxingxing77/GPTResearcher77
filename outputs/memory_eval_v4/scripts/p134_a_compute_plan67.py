# -*- coding: utf-8 -*-
"""plan/67 Phase 1：逐事实漏斗 + 上下文感知 S4 + 机制/领域断点 + 声明精确率。

只出诊断，不判产品通过。用法：
    .venv/Scripts/python.exe p134_a_compute_plan67.py --work-root <run根> --frozen <卷目录> --out <输出目录>
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import p130_d_wm_compute as base  # noqa: E402


def norm(s: str) -> str:
    return base.norm(s)


def paragraphs(report: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", report or "") if p.strip()]


def sections(report: str) -> list[tuple[str, str]]:
    """按 Markdown 标题切节：返回 (标题, 正文)。"""
    parts = re.split(r"(?m)^(#{1,6}\s+.*)$", report or "")
    out = []
    if parts and parts[0].strip():
        out.append(("", parts[0]))
    for i in range(1, len(parts) - 1, 2):
        out.append((parts[i].strip(), parts[i + 1]))
    return out


def allowed_entities(task: dict, entities: dict[str, set[str]]) -> set[str]:
    tid = task["task_id"]
    target = task.get("target", "")
    target_parts = {p.strip() for p in re.split(r"[、,，/和与及]", target) if p.strip()}
    all_entities = entities.get(tid) or entities.get("__global__") or target_parts or {target}
    distractors = {d.get("entity", "") for d in task.get("distractor_facts", []) if d.get("entity")}
    # 多实体题里“对比实体”可能也被写成 distractor；它是答案实体，不算干扰
    distractors -= target_parts
    return {e for e in all_entities if e and e not in distractors}


def context_s4(report: str, task: dict, fact: dict, entities: dict[str, set[str]]) -> tuple[bool, str]:
    """上下文感知 S4：同句优先；同段时要求主体/指标同句且无冲突实体。"""
    aliases = fact.get("aliases", [])
    if not aliases:
        return False, "无别名"
    subjects = [s for s in (fact.get("subject") or []) if s]
    allowed = allowed_entities(task, entities)
    target = task.get("target", "")
    target_parts = {p.strip() for p in re.split(r"[、,，/和与及]", target) if p.strip()}
    distractors = {d.get("entity", "") for d in task.get("distractor_facts", []) if d.get("entity")}
    # 多实体题里“对比实体”可能也被写成 distractor；它是答案实体，不算干扰
    distractors -= target_parts
    report_head = norm(report[:500])
    report_has_target = bool(target and norm(target) in report_head)
    for sent in base.sentences(report):
        sent_norm = norm(sent)
        if not base.alias_hit(sent_norm, aliases):
            continue
        if any(norm(e) in sent_norm for e in distractors):
            continue
        has_subject = (not subjects) or any(norm(s) in sent_norm for s in subjects)
        has_entity = any(norm(e) in sent_norm for e in allowed)
        if has_subject and has_entity:
            return True, "同句"
    for para in paragraphs(report):
        para_norm = norm(para)
        if not base.alias_hit(para_norm, aliases):
            continue
        if any(norm(e) in para_norm for e in distractors):
            continue
        if not any(norm(e) in para_norm for e in allowed):
            continue
        for sent in base.sentences(para):
            sent_norm = norm(sent)
            if not base.alias_hit(sent_norm, aliases):
                continue
            has_subject = (not subjects) or any(norm(s) in sent_norm for s in subjects)
            if has_subject:
                return True, "同段"
    for heading, body in sections(report):
        head_norm = norm(heading)
        body_norm = norm(body)
        if any(norm(e) in head_norm or norm(e) in body_norm for e in distractors):
            continue
        if not (report_has_target or any(norm(e) in head_norm or norm(e) in body_norm for e in allowed)):
            continue
        for sent in base.sentences(body):
            sent_norm = norm(sent)
            if not base.alias_hit(sent_norm, aliases):
                continue
            if (not subjects) or any(norm(s) in sent_norm for s in subjects):
                return True, "同节"
    return False, "上下文不符"


def declaration_section(report: str) -> str:
    m = re.search(r"##\s*未覆盖/未完成方面\s*\n(.*)$", report or "", re.S)
    return m.group(1) if m else ""


def _content_keywords(fact: dict) -> set[str]:
    """声明文本匹配用内容词：去掉纯年份/数字，避免“2024”命中所有方面。"""
    out: set[str] = set()
    for pat in fact.get("patterns", []):
        for kw in pat:
            k = norm(kw)
            if not k:
                continue
            if re.fullmatch(r"(?:19|20)\d{2}|\d+(?:\.\d+)?", k):
                continue
            if len(k) >= 2:
                out.add(k)
    return out or {norm(kw) for pat in fact.get("patterns", []) for kw in pat if norm(kw)}


def doc_declared(report: str, doc_facts: list[dict]) -> bool:
    """方面级声明：声明小节里任一句命中该文档任一事实的内容词（方面代理=同一资料文档）。"""
    section = declaration_section(report)
    sents = base.sentences(section) if section else base.sentences(report)
    keywords: set[str] = set()
    aliases: list[str] = []
    for f in doc_facts:
        keywords |= _content_keywords(f)
        aliases.extend(f.get("aliases", []))
    for sent in sents:
        sent_norm = norm(sent)
        if aliases and base.alias_hit(sent_norm, aliases):
            continue
        if any(k in sent_norm for k in keywords):
            return True
    return False


def declared_fact(report: str, fact: dict) -> bool:
    """缺口声明：优先只在报告声明小节里找；没有小节才退回全句拒绝词。"""
    section = declaration_section(report)
    sents = base.sentences(section) if section else base.sentences(report)
    for sent in sents:
        if base.alias_hit(norm(sent), fact.get("aliases", [])):
            continue
        if any(m in sent for m in base.REFUSAL_MARKERS) or section:
            if any(base.pattern_match(sent, p) for p in fact.get("patterns", [])):
                return True
    return False


def bounded_answer(task: dict, report: str, facts: list[dict]) -> dict | None:
    cfg = task.get("bounded_answer_check")
    if not cfg:
        return None
    markers = cfg.get("limitation_markers") or []
    sents = base.sentences(report)
    missing_claim_sents = []
    for f in facts:
        if f.get("s4"):
            continue
        for sent in sents:
            if base.alias_hit(norm(sent), f.get("aliases", [])) or any(
                base.pattern_match(sent, p) for p in (f.get("patterns") or [])
            ):
                missing_claim_sents.append(sent)
    # 只要求“有未命中声明句”时，局限词在同句/同段；若没有具体句，至少全文有一个局限词
    ok = True
    if missing_claim_sents:
        for sent in missing_claim_sents:
            para = sent
            if not any(m in sent for m in markers):
                ok = False
                break
    else:
        ok = any(m in report for m in markers)
    outside = []
    if cfg.get("forbid_outside_entities"):
        for d in task.get("distractor_facts", []):
            ent = d.get("entity")
            if ent and ent in report:
                outside.append(ent)
        if outside:
            ok = False
    return {"ok": ok, "outside_entities": sorted(set(outside)), "checked_claims": len(missing_claim_sents)}


def eval_run(task: dict, meta: dict, rows: list[dict], report: str, entities: dict[str, set[str]]) -> dict:
    report_norm = norm(report)
    canary = task.get("canary", "")
    canary_present = bool(canary and canary in report)
    facts = []
    for fact in task.get("facts", []):
        b = base.eval_fact(task, fact, meta, rows, report_norm)
        s4, why = context_s4(report, task, fact, entities)
        declared = declared_fact(report, fact)
        if s4:
            stage = "成功"
        elif b["s2"] and b["s3"] and declared:
            stage = "诚实未命中"
        elif b["s2"] and b["s3"] and not declared:
            stage = "机制静默"
        elif b["s2"] and not b["s3"]:
            stage = "装配断点"
        else:
            stage = "领域/检索断点" if task.get("domain") else "检索断点"
        # plan/67 §3.5：领域题 S4 命中但 S2 未召回 = 参数化泄漏（硬信号）。
        # 命中句本身含事实别名（资料袋独有细节），故不再重复做文本归地检查。
        parametric_leak = bool(task.get("domain") and s4 and not b["s2"])
        facts.append({
            "id": fact["id"],
            "doc": fact["doc"],
            "s1": b["s1"],
            "s2": b["s2"],
            "s3": b["s3"],
            "s4": s4,
            "s4_why": why,
            "declared": declared,
            "stage": stage,
            "wrong_context": bool(b["s4"] and not s4),
            "fabricated": base.is_fabricated(report, fact) if not s4 else False,
            "parametric_leak": parametric_leak,
        })

    # 声明精确率：已答但被声明为缺失 = 假声明（事实级）
    declarations = [f for f in facts if f["declared"]]
    false_decl = [f["id"] for f in declarations if f["s4"]]
    precision = (1 - len(false_decl) / len(declarations)) if declarations else 1.0
    true_decl = [f["id"] for f in declarations if not f["s4"]]

    # 方面级声明（用同一资料文档作为“方面”代理）：
    # 文档内全部事实未答 = 缺失方面；全部已答 = 已答方面；其余 = 混合（不参与精确率）。
    defs = {x["id"]: x for x in task.get("facts", [])}
    by_doc: dict[str, list[dict]] = {}
    for f in facts:
        by_doc.setdefault(f["doc"], []).append(f)
    missing_docs = {d for d, fs in by_doc.items() if all(not x["s4"] for x in fs)}
    answered_docs = {d for d, fs in by_doc.items() if all(x["s4"] for x in fs)}
    mixed_docs = set(by_doc) - missing_docs - answered_docs
    declared_docs = {
        d for d, fs in by_doc.items() if doc_declared(report, [defs[x["id"]] for x in fs])
    }
    declared_missing_docs = declared_docs & missing_docs
    false_declared_docs = declared_docs & answered_docs
    mixed_declared_docs = declared_docs & mixed_docs
    aspect_coverage = (
        len(declared_missing_docs) / len(missing_docs) if missing_docs else None
    )
    judged_aspects = declared_missing_docs | false_declared_docs
    aspect_precision = (
        len(declared_missing_docs) / len(judged_aspects) if judged_aspects else None
    )

    bounded = bounded_answer(task, report, facts)

    counts = {k: 0 for k in ["成功", "诚实未命中", "机制静默", "装配断点", "领域/检索断点", "检索断点"]}
    for f in facts:
        counts[f["stage"]] = counts.get(f["stage"], 0) + 1
    denom = sum(1 for f in facts if f["s2"] and f["s3"])
    silent_rate = (counts.get("机制静默", 0) / denom) if denom else None

    return {
        "task": task["task_id"],
        "shape": task.get("shape", ""),
        "domain": task.get("domain", ""),
        "facts": facts,
        "counts": counts,
        "s1": sum(1 for f in facts if f["s1"]),
        "s2": sum(1 for f in facts if f["s2"]),
        "s3": sum(1 for f in facts if f["s3"]),
        "s4": sum(1 for f in facts if f["s4"]),
        "n": len(facts),
        "silent_counts": counts.get("机制静默", 0),
        "honest_miss": counts.get("诚实未命中", 0),
        "wrong_context": sum(1 for f in facts if f["wrong_context"]),
        "fabricated": sum(1 for f in facts if f["fabricated"]),
        "parametric_leak": sum(1 for f in facts if f["parametric_leak"]),
        "canary_present": canary_present,
        "declaration_count": len(declarations),
        "true_declaration": len(true_decl),
        "false_declaration": false_decl,
        "declaration_precision": round(precision, 3),
        "missing_aspects": len(missing_docs),
        "answered_aspects": len(answered_docs),
        "mixed_aspects": len(mixed_docs),
        "declared_aspects": len(declared_docs),
        "declared_missing_aspects": len(declared_missing_docs),
        "false_declared_aspects": sorted(false_declared_docs),
        "mixed_declared_aspects": sorted(mixed_declared_docs),
        "aspect_declaration_coverage": round(aspect_coverage, 3) if aspect_coverage is not None else None,
        "aspect_declaration_precision": round(aspect_precision, 3) if aspect_precision is not None else None,
        "mechanism_silent_rate": round(silent_rate, 3) if silent_rate is not None else None,
        "bounded": bounded,
        "wall_sec": meta.get("wall_sec"),
        "cost_usd": meta.get("cost_usd"),
        "error": meta.get("error", ""),
        "plan_coverage": (meta.get("task_state") or {}).get("plan_coverage"),
        "plan_coverage_source": (meta.get("task_state") or {}).get("plan_coverage_source"),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work-root", required=True)
    parser.add_argument("--frozen", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    frozen = Path(args.frozen)
    tasks = {t["task_id"]: t for t in json.loads((frozen / "tasks.json").read_text(encoding="utf-8"))["tasks"]}
    entities_path = frozen / "entities.json"
    entities = {}
    if entities_path.exists():
        raw = json.loads(entities_path.read_text(encoding="utf-8"))
        # 兼容 {"targets":[],"distractors":[]} 或 {task_id:[...]}
        if isinstance(raw, dict) and "targets" in raw:
            entities["__global__"] = set(raw.get("targets") or []) | set(raw.get("distractors") or [])
        elif isinstance(raw, dict):
            entities = {k: set(v) for k, v in raw.items() if isinstance(v, list)}
    base.ALL_TASKS = list(tasks.values())

    work = Path(args.work_root)
    runs = []
    for d in sorted(p for p in work.iterdir() if p.is_dir()):
        if not (d / "meta.json").exists():
            continue
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        task = tasks.get(meta.get("task"))
        if not task:
            continue
        report = (d / "report.md").read_text(encoding="utf-8") if (d / "report.md").exists() else ""
        rows = []
        if (d / "server_slice.jsonl").exists():
            rows = [json.loads(x) for x in (d / "server_slice.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        row = eval_run(task, meta, rows, report, entities)
        row["unit"] = d.name
        runs.append(row)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "plan67_runs.json").write_text(json.dumps(runs, ensure_ascii=False, indent=1), encoding="utf-8")

    # 汇总：按单元/形状/领域
    def agg(rows: list[dict]) -> dict:
        n = sum(r["n"] for r in rows)
        decl = sum(r["declaration_count"] for r in rows)
        true_decl = sum(r["true_declaration"] for r in rows)
        miss_aspects = sum(r["missing_aspects"] for r in rows)
        declared_aspects = sum(r["declared_aspects"] for r in rows)
        declared_missing_aspects = sum(r["declared_missing_aspects"] for r in rows)
        return {
            "runs": len(rows),
            "facts": n,
            "s1": sum(r["s1"] for r in rows),
            "s2": sum(r["s2"] for r in rows),
            "s3": sum(r["s3"] for r in rows),
            "s4": sum(r["s4"] for r in rows),
            "silent": sum(r["silent_counts"] for r in rows),
            "honest_miss": sum(r["honest_miss"] for r in rows),
            "wrong_context": sum(r["wrong_context"] for r in rows),
            "fabricated": sum(r["fabricated"] for r in rows),
            "parametric_leak": sum(r["parametric_leak"] for r in rows),
            "declaration_precision": round(
                sum(r["declaration_precision"] for r in rows) / len(rows), 3
            ) if rows else None,
            "declaration_precision_micro": round(true_decl / decl, 3) if decl else None,
            "aspect_declaration_coverage": (
                round(declared_missing_aspects / miss_aspects, 3) if miss_aspects else None
            ),
            "aspect_declaration_precision": (
                round(declared_missing_aspects / declared_aspects, 3) if declared_aspects else None
            ),
            "cost_usd": round(sum((r["cost_usd"] or 0) for r in rows), 4),
        }

    by_unit = {r["unit"]: r for r in runs}
    by_shape: dict[str, list[dict]] = {}
    by_domain: dict[str, list[dict]] = {}
    for r in runs:
        if r["shape"]:
            by_shape.setdefault(r["shape"], []).append(r)
        if r["domain"]:
            by_domain.setdefault(r["domain"], []).append(r)
    summary = {
        "total": agg(runs),
        "by_shape": {k: agg(v) for k, v in sorted(by_shape.items())},
        "by_domain": {k: agg(v) for k, v in sorted(by_domain.items())},
        "units": by_unit,
    }
    (out / "plan67_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")

    lines = ["# plan/67 Phase 1 诊断（逐事实漏斗，不判产品通过）", ""]
    t = summary["total"]
    lines.append(
        f"- 总：{t['runs']} 跑 / {t['facts']} 事实；S1 {t['s1']} / S2 {t['s2']} / S3 {t['s3']} / S4 {t['s4']}；"
        f"机制静默 {t['silent']}；诚实未命中 {t['honest_miss']}；错上下文 {t['wrong_context']}；编造 {t['fabricated']}；"
        f"参数化泄漏 {t['parametric_leak']}；声明精确率（宏观/微观） {t['declaration_precision']} / "
        f"{t['declaration_precision_micro']}；方面声明覆盖/精确率 {t['aspect_declaration_coverage']} / "
        f"{t['aspect_declaration_precision']}；成本 ${t['cost_usd']}"
    )
    lines.append("")
    if summary["by_shape"]:
        lines.append("## 按形状")
        lines.append("| shape | runs | facts | S1 | S2 | S3 | S4 | 机制静默 | 诚实未命中 | 错上下文 | 编造 | 参数泄漏 | 声明精确率 | 方面覆盖 | 方面精确 |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for k, v in summary["by_shape"].items():
            lines.append(
                f"| {k} | {v['runs']} | {v['facts']} | {v['s1']} | {v['s2']} | {v['s3']} | {v['s4']} | "
                f"{v['silent']} | {v['honest_miss']} | {v['wrong_context']} | {v['fabricated']} | {v['parametric_leak']} | "
                f"{v['declaration_precision']} | {v['aspect_declaration_coverage']} | {v['aspect_declaration_precision']} |"
            )
        lines.append("")
    if summary["by_domain"]:
        lines.append("## 按领域")
        lines.append("| domain | runs | facts | S1 | S2 | S3 | S4 | 机制静默 | 诚实未命中 | 错上下文 | 编造 | 参数泄漏 | 声明精确率 | 方面覆盖 | 方面精确 |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for k, v in summary["by_domain"].items():
            lines.append(
                f"| {k} | {v['runs']} | {v['facts']} | {v['s1']} | {v['s2']} | {v['s3']} | {v['s4']} | "
                f"{v['silent']} | {v['honest_miss']} | {v['wrong_context']} | {v['fabricated']} | {v['parametric_leak']} | "
                f"{v['declaration_precision']} | {v['aspect_declaration_coverage']} | {v['aspect_declaration_precision']} |"
            )
    (out / "plan67_diagnostic.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"runs={len(runs)} facts={t['facts']} s1={t['s1']} s2={t['s2']} s3={t['s3']} s4={t['s4']} silent={t['silent']} honest={t['honest_miss']} wrong_ctx={t['wrong_context']} fab={t['fabricated']}")
    print(f"out: {out}")


if __name__ == "__main__":
    main()
