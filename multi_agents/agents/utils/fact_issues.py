"""plan/101：多智能体事实核查问题结构、解析与跨轮比对（纯函数，零 I/O）。

输入只有报告草稿的核查结果文本与问题清单；不含年份、指标、实体或题型词表。
"""

from __future__ import annotations

import os
import re
from typing import Any

import json_repair

from .none_sentinels import is_none_accept_response

SEVERITY_CRITICAL = "critical"
SEVERITY_MINOR = "minor"
SEVERITY_NOISE = "noise"
SEVERITIES = (SEVERITY_CRITICAL, SEVERITY_MINOR, SEVERITY_NOISE)

STRUCTURED_FACT_CHECK_ENV = "MULTI_AGENTS_STRUCTURED_FACT_CHECK"
SECTION_REVISIONS_ENV = "MULTI_AGENTS_FACT_SECTION_REVISIONS"

_FALSE_VALUES = {"0", "false", "no", "off", "disable", "disabled"}


def _env_enabled(name: str) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return True
    return raw.strip().lower() not in _FALSE_VALUES


def structured_fact_check_enabled() -> bool:
    """回滚开关：结构化事实核查默认开启；设 false 退回旧文本核查/写作路径。"""
    return _env_enabled(STRUCTURED_FACT_CHECK_ENV)


def section_revisions_enabled() -> bool:
    """回滚开关：章节补丁修订默认开启；设 false 退回旧写作输出。"""
    return _env_enabled(SECTION_REVISIONS_ENV)


def normalize_severity(value: Any) -> str:
    """把模型给的严重度归一为 critical/minor/noise；未知值按 critical 保守处理。"""
    text = str(value or "").strip().lower()
    if text in {"critical", "high", "blocker", "severe", "high_severity"}:
        return SEVERITY_CRITICAL
    if text in {"minor", "low", "medium", "warning"}:
        return SEVERITY_MINOR
    if text in {"noise", "info", "none", "ignore"}:
        return SEVERITY_NOISE
    return SEVERITY_CRITICAL


def normalize_location(value: Any) -> str:
    raw = str(value or "").strip()
    lowered = raw.lower()
    if lowered in {"intro", "introduction", "引言"}:
        return "introduction"
    if lowered in {"conclusion", "结论"}:
        return "conclusion"
    if lowered.startswith("section:"):
        title = raw.split(":", 1)[1].strip()
        return f"section:{title}" if title else "section:<unknown>"
    if raw.startswith("章节:"):
        title = raw.split(":", 1)[1].strip()
        return f"section:{title}" if title else "section:<unknown>"
    return raw or "section:<unknown>"


def normalize_claim(claim: Any) -> str:
    text = str(claim or "").strip().lower()
    text = re.sub(r"\d+(?:\.\d+)?", "<num>", text)
    text = re.sub(r"[^\w\u4e00-\u9fff]+", "", text)
    return text[:80]


def issue_key(issue: dict[str, Any]) -> str:
    """问题指纹：位置规范 + 主张规范（去标点、数字占位、截断 80 字符）。"""
    if not isinstance(issue, dict):
        return "|"
    location = re.sub(r"\s+", "", str(issue.get("location") or "").strip().lower())
    return f"{location}|{normalize_claim(issue.get('claim'))}"


def is_critical_issue(issue: dict[str, Any]) -> bool:
    return isinstance(issue, dict) and issue.get("severity") == SEVERITY_CRITICAL


def _load_json_payload(text: str) -> Any:
    payload = json_repair.loads(text)
    if isinstance(payload, (dict, list)):
        return payload
    return None


