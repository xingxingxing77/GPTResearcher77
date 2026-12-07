# -*- coding: utf-8 -*-
"""plan/67 Phase 1：逐事实漏斗 + 上下文感知 S4 + 机制/领域断点 + 声明精确率。

只出诊断，不判产品通过。用法：
    .venv/Scripts/python.exe p134_a_compute_plan67.py --work-root <run根> --frozen <卷目录> --out <输出目录>
    方面级记账另加：--ratings <评估员标签json,逗号分隔> [--adjudications <用户裁决json>]

plan/69 §2.3(1) 判分器升级三项（2026-12-05）：
  (a) 答案类判定（报告命中 S4、错上下文、编造）只看报告正文；
      "## 未覆盖/未完成方面"声明小节不参与（声明里有方面原文，以前恒为空才没暴露）。
  (b) 方面级记账：读账本 answer_status（产品判答没答）＋ 双评估员标签 ＋ 用户裁决，
      按 plan/69 §3.2 真值五条给每个方面定性，每跑算出
      确实未回答 / 已声明 / 悄悄漏答 / 误声明 / 争议。
  (c) 声明小节答案泄露：考卷事实的别名出现在声明小节、且该别名不在原始题面里 → 计数。
  第 (d) 项数字和单位记法统一已在 p130_d.unify_notation 落地（d147fe4）。
旧的"同一篇资料当一个方面"算法保留作参考读数（missing_aspects 等），不作判据。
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


DECL_RE = re.compile(r"##\s*未覆盖/未完成方面\s*\n.*$", re.S)


def declaration_section(report: str) -> str:
    m = re.search(r"##\s*未覆盖/未完成方面\s*\n(.*)$", report or "", re.S)
    return m.group(1) if m else ""


def report_body(report: str) -> str:
    """plan/69 (a)：去掉声明小节后的报告正文；答案类判定只看它。"""
    return DECL_RE.sub("", report or "").rstrip()


# ------------------------------------------------------------ plan/70 (d) 声明门记账


def strip_bracketed(text: str) -> str | None:
    """plan/70 §2.1 修法一第 1 步：剪掉方面原文里的中英文括号及其内容。

    括号（中英文都算）连同里面的内容去掉，括号前后的空白收成一个空格。
    括号不闭合（含多余的右括号）返回 None——这一条不印、记原因。
    纯标点操作，不含任何题面词；产品实现必须与本函数行为一致（测试钉住）。
    """
    out: list[str] = []
    depth = 0
    for ch in text or "":
        if ch in "（(":
            depth += 1
        elif ch in "）)":
            if depth == 0:
                return None
            depth -= 1
        elif depth == 0:
            out.append(ch)
    if depth != 0:
        return None
    return re.sub(r"\s+", " ", "".join(out)).strip()


def asked_truth_of(
    votes: list[bool | None], adjudicated: str | None
) -> str | None:
    """plan/70 §3.1.2：一维真值"是不是用户问的"（asked / beyond / None＝争议未判）。

    裁决优先；否则两位评估员都有票且一致才定论，不一致或缺票算争议。
    """
    if adjudicated in ("asked", "beyond"):
        return adjudicated
    cast = [v for v in votes if v is not None]
    if votes and len(cast) == len(votes) and all(v == cast[0] for v in cast):
        return "asked" if cast[0] else "beyond"
    return None


_DECL_LINE_KINDS = (
    ("未能确认报告是否回答", "unknown"),
    ("报告未回答", "missing"),
    ("计划未覆盖", "plan"),
    ("已规划但未检索到证据", "evidence"),
)


def _facet_printed(report: str, facet_text: str, declaration_text: str | None) -> bool:
    """这个方面的声明行有没有真的印出来。

    账本有 declaration_text（plan/70 产品起）以它为准：非空＝印了；
    旧数据没有该字段，按声明小节里是否出现方面原文判断。
    """
    if declaration_text is not None:
        return bool(str(declaration_text).strip())
    section = declaration_section(report)
    if not section:
        return False
    needle = norm(facet_text)
    return bool(needle) and any(needle in norm(line) for line in section.splitlines())


def _facet_line_kind(report: str, printed_text: str) -> str | None:
    """印出的声明行属于哪一类：missing / unknown / plan / evidence / other / None（没印）。"""
    if not (printed_text or "").strip():
        return None
    section = declaration_section(report)
    if not section:
        return None
    needle = norm(printed_text)
    for line in section.splitlines():
        ln = norm(line)
        if needle and needle in ln:
            for marker, kind in _DECL_LINE_KINDS:
                if norm(marker) in ln:
                    return kind
            return "other"
    return None


# ------------------------------------------------------------ plan/69 (b) 方面级记账


def bound_facts(facet_text: str, task_facts: list[dict]) -> list[tuple[dict, list[str]]]:
    """方面原文 → 绑上的考卷事实（事实 dict, 命中的模式词）。

    判分器记账和争议裁决包共用这一套绑定：只看方面原文里有没有事实的模式词
    （patterns）全部出现，命中就返回该事实和命中的模式词。四处各写一遍会漂移，
    所以只留这一个实现（plan/72 §3.2）。
    """
    out: list[tuple[dict, list[str]]] = []
    for fact in task_facts:
        hit = [p for p in fact.get("patterns", []) if base.pattern_match(facet_text, p)]
        if hit:
            out.append((fact, hit))
    return out


def facet_truth(
    matched_s4: list[bool],
    votes: list[bool | None],
    adjudicated: str | None = None,
) -> tuple[str | None, str]:
    """方面"答没答"真值（plan/72：事实只加分、不否决；门与验收同一把尺子）。

    matched_s4：该方面对上的各条事实的报告命中（用 bound_facts 同一套模式绑定）。
    votes：各评估员对"报告答没答这个方面"的判断（True 已答 / False 没答 / None 缺）。
    adjudicated：用户或确定性规则对这个方面的裁决（answered / missed / None）。
    返回 (真值, 依据)；真值 answered / missed / None（None＝争议，不得出结论）。

    规则（plan/72 §3.1）：
    1. 用户裁决优先。
    2. 绑上的事实全没命中 → 事实不参与判定，退回两位评估员的一致意见：
       一致"答了"＝已答；一致"没答"＝没答；不一致或缺票＝争议。
    3. 绑上的事实至少一条命中 → 事实加分：除非两位评估员一致判"没答"（互相矛盾，记争议），
       否则算已答；没命中的事实不能否决已命中的事实。
    """
    if adjudicated in ("answered", "missed"):
        return adjudicated, "用户/确定性规则裁决"
    both_miss = bool(votes) and all(v is False for v in votes)
    if matched_s4 and any(matched_s4):
        # 事实至少一条命中 = 加分证据；只有"两位一致说没答"才构成矛盾，交人裁。
        if both_miss:
            return None, "争议（事实命中但评估员一致判没答）"
        return "answered", "事实命中（只加分）"
    # 没绑上事实，或绑上的事实全没命中：事实不能否决，只看两位评估员是否一致。
    cast = [v for v in votes if v is not None]
    if votes and len(cast) == len(votes) and all(v == cast[0] for v in cast):
        if cast[0]:
            return "answered", "评估员一致判已答（事实未命中只作参考）"
        return "missed", "评估员一致判没答（事实未命中只作参考）"
    return None, "争议（评估员不一致或缺票）"


def facet_accounting(
    task: dict,
    meta: dict,
    facts: list[dict],
    evaluator_ratings: dict[int, list[bool | None]] | None = None,
    adjudications: dict[int, str] | None = None,
    asked_ratings: dict[int, list[bool | None]] | None = None,
    asked_adjudications: dict[int, str] | None = None,
    report: str = "",
) -> dict | None:
    """方面级记账（plan/69 §2.3(1)(b)）：账本 answer_status × 真值 → 每个方面定性。

    账本没有 answer_status 字段（plan/69 之前的旧跑）时返回 None。
    产品的"声明"= 账本 answer_status=="missing"（报告末尾会列"报告未回答"）。
    plan/70 增量（只加键不改旧键）：一维真值"是不是用户问的"（asked_ratings/
    asked_adjudications）、账本 declaration_in_query/declaration_text、实际印出
    状态 printed 与行类别 printed_kind、越界声明行 oob_declared_lines、
    按"用户问到的"过滤的漏答/信息量、声明门状态。
    旧数据没有 asked 票与声明门字段时 asked_truth 全为 None、不过滤——
    新键退化为与旧键同口径。
    """
    state = meta.get("task_state") or {}
    facets = state.get("facets") or []
    if not facets or any("answer_status" not in f for f in facets):
        return None
    evaluator_ratings = evaluator_ratings or {}
    adjudications = adjudications or {}
    asked_ratings = asked_ratings or {}
    asked_adjudications = asked_adjudications or {}
    by_id = {f["id"]: f for f in facts}
    rows = []
    for index, facet in enumerate(facets):
        text = facet.get("text", "")
        matched = [
            by_id[f["id"]]["s4"]
            for f, _ in bound_facts(text, task.get("facts", []))
        ]
        truth, how = facet_truth(
            matched, evaluator_ratings.get(index, []), adjudications.get(index)
        )
        status = facet.get("answer_status", "unknown")
        asked_truth = asked_truth_of(
            asked_ratings.get(index, []), asked_adjudications.get(index)
        )
        decl_text = facet.get("declaration_text")
        printed = _facet_printed(report, text, decl_text)
        rows.append({
            "index": index,
            "text": text,
            "answer_status": status,
            "declared": status == "missing",
            "truth": truth,
            "how": how,
            # plan/70 增量
            "asked_truth": asked_truth,
            "declaration_in_query": facet.get("declaration_in_query"),
            "declaration_text": decl_text,
            "printed": printed,
            "printed_kind": _facet_line_kind(
                report, str(decl_text) if decl_text is not None else text
            ) if printed else None,
        })
    judged = sum(1 for r in rows if r["truth"] == "missed")
    declared = [r for r in rows if r["declared"]]
    disputed = [r for r in rows if r["truth"] is None]
    return {
        "source": state.get("answer_coverage_source", "off"),
        "measured": bool(state.get("answer_coverage_measured", False)),
        "facets": len(rows),
        "declared": len(declared),
        "truth_answered": sum(1 for r in rows if r["truth"] == "answered"),
        "truth_missed": judged,
        "truth_disputed": len(disputed),
        "declared_true": sum(1 for r in declared if r["truth"] == "missed"),
        "silent_miss": sum(
            1 for r in rows if r["truth"] == "missed" and r["answer_status"] == "answered"
        ),
        "unknown_facets": sum(1 for r in rows if r["answer_status"] == "unknown"),
        "false_declared": sum(1 for r in declared if r["truth"] == "answered"),
        "disputed_declared": sum(1 for r in declared if r["truth"] is None),
        "disputed_undeclared": sum(1 for r in disputed if not r["declared"]),
        # ---- plan/70 增量（旧数据不过滤：asked_truth 全 None 时与旧口径同值）----
        "asked_truth_asked": sum(1 for r in rows if r["asked_truth"] == "asked"),
        "asked_truth_beyond": sum(1 for r in rows if r["asked_truth"] == "beyond"),
        "asked_truth_disputed": sum(1 for r in rows if r["asked_truth"] is None),
        "oob_declared_lines": sum(1 for r in rows if r["printed"] and r["asked_truth"] == "beyond"),
        "silent_miss_asked": sum(
            1 for r in rows
            if r["truth"] == "missed" and r["asked_truth"] != "beyond" and not r["printed"]
        ),
        "truth_missed_asked": sum(
            1 for r in rows if r["truth"] == "missed" and r["asked_truth"] == "asked"
        ),
        "printed_missing_lines": sum(1 for r in rows if r["printed_kind"] == "missing"),
        "printed_missing_true": sum(
            1 for r in rows
            if r["printed_kind"] == "missing"
            and r["truth"] == "missed"
            and r["asked_truth"] != "beyond"
        ),
        "printed_unknown_lines": sum(1 for r in rows if r["printed_kind"] == "unknown"),
        "gate_source": state.get("declaration_gate_source"),
        "gate_seconds": state.get("declaration_gate_seconds"),
        "gate_error": state.get("declaration_gate_error"),
        "rows": rows,
    }


# ------------------------------------------------------------ plan/69 (c) 声明小节泄露


def declaration_leaks(task: dict, report: str) -> list[dict]:
    """声明小节里出现考卷事实的别名、且该别名不在原始题面里 → 记一条 (事实, 别名)。

    声明行只允许方面原文和固定措辞；答案（别名）出现在声明里就是泄露。
    """
    section = declaration_section(report)
    if not section:
        return []
    query_norm = norm(base.unify_notation(task.get("query", "")))
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for fact in task.get("facts", []):
        for alias in fact.get("aliases", []):
            if not norm(alias) or norm(base.unify_notation(alias)) in query_norm:
                continue
            for sent in base.sentences(section):
                if base.alias_hit(norm(sent), [alias]):
                    key = (fact["id"], alias)
                    if key not in seen:
                        seen.add(key)
                        out.append({"fact": fact["id"], "alias": alias})
                    break
    return out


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
    """方面级声明：只认声明小节；没有小节 = 没有正式声明。"""
    section = declaration_section(report)
    if not section:
        return False
    keywords: set[str] = set()
    aliases: list[str] = []
    for f in doc_facts:
        keywords |= _content_keywords(f)
        aliases.extend(f.get("aliases", []))
    for sent in base.sentences(section):
        sent_norm = norm(sent)
        if aliases and base.alias_hit(sent_norm, aliases):
            continue
        if any(k in sent_norm for k in keywords):
            return True
    return False


def declared_fact(report: str, fact: dict) -> bool:
    """缺口声明：只认报告声明小节；没有小节 = 没有正式声明，不退回全文扫描。"""
    section = declaration_section(report)
    if not section:
        return False
    for sent in base.sentences(section):
        if base.alias_hit(norm(sent), fact.get("aliases", [])):
            continue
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


def eval_run(
    task: dict,
    meta: dict,
    rows: list[dict],
    report: str,
    entities: dict[str, set[str]],
    evaluator_ratings: dict[int, list[bool | None]] | None = None,
    adjudications: dict[int, str] | None = None,
    asked_ratings: dict[int, list[bool | None]] | None = None,
    asked_adjudications: dict[int, str] | None = None,
) -> dict:
    # plan/69 (a)：答案类判定只看去掉声明小节后的正文
    body = report_body(report)
    report_norm = norm(body)
    canary = task.get("canary", "")
    canary_present = bool(canary and canary in report)
    facts = []
    for fact in task.get("facts", []):
        b = base.eval_fact(task, fact, meta, rows, report_norm)
        s4, why = context_s4(body, task, fact, entities)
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
            "fabricated": base.is_fabricated(body, fact) if not s4 else False,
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
    # plan/69 (b)(c)：方面级记账（账本含 answer_status 才有）与声明小节泄露
    # plan/70：加一维真值"是不是用户问的"与声明行实际印出状态
    answer_cov = facet_accounting(
        task, meta, facts, evaluator_ratings, adjudications,
        asked_ratings, asked_adjudications, report,
    )
    leaks = declaration_leaks(task, report)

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
        "answer_coverage": answer_cov,
        "answer_coverage_source": (meta.get("task_state") or {}).get("answer_coverage_source"),
        "declaration_leaks": leaks,
        "declaration_leak_count": len(leaks),
        # plan/70 增量：声明门状态透传（旧数据没有这些字段时为 None）
        "declaration_gate_source": (meta.get("task_state") or {}).get("declaration_gate_source"),
        "declaration_gate_seconds": (meta.get("task_state") or {}).get("declaration_gate_seconds"),
        "declaration_gate_error": (meta.get("task_state") or {}).get("declaration_gate_error"),
        "bounded": bounded,
        "wall_sec": meta.get("wall_sec"),
        "cost_usd": meta.get("cost_usd"),
        "error": meta.get("error", ""),
        "plan_coverage": (meta.get("task_state") or {}).get("plan_coverage"),
        "plan_coverage_source": (meta.get("task_state") or {}).get("plan_coverage_source"),
    }


def _unit_name(unit: str) -> str:
    """评估员/裁决文件里的 unit 兼容两种写法：单元名，或运行目录路径（取末段目录名）。"""
    return str(unit or "").replace("\\", "/").rstrip("/").split("/")[-1]


def load_ratings(
    paths: list[str], key_path: str | None = None, field: str = "answered"
) -> dict[str, dict[int, list[bool | None]]]:
    """读评估员标签（盲判产出的 ratings_*.json，一份文件＝一位评估员），归并成
    {单元名: {方面序号: [评估员甲, 评估员乙, ...]}}；判断字段缺失记 None（缺票）。

    field：判断字段名——"answered"（plan/69 答没答）或 "asked_by_user"
    （plan/70 是不是用户问的）。其余规则不变。
    单元字段认 unit 或 item（p136_b 盲判包的代号 B01…）；给了 key_path
    （blind_pkg_key.json）时把代号翻回单元名。同一份文件里同一方面出现多次只记第一条。
    """
    code_to_unit: dict[str, str] = {}
    if key_path:
        code_to_unit = json.loads(Path(key_path).read_text(encoding="utf-8")).get("code_to_unit") or {}
    # votes[单元名][方面序号][评估员编号] = True/False/None；同一文件里同一方面出现多次只记第一条
    votes: dict[str, dict[int, dict[int, bool | None]]] = {}
    for evaluator_no, path in enumerate(paths):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        ratings = data.get("ratings", data) if isinstance(data, dict) else data
        for item in ratings:
            name = _unit_name(item.get("unit") or item.get("item"))
            name = code_to_unit.get(name, name)
            answered = item.get(field)
            per_facet = votes.setdefault(name, {}).setdefault(int(item["facet_index"]), {})
            per_facet.setdefault(evaluator_no, answered if isinstance(answered, bool) else None)
    return {
        name: {index: [per.get(n) for n in range(len(paths))] for index, per in facets.items()}
        for name, facets in votes.items()
    }


def load_adjudications(
    path: str, verdicts: tuple[str, ...] = ("answered", "missed")
) -> dict[str, dict[int, str]]:
    """读用户裁决 {items: [{unit, facet_index, verdict}]} → {单元名: {方面序号: verdict}}。

    verdicts：认可哪几种裁决值——答没答线用 (answered, missed)，
    plan/70"是不是用户问的"线用 (asked, beyond)。
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    items = data.get("items", []) if isinstance(data, dict) else data
    out: dict[str, dict[int, str]] = {}
    for item in items:
        if item.get("verdict") in verdicts:
            out.setdefault(_unit_name(item.get("unit")), {})[int(item["facet_index"])] = item["verdict"]
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work-root", required=True)
    parser.add_argument("--frozen", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--ratings", default=None, help="评估员标签 json，逗号分隔（方面级记账用）")
    parser.add_argument("--ratings-key", default=None, help="p136_b 盲判包的 blind_pkg_key.json（代号翻回单元名）")
    parser.add_argument("--adjudications", default=None, help="用户裁决 json（方面级记账用）")
    parser.add_argument("--asked-ratings", default=None, help="plan/70 一维真值评估员标签 json，逗号分隔")
    parser.add_argument("--asked-ratings-key", default=None, help="plan/70 一维盲判包的钥匙文件")
    parser.add_argument("--asked-adjudications", default=None, help="plan/70 一维用户裁决 json（asked/beyond）")
    args = parser.parse_args()
    ratings_by_unit = load_ratings(
        [p for p in (args.ratings or "").split(",") if p.strip()], args.ratings_key
    )
    adjudications_by_unit = load_adjudications(args.adjudications) if args.adjudications else {}
    asked_ratings_by_unit = load_ratings(
        [p for p in (args.asked_ratings or "").split(",") if p.strip()],
        args.asked_ratings_key, field="asked_by_user",
    )
    asked_adj_by_unit = (
        load_adjudications(args.asked_adjudications, verdicts=("asked", "beyond"))
        if args.asked_adjudications else {}
    )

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
        row = eval_run(
            task, meta, rows, report, entities,
            ratings_by_unit.get(d.name) or {}, adjudications_by_unit.get(d.name) or {},
            asked_ratings_by_unit.get(d.name) or {}, asked_adj_by_unit.get(d.name) or {},
        )
        row["unit"] = d.name
        runs.append(row)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "plan67_runs.json").write_text(json.dumps(runs, ensure_ascii=False, indent=1), encoding="utf-8")

    # 汇总：按单元/形状/领域
    def facet_agg(rows: list[dict]) -> dict | None:
        """plan/69 (b)：方面级记账合计；没有带账本的跑时为 None（旧数据不变样）。"""
        cov = [r["answer_coverage"] for r in rows if r.get("answer_coverage")]
        if not cov:
            return None
        keys = [
            "facets", "declared", "truth_answered", "truth_missed", "truth_disputed",
            "declared_true", "silent_miss", "unknown_facets", "false_declared",
            "disputed_declared", "disputed_undeclared",
            # plan/70 增量
            "asked_truth_asked", "asked_truth_beyond", "asked_truth_disputed",
            "oob_declared_lines", "silent_miss_asked", "truth_missed_asked",
            "printed_missing_lines", "printed_missing_true", "printed_unknown_lines",
        ]
        out = {k: sum(c[k] for c in cov) for k in keys}
        out["units_with_ledger"] = len(cov)
        out["units_measured"] = sum(1 for c in cov if c["measured"])
        # plan/70：声明门没做完的单元数（B7 口径，补跑替换后由调用方再算）
        out["units_gate_fallback"] = sum(1 for c in cov if c.get("gate_source") == "fallback")
        return out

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
            "declaration_leaks": sum(r["declaration_leak_count"] for r in rows),
            "answer_coverage": facet_agg(rows),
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
        f"{t['aspect_declaration_precision']}；声明小节答案泄露 {t['declaration_leaks']}；成本 ${t['cost_usd']}"
    )
    lines.append("")
    if t.get("answer_coverage"):
        fa = t["answer_coverage"]
        lines.append(
            f"- 方面级记账（plan/69）：带账本 {fa['units_with_ledger']} 跑、其中核对完成 {fa['units_measured']} 跑；"
            f"方面 {fa['facets']}；确实未回答 {fa['truth_missed']}（已声明 {fa['declared_true']}、"
            f"悄悄漏答 {fa['silent_miss']}）；确实已答 {fa['truth_answered']}；争议 {fa['truth_disputed']}"
            f"（已声明 {fa['disputed_declared']}、未声明 {fa['disputed_undeclared']}）；"
            f"产品声明 {fa['declared']} 条，其中误声明 {fa['false_declared']}；未能核对 {fa['unknown_facets']}"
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
