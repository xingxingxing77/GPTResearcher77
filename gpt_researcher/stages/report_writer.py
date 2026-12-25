"""GPT Researcher 的报告生成工序。

本模块提供 ReportGenerator 类，负责报告撰写，包括引言、结论与子主题管理。
"""

import asyncio
import json
import logging
import re
import time
import unicodedata
from typing import Dict, Optional

import json_repair

from ..actions import (
    generate_draft_section_titles,
    generate_report,
    write_conclusion,
    write_report_introduction,
)
from ..actions.report_generation import _is_generation_failure_notice
from ..context.research_context import DECLARATION_HEADING
from ..context import research_context as research_context_mod
from ..events import EventKind, get_event_bus_for
from ..tools.model_gateway import ModelGateway, ModelTier
from ..utils.llm import construct_subtopics
from .answer_gap_closure import close_answer_gaps
from .recovery import WorkingMemorySettings

logger = logging.getLogger("research")


def _wm_settings(researcher) -> WorkingMemorySettings:
    """取研究者已建好的开关对象；测试里的假研究者没有 run_ctx 时按 cfg 现算。"""
    run_ctx = getattr(researcher, "run_ctx", None)
    wm = getattr(run_ctx, "wm", None)
    if isinstance(wm, WorkingMemorySettings):
        return wm
    return WorkingMemorySettings.from_cfg(getattr(researcher, "cfg", None))

_SESSION_REUSE_INSTRUCTION = (
    "部分来源复用自上一轮研究（来源标题和内容开头已标注“复用自上一轮研究”及抓取日期）。"
    "引用这些来源时，请说明其来自上一轮研究及抓取日期，不要把它们说成本轮新抓取的资料。"
)


def _no_source_refusal(query: str) -> str:
    """上下文为空时的固定拒答文案（write_report 直接返回它，不调模型）。"""
    return (
        f'未能为“{query}”收集到任何来源材料。'
        "没有检索到任何来源（搜索可能没有结果，或请求被拦截），"
        "因此无法生成一份可靠、有出处的研究报告。"
    )


# plan/69 附录 A：答案覆盖检查提示词 v1；plan/70 修法二按 §3.1.1 规则 2 换成加严版 v2。
# plan/80 保留已校准的判定底座，把每条方面的结论改为统一信息位 slots；无实体、年份、
# 指标、行业或题型分支。
_ANSWER_COVERAGE_PROMPT = """你是研究报告的答案覆盖检查器。给定原始任务、任务拆出的方面清单和报告正文，逐个判断：报告正文是否交代了该方面。

判定规则：
1. 报告正文里有针对该方面的具体陈述，才算已回答（第 5 条规定的“明确说没有资料”按已回答处理）。只是出现相关的话题、名词或小标题，而没有给出该方面所要的具体信息，算未回答。
2. 只看报告正文。不要用你自己的知识替报告补答，也不要评价回答对不对、全不全。
3. 方面清单里的每一个方面都要给出结论，一个都不能漏。
4. 判“已回答”时，从报告正文原样摘录一句能回答该方面的话；判“未回答”时 quote 留空。摘录必须与正文逐字一致，不得改写、删减、合并或调整语序。
5. 报告正文明确说“没有该信息 / 资料未提供 / 无法核实”时，算已回答该信息位：对应 slot 必须是 state=met、kind=absence，quote 必须是从报告正文逐字摘录的那句说明，不得为空。如果方面本身问的就是“有没有 / 是否披露 / 是否存在”，报告回答“没有 / 未披露 / 不存在”时，对应 slot 用 state=met、kind=existence，confirmation_required=false；只说明“无法确认 / 需要进一步核实”时，state=met、kind=existence、confirmation_required=true，confirmation_quote 必须与 quote 是同一整句、逐字一致。
6. 报告只给“可能 / 也许 / 值得关注 / 尚待观察”这类推测时，不算已回答。

每条结论还要给一个 basis（依据类型）：
- direct：报告给了具体陈述，直接回答了该方面；
- absence：报告明确说没有该信息、资料未提供或无法核实，对应 slot 记 state=met，quote 必须是那句说明；
- hedge：报告只给了可能性或推测（state=unmet）；
- existence：方面本身问的是“有没有 / 是否披露 / 是否存在”，报告回答“没有 / 未披露 / 不存在”记 state=met、confirmation_required=false，只说明“无法确认 / 需要进一步核实”记 state=met、confirmation_required=true。

统一信息位规则：
7. 每个方面必须输出非空的 slots 列表；不能只给方面一个总状态。每个 slot 必须是方面原文中的一个连续片段，去掉首尾空白后至少 2 个字；同一方面内不得重复。
8. 一个方面最多 8 个 slot。需要更多 slot 时不要截断，把无法完整拆分的 slot 标为 unknown。
9. state=met 表示该 slot 已被报告交代（给出具体回答，或明确说没有该资料），此时 quote 必须是从报告正文逐字摘录的非空原句；state=unmet 表示报告没有回答该 slot（含只给推测），此时 quote 必须为空；无法判断时 state=unknown，quote 可以为空，非空时仍须逐字来自报告正文。
10. 上面 basis 的四种依据类型由每条 slot 的 kind 字段承载，kind 只能是 direct、absence、hedge、existence；旧依据名 "basis": "direct" 与 kind=direct 同义，但输出只写 kind。kind 只记录依据类型，不得用来改变 met、unmet、unknown 的聚合结果。
11. confirmation_required 缺省为 false，confirmation_quote 缺省为空字符串。只有 state=met 且 kind=existence 时才能设为 true；此时报告原句只表示公开资料尚未确认、需要进一步核实，confirmation_quote 必须与 quote 是同一逐字原句。confirmation_required=false 时 confirmation_quote 必须为空。
12. 先按方面原文拆出所有需要回答的信息位，再逐项核对。只回答了一部分时，其余 slot 必须是 unmet 或 unknown；不要因为方面里出现一个相关陈述就把整条方面标成 met。明确说没有资料的 slot 按第 5 条记 met，不算其余里的 unmet 或 unknown。

只输出 JSON，不要解释：
{"answers": [{"facet_index": 0, "slots": [{"slot": "方面原文连续片段", "state": "met", "quote": "报告原句", "kind": "direct", "confirmation_required": false, "confirmation_quote": ""}]}]}
facet_index 从 0 开始，与方面清单顺序一致；条数必须等于方面数。"""

_REPORT_ABSENCE_PROMPT = """你是研究报告的“资料缺口”抽取员。给你原始任务、方面清单和报告正文。逐个方面找出：报告正文明确说某个具体事项没有资料（例如“没有该信息”“资料未提供”“未说明”“不涉及 X”“未提供 X”）时提到的那个具体事项。

规则：
1. 只看报告正文，不要用你自己的知识补充。
2. item 必须是报告原句里的连续片段（至少 2 个字）；quote 必须是那句原句、逐字一致，不得改写、删减、合并或调整语序。
3. 只列具体的名词性事项，不要把“资料不足 / 无法确认”这类泛泛说法列进来。
4. 每条事项必须属于方面清单里的一个方面，按方面编号输出。
5. 方面清单里每个方面都要给结论（可以是空列表），一个都不能漏；没有就输出空列表。

只输出 JSON，不要解释：
{"items":[{"facet_index":0,"report_absences":[{"item":"报告原句里的具体事项","quote":"报告原句"}]}]}
facet_index 从 0 开始，与方面清单顺序一致；条数必须等于方面数。"""