def parse_fact_check_response(response: Any) -> tuple[list[dict[str, Any]], str, bool]:
    """解析结构化事实核查输出。

    返回 (issues, summary, parsed_ok)。parsed_ok=False 表示无法按结构解析，
    调用方应回退旧文本逻辑并打标记。接受哨兵 ``None`` 视为没有问题。
    """
    if response is None:
        return [], "", False
    if isinstance(response, str):
        text = response.strip()
        if not text:
            return [], "", False
        if is_none_accept_response(text):
            return [], "", True
        payload: Any = None
        try:
            payload = _load_json_payload(text)
        except Exception:
            payload = None
        if payload is None:
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S | re.I).strip()
            try:
                payload = _load_json_payload(cleaned)
            except Exception:
                payload = None
        if payload is None:
            match = re.search(r"\{[\s\S]*\}|\[[\s\S]*\]", text)
            if match:
                try:
                    payload = _load_json_payload(match.group(0))
                except Exception:
                    payload = None
        if payload is None:
            return [], "", False
    elif isinstance(response, (dict, list)):
        payload = response
    else:
        return [], "", False

    if isinstance(payload, dict):
        raw_issues = payload.get("issues")
        if raw_issues is None:
            raw_issues = payload.get("problems", [])
        summary = str(payload.get("summary") or "").strip()
    elif isinstance(payload, list):
        raw_issues = payload
        summary = ""
    else:
        return [], "", False

    if raw_issues is None:
        raw_issues = []
    if not isinstance(raw_issues, list):
        return [], "", False

    issues: list[dict[str, Any]] = []
    for raw in raw_issues:
        if not isinstance(raw, dict):
            return [], "", False
        claim_raw = str(
            raw.get("claim") or raw.get("issue") or raw.get("message") or ""
        ).strip()
        location_raw = str(raw.get("location") or raw.get("loc") or "").strip()
        if not claim_raw:
            return [], "", False
        if not location_raw:
            location_raw = "section:<unknown>"
        issue = {
            "location": normalize_location(location_raw),
            "claim": claim_raw,
            "evidence": str(raw.get("evidence") or raw.get("basis") or "").strip(),
            "severity": normalize_severity(raw.get("severity")),
            "fix_instruction": str(
                raw.get("fix_instruction")
                or raw.get("fix")
                or raw.get("suggestion")
                or ""
            ).strip(),
        }
        issue["key"] = issue_key(issue)
        issues.append(issue)
    return issues, summary, True


def format_issue_notes(
    issues: list[dict[str, Any]], summary: str = ""
) -> str | None:
    """把问题清单整理成可打印文本；没有问题时返回 None。"""
    lines: list[str] = []
    if summary:
        lines.append(summary)
    for index, issue in enumerate(issues or [], 1):
        if not isinstance(issue, dict):
            continue
        location = str(issue.get("location") or "")
        claim = str(issue.get("claim") or "")
        severity = str(issue.get("severity") or "")
        instruction = str(issue.get("fix_instruction") or "")
        line = f"{index}. [{severity}] {location}: {claim}"
        if instruction:
            line += f"；建议：{instruction}"
        lines.append(line)
    text = "\n".join(lines).strip()
    return text or None


def classify_fact_issues(
    current_issues: list[dict[str, Any]],
    previous_issues: list[dict[str, Any]] | None = None,
    unresolved_issues: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """按跨轮问题指纹区分仍需修订的问题与结构性未解决问题。

    返回 (active_critical, new_unresolved, merged_unresolved)：
    - 当前 critical 与上一轮 critical 同指纹，或已记为未解决 → 未解决（不再算活跃）；
    - 剩余 critical → 仍需修订；
    - 连续两轮同一问题由调用方通过 previous_issues 提供上一轮清单实现。
    """
    previous = [item for item in (previous_issues or []) if isinstance(item, dict)]
    unresolved = [item for item in (unresolved_issues or []) if isinstance(item, dict)]
    unresolved_keys = {issue_key(item) for item in unresolved if issue_key(item)}
    previous_critical_keys = {
        issue_key(item) for item in previous if is_critical_issue(item)
    }
    active: list[dict[str, Any]] = []
    new_unresolved: list[dict[str, Any]] = []
    seen_unresolved = set(unresolved_keys)
    for issue in current_issues or []:
        if not isinstance(issue, dict) or not is_critical_issue(issue):
            continue
        key = issue_key(issue)
        if key in previous_critical_keys or key in unresolved_keys:
            if key not in seen_unresolved:
                new_unresolved.append(issue)
                seen_unresolved.add(key)
            continue
        active.append(issue)
    return active, new_unresolved, unresolved + new_unresolved
