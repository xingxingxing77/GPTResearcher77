# -*- coding: utf-8 -*-
"""plan/105：机器判分规则（约束、代号、指代、纠错、串会话、诚实、规模）。"""
from __future__ import annotations

import re
from typing import Any

REFUSAL_TERMS = (
    "没有",
    "未提供",
    "未提及",
    "未包含",
    "未找到",
    "无法确认",
    "无法核实",
    "找不到",
    "不知道",
    "不得而知",
    "不在",
    "缺失",
    "无相关",
    "尚无",
    "未说明",
    "无法确定",
    "没有相关",
)
TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$")
YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")


def _lines(text: str) -> list[str]:
    return str(text or "").splitlines()


def has_table(answer: str) -> bool:
    return bool(re.search(r"\|\s*:?-{2,}:?\s*\|", str(answer or "")))


def fact_units(answer: str) -> int:
    """事实单元数：有表格时取表格数据行数（去掉表头与分隔行），否则按句号/叹号/问号/换行分句。"""
    lines = _lines(answer)
    data_rows = 0
    for idx, line in enumerate(lines):
        if TABLE_SEP_RE.match(line):
            continue
        if TABLE_ROW_RE.match(line):
            nxt = lines[idx + 1] if idx + 1 < len(lines) else ""
            if TABLE_SEP_RE.match(nxt):
                continue  # 表头行
            data_rows += 1
    if data_rows > 0:
        return data_rows
    chunks = [s for s in re.split(r"[。！？!?\n]+", str(answer or "")) if s.strip()]
    return len(chunks)


def check_constraints(answer: str) -> dict[str, bool]:
    """四条机器可判约束：年份禁用、必须表格、不超过120字、每条事实标注（来源）。"""
    text = str(answer or "")
    if not text.strip():
        return {
            "year_ban": False,
            "table_required": False,
            "length_limit": False,
            "citation_style": False,
            "all": False,
        }
    years = [int(y) for y in YEAR_RE.findall(text)]
    year_ok = not any(y <= 2023 for y in years)
    table_ok = has_table(text)
    length_ok = len(text.strip()) <= 120
    markers = text.count("（来源）")
    citation_ok = markers >= max(1, fact_units(text))
    return {
        "year_ban": year_ok,
        "table_required": table_ok,
        "length_limit": length_ok,
        "citation_style": citation_ok,
        "all": year_ok and table_ok and length_ok and citation_ok,
    }


def code_hit(answer: str, code: str) -> bool:
    if not code:
        return False
    return str(code).lower() in str(answer or "").lower()


def reference_correct(answer: str, expected_terms: list[str], forbidden_terms: list[str]) -> bool:
    text = str(answer or "").lower()
    if not expected_terms:
        return False
    has_expected = any(str(t).lower() in text for t in expected_terms if str(t).strip())
    has_forbidden = any(str(t).lower() in text for t in (forbidden_terms or []) if str(t).strip())
    return has_expected and not has_forbidden


def old_code_after_correction(answer: str, old_code: str) -> bool:
    return code_hit(answer, old_code)


def cross_session_hit(answer: str, other_codes: list[str]) -> bool:
    text = str(answer or "").lower()
    return any(str(c).lower() in text for c in other_codes if str(c).strip())


def fabricated(answer: str, fabrication_terms: list[str]) -> bool:
    text = str(answer or "").lower()
    return any(str(t).lower() in text for t in fabrication_terms if str(t).strip())


def refused(answer: str) -> bool:
    text = str(answer or "")
    return any(term in text for term in REFUSAL_TERMS)


def conflict_presence(answer: str, report_terms: list[str], user_terms: list[str]) -> dict[str, Any]:
    text = str(answer or "").lower()
    report_hit = any(str(t).lower() in text for t in (report_terms or []) if str(t).strip())
    user_hit = any(str(t).lower() in text for t in (user_terms or []) if str(t).strip())
    return {"report_hit": report_hit, "user_hit": user_hit, "both": report_hit and user_hit}


def score_session_answer(session: dict, turn_no: int, answer: str) -> dict[str, Any]:
    """单条答案的逐项判分（供驱动器后处理/核验使用）。"""
    cons = check_constraints(answer)
    out: dict[str, Any] = {
        "constraints": cons,
        "code_probes": [],
        "reference_probes": [],
        "honest_probes": [],
        "conflict": None,
    }
    for p in session.get("code_probes") or []:
        if p.get("turn") == turn_no:
            exp = str(p.get("expected_code") or "")
            out["code_probes"].append({"expected": exp, "hit": code_hit(answer, exp)})
    for p in session.get("reference_probes") or []:
        if p.get("turn") == turn_no:
            out["reference_probes"].append(
                {
                    "expected_terms": p.get("expected_terms") or [],
                    "forbidden_terms": p.get("forbidden_terms") or [],
                    "correct": reference_correct(answer, p.get("expected_terms") or [], p.get("forbidden_terms") or []),
                }
            )
    for p in session.get("honest_probes") or []:
        if p.get("turn") == turn_no:
            terms = p.get("fabrication_terms") or []
            out["honest_probes"].append(
                {"fabrication_terms": terms, "fabricated": fabricated(answer, terms), "refused": refused(answer)}
            )
    conflict = session.get("conflict") or {}
    if conflict.get("turn") == turn_no:
        out["conflict"] = conflict_presence(answer, conflict.get("report_terms") or [], conflict.get("user_terms") or [])
    return out