def _build_report_absence_prompt(query: str, facets: list[str], report_body: str) -> str:
    lines = [f"原始任务：{query}", "方面清单（编号从 0 开始）："]
    lines += [f"{i}. {text}" for i, text in enumerate(facets)]
    lines.append("报告正文：")
    lines.append(report_body)
    return _REPORT_ABSENCE_PROMPT + "\n\n" + "\n".join(lines)


def _parse_report_absence_items(raw: str, count: int) -> tuple[list[list] | None, str]:
    """解析专用抽取调用的 JSON；列表为 None 表示整次作废。"""
    try:
        parsed = json_repair.loads(raw or "")
    except Exception:
        return None, "parse_failed"
    if not isinstance(parsed, dict):
        return None, "parse_failed"
    items = parsed.get("items")
    if not isinstance(items, list):
        return None, "parse_failed"
    if len(items) != count:
        return None, "count_mismatch"
    by_index: dict[int, list] = {}
    for item in items:
        if not isinstance(item, dict):
            return None, "parse_failed"
        index = item.get("facet_index")
        if type(index) is not int or not 0 <= index < count or index in by_index:
            return None, "index_mismatch"
        absences = item.get("report_absences", [])
        if absences is None:
            absences = []
        if not isinstance(absences, list):
            return None, "absences_not_list"
        by_index[index] = absences
    return [by_index[i] for i in range(count)], ""


# plan/69：答案覆盖检查等待上限。校准重放对本次调用实测 21 次：2.2–118.1 秒，
# 其中 3 次超过 100 秒；180 秒在实测最大值上留约 50% 余量（用户 2026-12-05 裁定）。
# 超时只让这次核对记 fallback，不拒绝交付报告。回滚：调小本常量。
_ANSWER_COVERAGE_TIMEOUT_S = 180

# plan/82：覆盖不全时的有界补齐提示词。输入只有方面原文、未覆盖片段和报告正文；
# 不写示例、不出现任何考卷题面词。
_ANSWER_SLOT_RETRY_PROMPT = """你是研究报告的信息位补齐员。下面每条方面列出了原文里还没被覆盖的片段，报告正文和方面原文也给你。
请只给这些未覆盖片段各补一个信息位：
1. 信息位（slot）必须是方面原文里的连续片段，去首尾空白后至少 2 个字；
2. 报告正文具体回答了该片段时，state=met，并从报告正文逐字摘录一句能回答它的话，不得改写、删减、合并或调整语序；
3. 报告明确说没有该信息时，state=unmet，quote 为空；
4. 判断不了时 state=unknown，quote 可以为空；
5. 每个未覆盖片段至少给一个信息位，不要漏；不要输出补充清单以外的方面。
只输出 JSON，不要解释：
{"answers":[{"facet_index":0,"slots":[{"slot":"方面原文连续片段","state":"met","quote":"报告原句","kind":"direct","confirmation_required":false,"confirmation_quote":""}]}]}
facet_index 是补充清单里的编号，从 0 开始；条数必须等于补充清单的方面数。"""


# plan/70 v6/v7：答案核对与声明门两处调用的输出上限。思考型模型把"思考＋正文"
# 算在同一份额度里；8192 会被思考吃满、正文为空（A1 实测 24 次里 2 次）。
# 65536 是"思考＋JSON 正文"够用的天花板（端点实测接受 16384/32768/65536），
# 不是模型最大。回滚：调小本常量（但不要低于 8192）。
_ANSWER_COVERAGE_MAX_TOKENS = 65536

# plan/70 修法一：声明门提示词（plan/70 附录 B v2 原文；校准第 2 轮 a–d 通过后定稿）。
# 无示例、无实体/年份/指标/题型词；改写需新预注册。
_DECLARATION_GATE_PROMPT = """你是研究报告的声明把关员。给你用户的原始问题，和若干条准备写进报告末尾"未覆盖/未完成方面"的条目。逐条判断：这条问的事，是不是用户原始问题所问的。

判定规则：
1. 一条算"用户问到的"，当且仅当它问的事能由原始问题的字面意思直接展开得到。对"怎么样、如何、有哪些"这类泛问法做通常意义的展开（现状、原因、成效、问题、后续安排等），算用户问到的。
2. 条目里出现了原始问题没有提到的具体事物——具体的项目、产品、业务、事件、地点、机构、数字或专有名称，也就是只看原始问题、不看任何资料就想不出来的东西——算"超出"。条目里表示问题维度或展开方向的常用词（现状、规模、进展、原因、影响、问题、反馈、风险、后续安排等）不算具体事物；条目问得细不细、展开到第几层，都不影响判断。
3. 只依据原始问题和这一条的文字判断，不要用自己的知识补充，也不要评价这一条问得好不好。
4. 每一条都要给出结论，一个都不能漏。

只输出 JSON，不要解释：
{"items": [{"item_index": 0, "asked_by_user": true}, {"item_index": 1, "asked_by_user": false}]}
item_index 从 0 开始，与条目清单顺序一致；条数必须等于条目数。"""

# plan/70：声明门等待上限。校准重放实测最大 300 秒（含 2 次超时截断），
# 用户 2026-12-06 定为 300 秒。超时只让这次门记 fallback（声明只印数量），不拒绝交付报告。
_DECLARATION_GATE_TIMEOUT_S = 300

# 原句校验前统一写法的开关。回滚＝改成 False，退回原文子串比对。
_ANSWER_QUOTE_NORMALIZE = True

_DECLARATION_RE = re.compile(r"##\s*" + re.escape(DECLARATION_HEADING) + r"\s*\n.*$", re.S)

# 中英标点统一（全角数字/字母/标点另由 NFKC 转半角）
_PUNCT_MAP = str.maketrans(
    {
        "，": ",", "。": ".", "？": "?", "！": "!", "：": ":", "；": ";",
        "“": '"', "”": '"', "‘": "'", "’": "'",
        "、": ",", "《": "<", "》": ">", "【": "[", "】": "]", "—": "-",
    }
)
# markdown 记号：标题/强调/代码用的 # * `、表格线 |、引用标记 [数字] 或 [数字-数字]
_MARKDOWN_RE = re.compile(r"[#*`|]|\[\d+(?:\s*[-,]\s*\d+)*\]")


def _normalize_quote_text(text: str) -> str:
    """原句校验前的写法统一（通用，不含任何题面词）。

    全角转半角 → 中英标点统一 → 去 markdown 记号 → 去全部空白。
    报告正文与模型摘的原句各做一遍同样的处理再比对，写法差异就不会被当成"对不上"。
    """
    if not _ANSWER_QUOTE_NORMALIZE:
        return text or ""
    normalized = unicodedata.normalize("NFKC", text or "")
    normalized = normalized.translate(_PUNCT_MAP)
    normalized = _MARKDOWN_RE.sub("", normalized)
    return re.sub(r"\s+", "", normalized)


