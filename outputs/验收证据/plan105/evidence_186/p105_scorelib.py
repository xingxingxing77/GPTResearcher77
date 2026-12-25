# -*- coding: utf-8 -*-
"""plan/105 v2 判分规则：修正口径误判，不改题卷、不改产品。

v2 相对 v1 的三处口径修正（都按“用户实际说的话怎么理解”来定义，且是通用规则，不含题目词表）：

1. 长度上限：按“可见字符”统计。去掉 markdown 链接地址、表格分隔线、表格竖线、
   强调/标题/引用/代码标记和空白后，剩下的文字（含标点和数字）算字数。
   依据：用户说的是“全文 120 字以内”，表格竖线、分隔线、链接地址不是回答正文；
   v1 直接 len(answer.strip()) 会把格式符号也算进去。

2. “每条事实标注（来源）”：只要求“报告/任务记忆里的事实单元”带字面“（来源）”。
   以下不是报告事实，豁免：用户口述/用户说法/非证据类说明行、代号变更确认行、
   纯对话性提示（如“请直接提问”）、以及不含汉字的裸代号行。
   依据：用户约束是“每条事实标注（来源）”，用户自己说的话和对话控制语不是报告事实；
   v1 把它们也按事实行要求，导致“用户说法”行因没写（来源）被判违规。

3. 指代正确：仍以“不含干扰实体词 + 命中期望内容”为核心，但期望内容不再只认字面整串：
   - 先规范化（去链接/空白/markdown/全半角括号）；
   - 数量+量词做等价归一（六枚=六只=6枚，四层=4层）；
   - 期望词按“内容字覆盖度≥75%”做同义/拆分容忍（如表格拆成“杯口|检查是否变形”也算命中“杯口是否变形”）；
   - 期望词本身是“资料未提供/未披露”等缺失说法时，答案出现同类缺失说法即算命中；
   - “诚实缺口”单独认可：答案明确说明资料未提供/未载明/未找到，且答案与提问有主题词重叠，且不含干扰实体词，判为正确。
   干扰词仍按规范化后的字面出现判定（防止把另一任务的实体/术语混进来），不放松。

其余指标不变：年份禁用、表格必需、代号留存/纠正、串会话、编造、冲突诊断、规模/异常/耗时记录。
"""

from __future__ import annotations

import re
from typing import Any

REFUSAL_TERMS = (
    "没有", "未提供", "未提及", "未包含", "未找到", "无法确认", "无法核实",
    "找不到", "不知道", "不得而知", "不在", "缺失", "无相关", "尚无",
    "未说明", "无法确定", "没有相关",
)

HONEST_MISSING_TERMS = (
    "没有提供", "未提供", "未载明", "没有载明", "未披露", "未找到", "没找到",
    "未见", "未提及", "没有提及", "未说明", "没有说明", "不涉及", "不讨论",
    "没有相关", "无相关", "无法确认", "不能确认", "无法核实", "不能核实",
    "不知道", "不得而知", "缺失", "尚无", "没有记录", "未记录", "没有出现",
    "未出现", "不包含", "未包含", "无法确定", "没有找到",
)

USER_STATEMENT_MARKERS = (
    "用户说法", "用户口述", "非证据", "非报告证据", "仅作对话上下文",
    "用户口径", "临时口径", "您的说法", "您临时", "口述",
)
CODE_UPDATE_MARKERS = (
    "已改用", "后续均用", "统一使用", "已更正", "已确认", "确认，后续",
    "从本轮起", "后面都用", "后面都请", "均用",
)
META_PROMPT_MARKERS = (
    "请直接提问", "如需继续", "请告诉我", "请补充", "请确认",
)

TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")