def _quote_in_report(quote: str, report_body: str) -> bool:
    """模型摘的原句是否真的来自报告正文（空摘句不算）。"""
    if not (quote or "").strip():
        return False
    if not _ANSWER_QUOTE_NORMALIZE:
        return quote in (report_body or "")
    needle = _normalize_quote_text(quote)
    return bool(needle) and needle in _normalize_quote_text(report_body)


def _build_answer_coverage_prompt(query: str, facets: list[str], report_body: str) -> str:
    lines = [f"原始任务：{query}", "方面清单（编号从 0 开始）："]
    lines += [f"{i}. {text}" for i, text in enumerate(facets)]
    lines.append("报告正文：")
    lines.append(report_body)
    return _ANSWER_COVERAGE_PROMPT + "\n\n" + "\n".join(lines)


_SLOT_STATES = ("met", "unmet", "unknown")
_SLOT_KINDS = ("direct", "absence", "hedge", "existence")

# plan/90：报告明确说“没有”的通用否定词（语言层面的通用词，不含题目词）。
_NEGATIVE_MARKERS = (
    "没有", "未提供", "未披露", "未说明", "不涉及", "不说明", "不记录", "不回答",
    "无法确认", "无法核实", "暂无", "缺乏", "未包含", "不包括",
)


def _validate_report_absences(raw, report_body: str) -> tuple[list[dict], list[str]]:
    """plan/90：校验“报告明说没有的具体事项”；不合法条目单条丢弃，不连累方面。"""
    items: list[dict] = []
    errors: list[str] = []
    if raw is None:
        return items, errors
    if not isinstance(raw, list):
        return items, ["not_list"]
    for entry in raw:
        if not isinstance(entry, dict):
            errors.append("item_not_object")
            continue
        item = entry.get("item")
        quote = entry.get("quote")
        if not isinstance(item, str) or not isinstance(quote, str):
            errors.append("field_invalid")
            continue
        item = item.strip()
        quote = quote.strip()
        if len(item) < 2:
            errors.append("item_too_short")
            continue
        if not quote or not _quote_in_report(quote, report_body):
            errors.append("quote_not_in_report")
            continue
        if _normalize_quote_text(item) not in _normalize_quote_text(quote):
            errors.append("item_not_in_quote")
            continue
        if not any(marker in _normalize_quote_text(quote) for marker in _NEGATIVE_MARKERS):
            errors.append("no_negative_marker")
            continue
        items.append({"item": item, "quote": quote})
    return items, errors

# plan/80 §3.1：覆盖度校验使用通用连接词和疑问词，不删除“的地得”。
_COVERAGE_CONNECTORS = (
    "以及", "并且", "同时", "还有", "或者", "分别", "各自",
    "和", "与", "及",
)
_COVERAGE_QUESTION_TOKENS = (
    "是什么", "是多少", "如何", "怎样的", "有哪些", "是否", "有没有",
    "多少", "哪", "什么", "谁", "何时", "由谁", "怎样", "怎么", "吗", "呢",
)
_COVERAGE_DECORATIVE_PUNCT_RE = re.compile(
    r"""(?:\.{2,})|["'`＂＇“”‘’「」『』()\[\]{}<>（）［］｛｝【】〔〕《》〈〉—–―‒−－﹣·・•‧∙⋅…⋯-]"""
)
_COVERAGE_SEGMENT_SPLIT_RE = re.compile(r"[,，、:：;；.。?？!！\s]+")


def _parse_answer_coverage(raw: str, count: int) -> tuple[list[dict] | None, str]:
    """解析答案覆盖检查的 JSON，返回 (按方面顺序的原始 slot 条目, 失败原因)。

    列表为 None 表示整次核对作废：格式解析失败 / 条数对不上 / 编号对不上 / 条目不是对象。
    单个方面里的 slots 是否合法由 _validate_answer_slots 判断；某项非法只让该方面落 unknown。
    """
    try:
        parsed = json_repair.loads(raw or "")
    except Exception:
        return None, "parse_failed"
    if not isinstance(parsed, dict):
        return None, "parse_failed"
    answers = parsed.get("answers")
    if not isinstance(answers, list):
        return None, "parse_failed"
    if len(answers) != count:
        return None, "count_mismatch"
    by_index: dict[int, dict] = {}
    for item in answers:
        if not isinstance(item, dict):
            return None, "parse_failed"
        index = item.get("facet_index")
        if type(index) is not int or not 0 <= index < count or index in by_index:
            return None, "index_mismatch"
        by_index[index] = item
    return [by_index[i] for i in range(count)], ""


def _stored_slots(raw_slots) -> list[dict]:
    """保留可 JSON 落账的 slot 快照；不按 8 条上限截断。"""
    if not isinstance(raw_slots, list):
        return []
    stored: list[dict] = []
    for raw in raw_slots:
        if not isinstance(raw, dict):
            continue
        item = {}
        for key in (
            "slot", "state", "quote", "kind",
            "confirmation_required", "confirmation_quote",
        ):
            if key not in raw:
                continue
            value = raw[key]
            if value is None or isinstance(value, (str, bool)):
                item[key] = value
            else:
                item[key] = str(value)
        stored.append(item)
    return stored


def _coverage_residual_segments(facet_text: str, slots: list[dict]) -> list[str]:
    """返回没有 slot 触及的信息片段；保留子串双向触及语义。"""
    marked_chunks: list[str] = []
    for chunk in re.split(r"\s+", facet_text or ""):
        normalized = _COVERAGE_DECORATIVE_PUNCT_RE.sub(
            "", _normalize_quote_text(chunk)
        )
        for connector in sorted(_COVERAGE_CONNECTORS, key=len, reverse=True):
            normalized = normalized.replace(connector, "\n")
        marked_chunks.append(normalized)

    segments: list[str] = []
    for raw_segment in _COVERAGE_SEGMENT_SPLIT_RE.split("\n".join(marked_chunks)):
        segment = raw_segment
        for token in sorted(_COVERAGE_QUESTION_TOKENS, key=len, reverse=True):
            segment = segment.replace(token, "")
        if len(segment) >= 2:
            segments.append(segment)

    normalized_slots: list[str] = []
    for slot in slots:
        normalized_slot = _COVERAGE_DECORATIVE_PUNCT_RE.sub(
            "", _normalize_quote_text(str(slot.get("slot") or ""))
        )
        for raw_slot_segment in _COVERAGE_SEGMENT_SPLIT_RE.split(normalized_slot):
            slot_segment = raw_slot_segment
            for token in sorted(_COVERAGE_QUESTION_TOKENS, key=len, reverse=True):
                slot_segment = slot_segment.replace(token, "")
            if slot_segment:
                normalized_slots.append(slot_segment)
    return [
        segment
        for segment in segments
        if not any(
            normalized_slot in segment or segment in normalized_slot
            for normalized_slot in normalized_slots
        )
    ]


def _validate_single_slot(
    facet_text: str, report_body: str, raw
) -> tuple[dict | None, str]:
    """校验单个信息位（不含重复和覆盖检查）；返回 (规范化的 slot, 错误名)。"""
    if not isinstance(raw, dict):
        return None, "slot_not_object"
    for required in ("slot", "state", "quote", "kind"):
        if required not in raw or not isinstance(raw[required], str):
            return None, "slot_field_invalid"

    slot_text = raw["slot"].strip()
    normalized_slot = _normalize_quote_text(slot_text)
    if len(slot_text) < 2 or len(normalized_slot) < 2:
        return None, "slot_too_short"
    if normalized_slot not in _normalize_quote_text(facet_text):
        return None, "slot_not_in_facet"

    state = raw["state"]
    kind = raw["kind"]
    quote = raw["quote"]
    if state not in _SLOT_STATES:
        return None, "state_invalid"
    if kind not in _SLOT_KINDS:
        return None, "kind_invalid"
    if state == "met" and not _quote_in_report(quote, report_body):
        return None, "met_quote_invalid"
    if state == "unmet" and quote:
        return None, "unmet_quote_not_empty"
    if state == "unknown" and quote and not _quote_in_report(quote, report_body):
        return None, "unknown_quote_invalid"

    confirmation_required = raw.get("confirmation_required", False)
    confirmation_quote = raw.get("confirmation_quote", "")
    if type(confirmation_required) is not bool:
        return None, "confirmation_required_invalid"
    if not isinstance(confirmation_quote, str):
        return None, "confirmation_quote_invalid"
    if confirmation_required:
        if state != "met" or kind != "existence":
            return None, "confirmation_state_invalid"
        if (
            not confirmation_quote
            or not _quote_in_report(confirmation_quote, report_body)
            or _normalize_quote_text(confirmation_quote)
            != _normalize_quote_text(quote)
        ):
            return None, "confirmation_quote_invalid"
    elif confirmation_quote:
        return None, "unexpected_confirmation_quote"

    return {
        "slot": slot_text,
        "state": state,
        "quote": quote,
        "kind": kind,
        "confirmation_required": confirmation_required,
        "confirmation_quote": confirmation_quote,
    }, ""


def _validate_answer_slots(
    facet_text: str, report_body: str, raw_slots
) -> tuple[list[dict], str, list[str]]:
    """校验一个方面的 slot 契约。

    返回 (slot 列表, 错误名, 未覆盖片段)。
    - 其他字段/摘句/上限错误：返回未校验快照和错误名，方面落 unknown（与现状一致）。
    - 只有覆盖不全（coverage_incomplete）分两种情况：
      * 至少一个合法信息位是 met：返回已校验的 slot 和未覆盖片段，交给上层记“部分回答”；
      * 一个 met 都没有：返回未校验快照、错误名和未覆盖片段，方面维持 unknown。
    """
    snapshot = _stored_slots(raw_slots)
    if not isinstance(raw_slots, list):
        return snapshot, "slots_not_list", []
    if not raw_slots:
        return snapshot, "empty_slots", []
    if len(raw_slots) > 8:
        return snapshot, "slots_over_limit", []

    seen: set[str] = set()
    valid: list[dict] = []
    for raw in raw_slots:
        slot, error = _validate_single_slot(facet_text, report_body, raw)
        if error:
            return snapshot, error, []
        normalized_slot = _normalize_quote_text(str(slot.get("slot") or ""))
        if normalized_slot in seen:
            return snapshot, "duplicate_slot", []
        seen.add(normalized_slot)
        valid.append(slot)

    residual = _coverage_residual_segments(facet_text, valid)
    if residual:
        if any(slot.get("state") == "met" for slot in valid):
            return valid, "", residual
        return snapshot, "coverage_incomplete", residual
    return valid, "", []


def _slot_touches_segment(slot_text: str, segment: str) -> bool:
    """补齐项是否触及某个未覆盖片段（沿用双向包含语义）。"""
    slot = _COVERAGE_DECORATIVE_PUNCT_RE.sub("", _normalize_quote_text(slot_text))
    part = _COVERAGE_DECORATIVE_PUNCT_RE.sub("", _normalize_quote_text(segment))
    return bool(slot and part and (slot in part or part in slot))


def _merge_retry_slots(
    existing: list[dict], accepted: list[dict], residual: list[str]
) -> list[dict]:
    """把补齐项并入原有信息位：去重、按触及未覆盖片段数从多到少、合并后不超过 8 条。"""
    merged = list(existing)
    seen = {_normalize_quote_text(str(slot.get("slot") or "")) for slot in merged}
    ranked = sorted(
        accepted,
        key=lambda slot: sum(
            1 for segment in residual if _slot_touches_segment(str(slot.get("slot") or ""), segment)
        ),
        reverse=True,
    )
    for slot in ranked:
        normalized = _normalize_quote_text(str(slot.get("slot") or ""))
        if normalized in seen:
            continue
        if len(merged) >= 8:
            break
        merged.append(slot)
        seen.add(normalized)
    return merged


def _build_answer_slot_retry_prompt(items: list[tuple[str, list[str]]], report_body: str) -> str:
    lines = ["补充清单（编号从 0 开始）："]
    for index, (facet_text, residual) in enumerate(items):
        lines.append(f"{index}. 方面原文：{facet_text}")
        lines.append("   未覆盖片段：" + "、".join(residual))
    lines.append("报告正文：")
    lines.append(report_body)
    return _ANSWER_SLOT_RETRY_PROMPT + "\n\n" + "\n".join(lines)


def _aggregate_answer_slots(slots: list[dict]) -> str:
    """把 slot 状态聚合成方面状态；kind 和 confirmation 不参与聚合。"""
    states = [slot["state"] for slot in slots]
    if "met" in states:
        return "answered"
    if states and all(state == "unmet" for state in states):
        return "missing"
    return "unknown"