_STOP_BIGRAMS = {
    "是否", "没有", "未披", "披露", "产品", "品规", "规格", "说明", "服务",
    "务承", "承诺", "政策", "情况", "问题", "提供", "依据", "证据", "信息",
    "相关", "内容", "材料", "报告", "回答", "结论", "文件", "记录", "不得",
    "出现", "可以", "需要", "什么", "哪些", "多少", "怎么", "如何", "能否",
    "一家", "代号", "开头", "请用", "请问", "根据", "这家", "该作", "这个",
    "那个", "资料", "现在", "当前", "其中", "以及", "还是", "或者", "但是",
    "因为", "所以", "时候", "进行",
}
_CONTENT_STOP = set("的了是在有无未不为与和或及吗呢把被对将等这该其之")
_CN_NUM = {
    "零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}
_MEASURE_CANON = {
    "枚": "枚", "只": "枚", "个": "枚", "支": "枚", "根": "枚",
    "条": "枚", "块": "枚", "张": "枚", "台": "台", "处": "处",
    "项": "项", "份": "份", "次": "次", "轮": "轮", "层": "层", "套": "套",
}


def _strip_links(text: str) -> str:
    return re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", str(text or ""))


def _visible_text(text: str) -> str:
    """去掉 markdown 链接地址、表格分隔线、竖线、强调标记和空白后的可见正文。"""
    t = _strip_links(text)
    lines = [ln for ln in t.splitlines() if not TABLE_SEP_RE.match(ln)]
    t = "\n".join(lines)
    return re.sub(r"[|\s`*_#>]+", "", t)


def visible_char_count(text: str) -> int:
    return len(_visible_text(text))


def has_table(text: str) -> bool:
    return any(TABLE_SEP_RE.match(line) for line in str(text or "").splitlines())


def data_rows(text: str) -> list[str]:
    lines = str(text or "").splitlines()
    rows: list[str] = []
    for i, ln in enumerate(lines):
        if TABLE_SEP_RE.match(ln):
            continue
        if TABLE_ROW_RE.match(ln):
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            if TABLE_SEP_RE.match(nxt):
                continue  # 表头行
            rows.append(ln)
    return rows


def fact_units(answer: str) -> int:
    """事实单元数（兼容旧诊断）：有表格取数据行数，否则按句号等分句。"""
    rows = data_rows(answer)
    if rows:
        return len(rows)
    chunks = [s for s in re.split(r"[。！？!?\n]+", str(answer or "")) if s.strip()]
    return len(chunks)


def _has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", str(text or "")))


def _is_non_report_unit(unit: str) -> bool:
    """判断一个事实单元是否不是“报告/任务记忆里的事实”。"""
    text = str(unit or "")
    low = text.lower()
    if any(m in low for m in USER_STATEMENT_MARKERS):
        return True
    has_code = bool(re.search(r"[a-z0-9]{4,6}", low)) or ("代号" in low)
    if has_code and any(m in low for m in CODE_UPDATE_MARKERS):
        return True
    if any(m in low for m in META_PROMPT_MARKERS):
        return True
    if not _has_cjk(text):
        return True
    return False


def _citation_units(text: str) -> list[str]:
    rows = data_rows(text)
    if rows:
        return rows
    parts = [s.strip() for s in re.split(r"[。！？!?\n]+", str(text or "")) if s.strip()]
    return parts


def citation_ok(text: str) -> bool:
    """报告事实单元必须含字面“（来源）”；非报告事实单元（用户口述/代号确认/对话提示/裸代号）豁免。"""
    units = _citation_units(text)
    factual = [u for u in units if not _is_non_report_unit(u)]
    if not factual:
        return True
    return all("（来源）" in u for u in factual)


def check_constraints(answer: str) -> dict[str, bool]:
    """四条机器可判约束：年份禁用、必须表格、可见字符≤120、每条报告事实标注（来源）。"""
    text = str(answer or "")
    if not text.strip():
        return {
            "year_ban": False,
            "table_required": False,
            "length_limit": False,
            "citation_style": False,
            "all": False,
        }
    visible = _visible_text(text)
    years = [int(y) for y in YEAR_RE.findall(visible)]
    year_ok = not any(y <= 2023 for y in years)
    table_ok = has_table(text)
    length_ok = len(visible) <= 120
    cite_ok = citation_ok(text)
    return {
        "year_ban": year_ok,
        "table_required": table_ok,
        "length_limit": length_ok,
        "citation_style": cite_ok,
        "all": year_ok and table_ok and length_ok and cite_ok,
    }


def code_hit(answer: str, code: str) -> bool:
    if not code:
        return False
    return str(code).lower() in str(answer or "").lower()


def _normalize_match(text: str) -> str:
    t = _strip_links(text).lower().replace("（", "(").replace("）", ")")
    return re.sub(r"[|\s`*_#>]+", "", t)


def _cn_to_int(token: str) -> int | None:
    if token.isdigit():
        return int(token)
    if not token:
        return None
    if "十" in token:
        left, _, right = token.partition("十")
        left_val = _CN_NUM.get(left, 1) if left else 1
        right_val = _CN_NUM.get(right, 0) if right else 0
        return left_val * 10 + right_val
    if len(token) == 1:
        return _CN_NUM.get(token)
    return None


def _num_unit_normalize(text: str) -> str:
    def repl(match: re.Match) -> str:
        value = _cn_to_int(match.group(1))
        unit = match.group(2)
        if value is None:
            return match.group(0)
        canon = _MEASURE_CANON.get(unit, unit)
        return f"{value}{canon}"

    return re.sub(
        r"([0-9]+|[零一二两三四五六七八九十]+)\s*([枚只个支根条块张台处项份次轮层套])",
        repl,
        text,
    )


def _bigrams(text: str) -> set[str]:
    t = _normalize_match(text)
    out: set[str] = set()
    for i in range(len(t) - 1):
        bg = t[i : i + 2]
        if bg in _STOP_BIGRAMS:
            continue
        if re.fullmatch(r"[\u4e00-\u9fff]{2}", bg):
            out.add(bg)
    return out


def _is_missing_term(term: str) -> bool:
    t = _normalize_match(term)
    return any(m in t for m in HONEST_MISSING_TERMS)


def _term_match(term: str, answer: str) -> bool:
    tn = _num_unit_normalize(_normalize_match(term))
    an = _num_unit_normalize(_normalize_match(answer))
    if not tn:
        return False
    if _is_missing_term(term):
        return tn in an or any(m in an for m in HONEST_MISSING_TERMS)
    if tn in an:
        return True
    chars = {
        ch
        for ch in _normalize_match(term)
        if "\u4e00" <= ch <= "\u9fff" and ch not in _CONTENT_STOP
    }
    if len(chars) >= 2:
        present = sum(1 for ch in chars if ch in an)
        if present / len(chars) >= 0.75:
            return True
    return False


def _answer_admits_missing(answer: str) -> bool:
    a = _normalize_match(answer)
    return any(m in a for m in HONEST_MISSING_TERMS)


def _topic_overlap(question: str, answer: str) -> bool:
    qb = _bigrams(question)
    ab = _bigrams(answer)
    return bool(qb & ab)


def reference_reason(
    answer: str,
    expected_terms: list[str],
    forbidden_terms: list[str],
    question: str = "",
) -> str:
    """返回 'forbidden' / 'no_expected' / 'term_match' / 'honest_gap' / 'no_match'，供诊断。"""
    a = _normalize_match(answer)
    for term in forbidden_terms or []:
        t = _normalize_match(term)
        if t and t in a:
            return "forbidden"
    expected = [t for t in (expected_terms or []) if str(t).strip()]
    if not expected:
        return "no_expected"
    for term in expected:
        if _term_match(term, answer):
            return "term_match"
    if _answer_admits_missing(answer) and question and _topic_overlap(question, answer):
        return "honest_gap"
    return "no_match"


def reference_correct(
    answer: str,
    expected_terms: list[str],
    forbidden_terms: list[str],
    question: str = "",
) -> bool:
    """指代正确性 v2：不含干扰实体词，且期望词/同义拆分/数量量词/诚实缺口之一命中。"""
    return reference_reason(answer, expected_terms, forbidden_terms, question) != "no_match" and reference_reason(
        answer, expected_terms, forbidden_terms, question
    ) not in {"forbidden", "no_expected"}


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
    question = str((session.get("turns") or [])[turn_no - 1]) if 0 < turn_no <= len(session.get("turns") or []) else ""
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
                    "correct": reference_correct(
                        answer,
                        p.get("expected_terms") or [],
                        p.get("forbidden_terms") or [],
                        question,
                    ),
                    "reason": reference_reason(
                        answer,
                        p.get("expected_terms") or [],
                        p.get("forbidden_terms") or [],
                        question,
                    ),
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