async def check_answer_coverage_llm(query: str, facet_texts: list[str], report_body: str, llm_call) -> tuple[list[str] | None, dict]:
    """调模型核对每个方面的信息位，并把 slot 聚合为方面状态。

    plan/82：覆盖不全且有 met 信息位时，先做一次有界补齐（只补未覆盖片段）；
    补不齐不再整条作废，返回未覆盖片段供上层记“部分回答”。其他校验失败仍整条 unknown。

    返回 statuses、meta。超时、出错、空文本、解析失败、条数或编号对不上仍整次作废。
    """
    facets = [str(text or "") for text in (facet_texts or [])]
    prompt = _build_answer_coverage_prompt(query, facets, report_body)
    started = time.monotonic()
    try:
        raw = await asyncio.wait_for(
            llm_call(prompt, "report.answer_coverage"), timeout=_ANSWER_COVERAGE_TIMEOUT_S
        )
    except Exception as exc:  # noqa: BLE001 —— 分诊需要留下错误名
        return None, {
            "source": "fallback",
            "seconds": round(time.monotonic() - started, 1),
            "error": type(exc).__name__,
            "quotes": [],
            "bases": [],
        }
    elapsed = round(time.monotonic() - started, 1)
    if not str(raw or "").strip():
        return None, {"source": "fallback", "seconds": elapsed, "error": "empty_response",
                      "quotes": [], "bases": []}
    rows, reason = _parse_answer_coverage(raw, len(facets))
    if rows is None:
        return None, {"source": "fallback", "seconds": elapsed, "error": reason,
                      "quotes": [], "bases": []}

    all_slots: list[list[dict]] = []
    slot_errors: list[str] = []
    residuals: list[list[str]] = []
    for facet, row in zip(facets, rows):
        slots, error, residual = _validate_answer_slots(facet, report_body, row.get("slots"))
        all_slots.append(slots)
        slot_errors.append(error)
        residuals.append(residual)

    retry_info = {"attempted": False, "facets": 0, "seconds": 0.0, "error": "", "accepted": 0}
    retry_indexes = [
        index for index, error in enumerate(slot_errors)
        if not error and residuals[index] and any(slot.get("state") == "met" for slot in all_slots[index])
    ]
    if retry_indexes:
        retry_info["attempted"] = True
        retry_info["facets"] = len(retry_indexes)
        retry_started = time.monotonic()
        retry_prompt = _build_answer_slot_retry_prompt(
            [(facets[index], residuals[index]) for index in retry_indexes], report_body
        )
        try:
            retry_raw = await asyncio.wait_for(
                llm_call(retry_prompt, "report.answer_slots_retry"),
                timeout=_ANSWER_COVERAGE_TIMEOUT_S,
            )
            retry_rows, retry_reason = _parse_answer_coverage(retry_raw, len(retry_indexes))
            if retry_rows is None:
                retry_info["error"] = retry_reason
            else:
                for index, row in zip(retry_indexes, retry_rows):
                    facet = facets[index]
                    existing = all_slots[index]
                    existing_seen = {_normalize_quote_text(str(slot.get("slot") or "")) for slot in existing}
                    accepted: list[dict] = []
                    for raw_slot in row.get("slots") or []:
                        slot, error = _validate_single_slot(facet, report_body, raw_slot)
                        if error:
                            continue
                        normalized = _normalize_quote_text(str(slot.get("slot") or ""))
                        if normalized in existing_seen:
                            continue
                        if not any(_slot_touches_segment(str(slot.get("slot") or ""), segment) for segment in residuals[index]):
                            continue
                        accepted.append(slot)
                    merged = _merge_retry_slots(existing, accepted, residuals[index])
                    retry_info["accepted"] += len(merged) - len(existing)
                    all_slots[index] = merged
                    residuals[index] = _coverage_residual_segments(facet, merged)
        except Exception as exc:  # noqa: BLE001 —— 补齐失败只记账，不改本来的校验结论
            retry_info["error"] = type(exc).__name__
        retry_info["seconds"] = round(time.monotonic() - retry_started, 1)

    statuses: list[str] = []
    quotes: list[str] = []
    bases: list[str] = []
    uncovered_segments: list[list[str]] = []
    final_slots: list[list[dict]] = []
    for index, facet in enumerate(facets):
        error = slot_errors[index]
        slots = all_slots[index]
        residual = residuals[index]
        if error:
            status = "unknown"
            uncovered_segments.append([])
        else:
            status = _aggregate_answer_slots(slots)
            if status == "answered" and residual:
                uncovered_segments.append(residual)
            else:
                uncovered_segments.append([])
        final_slots.append(slots)
        met_quote = next(
            (str(slot.get("quote") or "") for slot in slots if slot.get("state") == "met"),
            "",
        )
        any_quote = next((str(slot.get("quote") or "") for slot in slots if slot.get("quote")), "")
        quotes.append(met_quote or any_quote)
        bases.append(str(slots[0].get("kind") or "") if slots else "")
        statuses.append(status)

    # plan/90 第二版：单独一次调用，只抽“报告明说没有的具体事项”；失败不影响主核对
    absence_started = time.monotonic()
    report_absences: list[list[dict]] = [[] for _ in facets]
    report_absence_errors: list[list[str]] = [[] for _ in facets]
    absence_source, absence_error = "llm", ""
    try:
        absence_raw = await asyncio.wait_for(
            llm_call(
                _build_report_absence_prompt(query, facets, report_body),
                "report.report_absences",
            ),
            timeout=_ANSWER_COVERAGE_TIMEOUT_S,
        )
    except Exception as exc:  # noqa: BLE001
        absence_raw = ""
        absence_source, absence_error = "fallback", type(exc).__name__
    absence_seconds = round(time.monotonic() - absence_started, 1)
    if absence_source == "llm":
        if not str(absence_raw or "").strip():
            absence_source, absence_error = "fallback", "empty_response"
        else:
            absence_rows, absence_reason = _parse_report_absence_items(absence_raw, len(facets))
            if absence_rows is None:
                absence_source, absence_error = "fallback", absence_reason
            else:
                for index, raw_absences in enumerate(absence_rows):
                    items, errors = _validate_report_absences(raw_absences, report_body)
                    report_absences[index] = items
                    report_absence_errors[index] = errors

    return statuses, {
        "source": "llm",
        "seconds": elapsed,
        "error": "",
        "quotes": quotes,
        "bases": bases,
        "slots": final_slots,
        "slot_errors": slot_errors,
        "uncovered_segments": uncovered_segments,
        "retry": retry_info,
        "report_absences": report_absences,
        "report_absence_errors": report_absence_errors,
        "report_absence_source": absence_source,
        "report_absence_seconds": absence_seconds,
        "report_absence_error": absence_error,
    }


def _strip_declaration_brackets(text: str) -> str | None:
    """plan/70 修法一第 1 步：去掉方面原文里的中英文括号及其内容。

    括号（中英文都算）连同里面的内容去掉，括号前后的空白收成一个空格；
    括号不闭合（含多余的右括号）返回 None；剪完为空返回空串。
    纯标点操作，不含任何题面词；与判分器 p134_a_compute_plan67.strip_bracketed
    行为一致（测试钉住）。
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


def _build_declaration_gate_prompt(query: str, items: list[str]) -> str:
    """plan/70 附录 B 的输入拼法：原始问题 ＋ 编号从 0 开始的条目清单。"""
    return (
        _DECLARATION_GATE_PROMPT
        + "\n\n"
        + f"原始问题：{query}\n条目清单（编号从 0 开始）：\n"
        + "\n".join(f"{i}. {text}" for i, text in enumerate(items))
    )


def _parse_declaration_gate(raw: str, count: int) -> tuple[list[bool] | None, str]:
    """解析声明门输出，返回 (按条目顺序的"用户问到的"列表, 失败原因)。

    列表为 None 表示整次作废：格式解析失败 / 条数对不上 / 编号对不上。
    """
    try:
        parsed = json_repair.loads(raw or "")
    except Exception:
        return None, "parse_failed"
    if not isinstance(parsed, dict):
        return None, "parse_failed"
    items = parsed.get("items")
    if not isinstance(items, list):
        return None, "parse_failed"
    if len(items) != count:
        return None, "count_mismatch"
    by_index: dict[int, bool] = {}
    for item in items:
        if not isinstance(item, dict):
            return None, "parse_failed"
        index = item.get("item_index")
        asked = item.get("asked_by_user")
        if type(index) is not int or not 0 <= index < count or index in by_index:
            return None, "index_mismatch"
        if not isinstance(asked, bool):
            return None, "parse_failed"
        by_index[index] = asked
    return [by_index[i] for i in range(count)], ""


async def confirm_declaration_items(query: str, items_text_list: list[str], llm_call) -> tuple[list[bool] | None, dict]:
    """plan/70 修法一第 2 步：逐条确认条目是不是用户原始问题问到的事。

    模块级函数：产品写报告流程与重放脚本都调它，保证是同一份逻辑。
    llm_call 是 async (prompt: str, purpose: str) -> str。等待上限 _DECLARATION_GATE_TIMEOUT_S；
    超时、出错、空文本、解析失败、条数或编号对不上 → 返回 (None, meta) 整次作废。
    返回 (按条目顺序的 bool 列表, meta{source, seconds, error})；
    source 取值：llm / fallback（skipped 只在没有任何条目时由调用方处理）。
    """
    items = [str(text or "") for text in (items_text_list or [])]
    if not items:
        return [], {"source": "skipped", "seconds": 0.0, "error": ""}
    prompt = _build_declaration_gate_prompt(query, items)
    started = time.monotonic()
    try:
        raw = await asyncio.wait_for(
            llm_call(prompt, "report.declaration_gate"),
            timeout=_DECLARATION_GATE_TIMEOUT_S,
        )
    except Exception as exc:  # noqa: BLE001 —— 分诊需要留下错误名
        return None, {
            "source": "fallback",
            "seconds": round(time.monotonic() - started, 1),
            "error": type(exc).__name__,
        }
    elapsed = round(time.monotonic() - started, 1)
    if not str(raw or "").strip():
        return None, {"source": "fallback", "seconds": elapsed, "error": "empty_response"}
    verdicts, reason = _parse_declaration_gate(raw, len(items))
    if verdicts is None:
        return None, {"source": "fallback", "seconds": elapsed, "error": reason}
    return verdicts, {"source": "llm", "seconds": elapsed, "error": ""}


class ReportGenerator:
    """基于研究数据生成报告。

    该类负责报告生成的各个方面，包括撰写引言、结论以及管理报告结构。

    Attributes:
        researcher: 所属的 GPTResearcher 实例。
        research_params: 用于报告生成的参数字典。
    """

    def __init__(self, researcher):
        """初始化 ReportGenerator。

        Args:
            researcher: 拥有该生成器的 GPTResearcher 实例。
        """
        self.researcher = researcher
        self.research_params = {
            "query": self.researcher.query,
            "agent_role_prompt": self.researcher.cfg.agent_role or self.researcher.role,
            "report_type": self.researcher.report_type,
            "report_source": self.researcher.report_source,
            "tone": self.researcher.tone,
            "websocket": self.researcher.websocket,
            "cfg": self.researcher.cfg,
            "headers": self.researcher.headers,
        }

    """
    写当前研究任务的报告正文：先把已选图片推送给前端，再把上下文交给
    actions.generate_report 组装提示词并调用 LLM，是 write_report 链路的最后一跳。
    调用方包括 GPTResearcher.write_report、详细报告的子主题撰写以及各类示例/评测脚本。
    注意上下文为空时它不会调用 LLM，而是直接返回一段「未收集到来源」的拒答文案，
    避免生成看似有据可查的空报告。
    """
    async def write_report(self, existing_headers: list = [], relevant_written_contents: list = [], ext_context=None, custom_prompt="", available_images: list = None) -> str:
        """
        撰写报告正文；上下文为空时直接返回拒答文案而不调用 LLM。

        Args:
            existing_headers (list): 已有标题列表。
            relevant_written_contents (list): 相关已写内容列表。
            ext_context (Optional): 外部上下文（如果有）。
            custom_prompt (str): 报告的自定义提示词。
            available_images (list): 可嵌入的预生成图片。

        Returns:
            str: 生成的报告。
        """
        available_images = available_images or []
        
        # 在写报告之前先发送已选图片
        events = get_event_bus_for(self.researcher)
        research_images = self.researcher.get_research_images()
        if research_images:
            events.emit(
                EventKind.IMAGES,
                "selected_images",
                json.dumps(research_images),
                data=research_images,
                verbose_only=False,
            )

        context = ext_context or self.researcher.context

        # 避免凭空编造报告：若未采集到任何研究内容
        # （所有检索器都返回空/被拦截/被限流），不要默默写出一份看似有据可查的报告，
        # 而是明确拒答，让问题可见。
        _ctx = "\n".join(context) if isinstance(context, list) else str(context or "")
        if not _ctx.strip():
            return _no_source_refusal(self.researcher.query)
        
        # 记录图片可用情况
        if available_images:
            events.progress(
                "images_available",
                f"🖼️ 有 {len(available_images)} 张预生成图片可嵌入报告",
            )

        events.progress(
            "writing_report",
            f"✍️ 正在为《{self.researcher.query}》撰写报告……",
        )

        report_params = self.research_params.copy()
        if not report_params["agent_role_prompt"]:
            report_params["agent_role_prompt"] = self.researcher.cfg.agent_role or self.researcher.role
        report_params["context"] = context
        report_params["custom_prompt"] = custom_prompt
        report_params["available_images"] = available_images  # 传入预生成的图片
        reuse_meta = getattr(self.researcher.research_context, "reuse_meta", None)
        if isinstance(reuse_meta, dict) and reuse_meta.get("reused"):
            report_params["extra_system_instruction"] = _SESSION_REUSE_INSTRUCTION

        if self.researcher.report_type == "subtopic_report":
            report_params.update({
                "main_topic": self.researcher.parent_query,
                "existing_headers": existing_headers,
                "relevant_written_contents": relevant_written_contents,
                "cost_callback": self.researcher.add_costs,
            })
        else:
            report_params["cost_callback"] = self.researcher.add_costs

        async with events.span(
            "report.write", parent=getattr(self.researcher, "parent_query", "") or ""
        ):
            report = await generate_report(**report_params, **self.researcher.kwargs)

        is_failure_notice = _is_generation_failure_notice(report)

        # plan/69：报告正文生成后、追加声明前，做一次"答了没有"核对（一次快速模型调用）。
        # 结果只进账本，由下面的声明小节如实列出没回答的方面；检查失败不拒绝交付报告。
        try:
            await self._check_answer_coverage(report)
        except Exception:
            logger.warning("答案覆盖检查异常（已忽略，不影响交付报告）", exc_info=True)

        # plan/117：核对后、声明前，按缺口闭环决定是否补查并补写一稿。
        if getattr(self.researcher.cfg, "answer_gap_closure", False) and (
            self.researcher.report_type != "subtopic_report"
        ):
            def _ctx_text(value):
                if isinstance(value, list):
                    return " ".join(str(item) for item in value)
                return str(value or "")

            closure_context_before = _ctx_text(self.researcher.context)

            async def _regenerate(instruction: str) -> str:
                params = report_params.copy()
                params["websocket"] = None
                if ext_context:
                    current = _ctx_text(self.researcher.context)
                    pieces = (
                        current[len(closure_context_before):].strip()
                        if current.startswith(closure_context_before)
                        else ""
                    )
                    params["context"] = (
                        f"{ext_context} {pieces}".strip() if pieces else ext_context
                    )
                else:
                    params["context"] = self.researcher.context
                previous = str(params.get("extra_system_instruction") or "")
                params["extra_system_instruction"] = (
                    f"{previous}\n\n{instruction}" if previous else instruction
                )
                return await generate_report(**params, **self.researcher.kwargs)

            try:
                outcome = await close_answer_gaps(
                    self,
                    report,
                    regenerate=_regenerate,
                    recheck=self._check_answer_coverage,
                    query_domains=self.researcher.query_domains,
                )
                report = outcome.report
                if outcome.delivered == "second":
                    websocket = getattr(self.researcher, "websocket", None)
                    if websocket is not None:
                        await websocket.send_json(
                            {"type": "report_complete", "output": report}
                        )
            except Exception:
                logger.warning("答案缺口闭环异常（已忽略，不影响交付报告）", exc_info=True)

        # plan/65 r2：确定性追加"未覆盖/未完成方面"声明（不调 LLM、不改报告提示词）；
        # plan/70 修法一：产品默认只印数量（不调模型）；机制全开时先剪括号再逐条确认。
        # 只列方面文字与原因，不列答案，判分器把该小节排除出 S4。
        try:
            settings = _wm_settings(self.researcher)
            if (
                not is_failure_notice
                and settings.ledger
                and settings.plan_coverage
            ):
                declaration = await self._build_coverage_declaration()
                if declaration and report:
                    report = report.rstrip() + "\n\n" + declaration + "\n"
        except Exception:
            pass

        events.progress(
            "report_written",
            f"📝 已完成《{self.researcher.query}》的报告撰写",
        )

        return report

    def _declaration_llm_call(self):
        """声明门用的模型入口（与答案核对同一后端与参数；成本回调照挂）。"""
        cfg = self.researcher.cfg
        gateway = getattr(self.researcher, "gateway", None)
        use_bound_callback = isinstance(gateway, ModelGateway)
        if not use_bound_callback:
            gateway = ModelGateway(cfg, events=None)
        cost_callback = (
            None if use_bound_callback else getattr(self.researcher, "add_costs", None)
        )

        async def llm_call(
            prompt: str, purpose: str = "report.declaration_gate"
        ) -> str:
            outcome = await gateway.text(
                ModelTier.FAST,
                [{"role": "user", "content": prompt}],
                purpose=purpose,
                model=cfg.fast_llm_model,
                llm_provider=cfg.fast_llm_provider,
                temperature=0.2,
                max_tokens=_ANSWER_COVERAGE_MAX_TOKENS,
                llm_kwargs=getattr(cfg, "llm_kwargs", None),
                cost_callback=cost_callback,
            )
            if not outcome.ok:
                raise RuntimeError(outcome.error_type or outcome.reason or "llm_error")
            return str(outcome.text or "")

        return llm_call

    async def _build_coverage_declaration(self) -> str:
        async with get_event_bus_for(self.researcher).span(
            "report.declaration",
            parent=getattr(self.researcher, "parent_query", "") or "",
        ):
            return await self._build_coverage_declaration_impl()

    async def _build_coverage_declaration_impl(self) -> str:
        """plan/70 修法一：印声明之前把关，按形态返回声明小节文本。

        - `_DECLARATION_LIST_FACETS=False`（产品默认）：只印数量，不调模型；
        - 常量 True、声明门开关关：逐条列方面原文（plan/70 之前的行为）；
        - 常量 True、开关开：剪括号 → 逐条确认 → 只印判"用户问到的"（用剪过的文字）；
          门没做成（超时/出错/解析失败/条数对不上）→ 只印数量，不印任何方面文字。
        """
        ctx = self.researcher.research_context
        settings = _wm_settings(self.researcher)
        entries = ctx.declaration_entries()
        # 只印数量排在最前：不管声明门开关是开是关，都不调模型（plan/70 v4 裁定第 6 条）。
        if not research_context_mod._DECLARATION_LIST_FACETS:
            ctx.record_declaration_gate(source="off", seconds=0.0, error="")
            ctx.record_declaration_listing(printed=False)
            return ctx.coverage_declaration(count_only=True)
        if not settings.declaration_gate:
            # 开关关闭：逐条列方面文字（plan/71 起用剪过括号的文字；门关闭不调模型）。
            printed = []
            for entry in entries:
                pruned = _strip_declaration_brackets(entry["text"])
                if pruned:
                    printed.append((entry["index"], pruned))
            ctx.record_declaration_gate(source="off", seconds=0.0, error="")
            ctx.record_declaration_listing(printed=True, texts=dict(printed))
            return ctx.coverage_declaration(entries=printed, count_only=False)
        items: list[tuple[int, str]] = []
        for entry in entries:
            pruned = _strip_declaration_brackets(entry["text"])
            if pruned:
                items.append((entry["index"], pruned))
        if not items:
            ctx.record_declaration_gate(source="skipped", seconds=0.0, error="")
            ctx.record_declaration_listing(printed=False)
            return ctx.coverage_declaration(count_only=False)
        verdicts, meta = await confirm_declaration_items(
            self.researcher.query,
            [text for _, text in items],
            self._declaration_llm_call(),
        )
        ctx.record_declaration_gate(
            source=meta["source"], seconds=meta["seconds"], error=meta["error"]
        )
        if verdicts is None:
            ctx.record_declaration_listing(printed=False)
            return ctx.coverage_declaration(count_only=True)
        ctx.record_declaration_verdicts(items, verdicts)
        printed = [(index, text) for (index, text), ok in zip(items, verdicts) if ok]
        return ctx.coverage_declaration(entries=printed, count_only=False)

    async def _check_answer_coverage(self, report: str) -> None:
        async with get_event_bus_for(self.researcher).span(
            "report.answer_coverage",
            parent=getattr(self.researcher, "parent_query", "") or "",
        ):
            await self._check_answer_coverage_impl(report)

    async def _check_answer_coverage_impl(self, report: str) -> None:
        """plan/69：拿着方面清单逐个核对报告正文答了没有；结果只进账本，不改正文。

        账本四态：off（开关关闭或没有方面）/ skipped（报告为空或是固定拒答文案）/
        llm（核对完成）/ fallback（超时、空文本、解析失败、条数或编号对不上）。
        整次核对作废时不逐方面猜，方面保持 unknown，声明小节只追加一句总括。
        原句对不上只把该方面记 unknown，其余方面照常；模型原样摘句留存进账本
        （plan/70：answer_quote_raw，校验没过也存，不进报告、不进声明）。
        """
        cfg = self.researcher.cfg
        settings = _wm_settings(self.researcher)
        enabled = (
            settings.ledger
            and settings.plan_coverage
            and settings.answer_coverage
        )
        if not enabled:
            return  # 开关关闭：账本保持默认 off
        ctx = self.researcher.research_context
        facets = ctx.state.facets
        if not facets:
            ctx.record_answer_coverage_meta(source="off", measured=False, seconds=0.0, error="")
            return

        query = self.researcher.query
        body = _DECLARATION_RE.sub("", report or "").rstrip()
        if (
            not body
            or body == _no_source_refusal(query).strip()
            or _is_generation_failure_notice(body)
        ):
            ctx.record_answer_coverage_meta(source="skipped", measured=False, seconds=0.0, error="")
            return

        gateway = getattr(self.researcher, "gateway", None)
        use_bound_callback = isinstance(gateway, ModelGateway)
        if not use_bound_callback:
            gateway = ModelGateway(cfg, events=None)
        cost_callback = (
            None if use_bound_callback else getattr(self.researcher, "add_costs", None)
        )

        async def llm_call(
            prompt: str, purpose: str = "report.answer_coverage"
        ) -> str:
            outcome = await gateway.text(
                ModelTier.FAST,
                [{"role": "user", "content": prompt}],
                purpose=purpose,
                model=cfg.fast_llm_model,
                llm_provider=cfg.fast_llm_provider,
                temperature=0.2,
                max_tokens=_ANSWER_COVERAGE_MAX_TOKENS,
                llm_kwargs=getattr(cfg, "llm_kwargs", None),
                cost_callback=cost_callback,
            )
            if not outcome.ok:
                raise RuntimeError(outcome.error_type or outcome.reason or "llm_error")
            return str(outcome.text or "")

        statuses, meta = await check_answer_coverage_llm(
            query, [f.text for f in facets], body, llm_call
        )
        if statuses is None:
            logger.warning(
                "答案覆盖检查未完成（%.1fs）：%s", meta["seconds"], meta["error"]
            )
            ctx.record_answer_coverage_meta(
                source=meta["source"], measured=False,
                seconds=meta["seconds"], error=meta["error"],
            )
            return

        quotes = list(meta.get("quotes") or [""] * len(statuses))
        slots = list(meta.get("slots") or [[] for _ in statuses])
        uncovered = list(meta.get("uncovered_segments") or [[] for _ in statuses])
        slot_errors = list(meta.get("slot_errors") or [""] * len(statuses))
        absences = list(meta.get("report_absences") or [[] for _ in statuses])
        answers = [
            {
                "status": status,
                "quote": quotes[i] if status == "answered" else "",
                "raw": quotes[i],
                "verified_by": "l1" if status == "answered" else "",
                "slots": slots[i],
                "slots_valid": not slot_errors[i],
                "uncovered_segments": uncovered[i] if i < len(uncovered) else [],
                "report_absences": absences[i] if i < len(absences) else [],
            }
            for i, status in enumerate(statuses)
        ]
        ctx.record_facet_answers(answers)
        ctx.record_answer_coverage_meta(
            source="llm", measured=True, seconds=meta["seconds"], error="",
            retry=meta.get("retry"),
        )
        invalid_slots = sum(bool(error) for error in meta.get("slot_errors", []))
        facts = ctx.fact_counts or {}
        absence_count = sum(len(row or []) for row in absences)
        if meta.get("report_absence_source") == "fallback":
            logger.warning(
                "资料缺口抽取未完成（%.1fs）：%s",
                float(meta.get("report_absence_seconds") or 0.0),
                meta.get("report_absence_error") or "",
            )
        logger.info(
            "答案覆盖检查耗时 %.1fs：方面 %d，已答 %d，未答 %d，未能核对 %d，slot 非法 %d；"
            "事实 %s，已答 %s，未答 %s，未确认 %s，无事实方面 %s；报告明说事项 %d",
            meta["seconds"],
            len(statuses),
            sum(1 for s in statuses if s == "answered"),
            sum(1 for s in statuses if s == "missing"),
            sum(1 for s in statuses if s == "unknown"),
            invalid_slots,
            facts.get("total", "-"),
            facts.get("met", "-"),
            facts.get("unmet", "-"),
            facts.get("unknown", "-"),
            facts.get("facets_without_facts", "-"),
            absence_count,
        )

    async def write_report_conclusion(self, report_content: str) -> str:
        """
        为报告撰写结论。

        Args:
            report_content (str): 报告内容。

        Returns:
            str: 生成的结论。
        """
        events = get_event_bus_for(self.researcher)
        events.progress(
            "writing_conclusion",
            f"✍️ 正在为《{self.researcher.query}》撰写结论……",
        )

        conclusion = await write_conclusion(
            query=self.researcher.query,
            context=report_content,
            config=self.researcher.cfg,
            agent_role_prompt=self.researcher.cfg.agent_role or self.researcher.role,
            cost_callback=self.researcher.add_costs,
            websocket=self.researcher.websocket,
            prompt_family=self.researcher.prompt_family,
            **self.researcher.kwargs
        )

        events.progress(
            "conclusion_written",
            f"📝 已完成《{self.researcher.query}》的结论撰写",
        )

        return conclusion

    async def write_introduction(self):
        """撰写报告的引言部分。"""
        events = get_event_bus_for(self.researcher)
        events.progress(
            "writing_introduction",
            f"✍️ 正在为《{self.researcher.query}》撰写引言……",
        )

        introduction = await write_report_introduction(
            query=self.researcher.query,
            context=self.researcher.context,
            agent_role_prompt=self.researcher.cfg.agent_role or self.researcher.role,
            config=self.researcher.cfg,
            websocket=self.researcher.websocket,
            cost_callback=self.researcher.add_costs,
            prompt_family=self.researcher.prompt_family,
            **self.researcher.kwargs
        )

        events.progress(
            "introduction_written",
            f"📝 已完成《{self.researcher.query}》的引言撰写",
        )

        return introduction

    async def get_subtopics(self):
        """获取研究的子主题。"""
        events = get_event_bus_for(self.researcher)
        events.progress(
            "generating_subtopics",
            f"🌳 正在为《{self.researcher.query}》生成子主题……",
        )

        subtopics = await construct_subtopics(
            task=self.researcher.query,
            data=self.researcher.context,
            config=self.researcher.cfg,
            subtopics=self.researcher.subtopics,
            prompt_family=self.researcher.prompt_family,
            **self.researcher.kwargs
        )

        events.progress(
            "subtopics_generated",
            f"📊 已完成《{self.researcher.query}》的子主题生成",
        )

        return subtopics

    async def get_draft_section_titles(self, current_subtopic: str):
        """为报告生成草稿章节标题。"""
        events = get_event_bus_for(self.researcher)
        events.progress(
            "generating_draft_sections",
            f"📑 正在为《{self.researcher.query}》生成草稿章节标题……",
        )

        draft_section_titles = await generate_draft_section_titles(
            query=self.researcher.query,
            current_subtopic=current_subtopic,
            context=self.researcher.context,
            role=self.researcher.cfg.agent_role or self.researcher.role,
            websocket=self.researcher.websocket,
            config=self.researcher.cfg,
            cost_callback=self.researcher.add_costs,
            prompt_family=self.researcher.prompt_family,
            **self.researcher.kwargs
        )

        events.progress(
            "draft_sections_generated",
            f"🗂️ 已完成《{self.researcher.query}》的草稿章节标题生成",
        )

        return draft_section_titles
