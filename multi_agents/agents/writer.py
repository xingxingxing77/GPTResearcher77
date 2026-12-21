from datetime import datetime
import json as stdlib_json
import re

import json5 as json
from .utils.views import emit_progress
from .utils.llms import call_model
from gpt_researcher.events import EventKind, get_event_bus


class WritingFailed(RuntimeError):
    """撰写终稿的模型调用失败。"""

    def __init__(self, reason: str, section_count: int = 0):
        self.reason = str(reason or "model_failed")
        self.section_count = int(section_count or 0)
        super().__init__(f"撰写终稿失败：{self.reason}")
from .utils.fact_issues import (
    is_critical_issue,
    section_revisions_enabled,
    structured_fact_check_enabled,
)

sample_json = """
{
  "table_of_contents": "基于研究标题和子标题、使用 Markdown 语法（用 '-'）生成的目录",
  "introduction": "用 Markdown 语法撰写、包含相关来源超链接引用的深入引言",
  "conclusion": "基于全部研究数据、用 Markdown 语法撰写并包含相关来源超链接引用的结论",
  "sources": ["- 标题, 年份, 作者 [source url](source)"]
}
"""

section_revisions_json = """
{
  "table_of_contents": "目录",
  "introduction": "修订后的引言",
  "conclusion": "修订后的结论",
  "sources": ["- 标题, 年份, 作者 [source url](source)"],
  "section_revisions": {"<章节标题>": "<该章节修订后的完整正文>"}
}
"""


def _normalize_title(value) -> str:
    return re.sub(r"\s+", "", str(value or "").strip()).casefold()


def _match_section_key(research_data: dict, title: str):
    """按 全等 → 去空格相等 → 大小写不敏感包含 匹配章节标题。"""
    if title in research_data:
        return title
    target = _normalize_title(title)
    if not target:
        return None
    for key in research_data:
        if _normalize_title(key) == target:
            return key
    for key in research_data:
        normalized_key = _normalize_title(key)
        if normalized_key and (target in normalized_key or normalized_key in target):
            return key
    return None


def apply_section_revisions(
    research_data: dict,
    section_revisions,
    critical_issues=None,
):
    """合并章节补丁：只改被点名章节；越界/未点名/字数超 ±50%/资料未提供替换丢弃。

    返回 (new_research_data, applied, dropped)，不修改输入字典、不抛错。
    """
    data = dict(research_data or {})
    revisions = section_revisions if isinstance(section_revisions, dict) else {}
    applied: list[dict] = []
    dropped: list[dict] = []
    if not revisions:
        return data, applied, dropped

    allowed_keys: set[str] = set()
    if critical_issues is not None:
        for issue in critical_issues or []:
            if not isinstance(issue, dict):
                continue
            location = str(issue.get("location") or "").strip()
            if location.startswith("section:"):
                title = location.split(":", 1)[1].strip()
                key = _match_section_key(data, title)
                if key is not None:
                    allowed_keys.add(key)

    for raw_title, raw_content in revisions.items():
        title = str(raw_title or "").strip()
        if not isinstance(raw_content, str) or not raw_content.strip():
            dropped.append({"title": title, "reason": "invalid_patch"})
            continue
        key = _match_section_key(data, title)
        if key is None:
            dropped.append({"title": title, "reason": "unknown_section"})
            continue
        if critical_issues is not None and key not in allowed_keys:
            dropped.append(
                {"title": title, "section": key, "reason": "not_targeted"}
            )
            continue
        old = str(data.get(key) or "")
        new = raw_content.strip()
        old_len, new_len = len(old), len(new)
        if old_len > 0 and (
            new_len < 0.5 * old_len or new_len > 1.5 * old_len
        ):
            dropped.append(
                {
                    "title": title,
                    "section": key,
                    "reason": "length_change",
                    "old_chars": old_len,
                    "new_chars": new_len,
                }
            )
            continue
        if "资料未提供" in new and "资料未提供" not in old:
            dropped.append(
                {"title": title, "section": key, "reason": "not_provided_text"}
            )
            continue
        if new == old.strip():
            dropped.append({"title": title, "section": key, "reason": "no_change"})
            continue
        data[key] = new
        applied.append(
            {
                "location": f"section:{key}",
                "section": key,
                "title": title,
                "old_chars": old_len,
                "new_chars": new_len,
            }
        )
    return data, applied, dropped


class WriterAgent:
    def __init__(self, websocket=None, stream_output=None, headers=None):
        self.websocket = websocket
        self.stream_output = stream_output
        self.headers = headers

    def get_headers(self, research_state: dict):
        return {
            "title": research_state.get("title"),
            "date": "日期",
            "introduction": "引言",
            "table_of_contents": "目录",
            "conclusion": "结论",
            "references": "参考文献",
        }

    @staticmethod
    def _structured_critical_issues(research_state: dict) -> list[dict]:
        if not structured_fact_check_enabled() or not section_revisions_enabled():
            return []
        if research_state.get("fact_check_mode") != "structured":
            return []
        issues = research_state.get("fact_check_issues") or []
        return [
            item
            for item in issues
            if isinstance(item, dict) and is_critical_issue(item)
        ]

    def _structured_revision_prompt(
        self, research_state: dict, issues: list[dict]
    ) -> list:
        task = research_state.get("task") or {}
        follow_guidelines = task.get("follow_guidelines")
        guidelines = task.get("guidelines")
        current = {
            "table_of_contents": research_state.get("table_of_contents", ""),
            "introduction": research_state.get("introduction", ""),
            "conclusion": research_state.get("conclusion", ""),
            "sources": research_state.get("sources", []),
        }
        return [
            {
                "role": "system",
                "content": "你是一名研究报告撰写者。你的唯一目标是根据研究数据与事实核查问题清单修订报告草稿，并只对可定位的问题做最小必要修改。",
            },
            {
                "role": "user",
                "content": (
                    f"今天的日期是 {datetime.now().strftime('%Y年%m月%d日')}。"
                    f"查询或主题：{research_state.get('title')}\n"
                    f"研究数据：{research_state.get('research_data')}\n"
                    f"当前报告布局：{stdlib_json.dumps(current, ensure_ascii=False)}\n"
                    f"事实核查问题清单：{stdlib_json.dumps(issues, ensure_ascii=False)}\n\n"
                    "修订要求：\n"
                    "1. 只修改问题清单点名 location 的内容；未被点名的章节和段落必须原样保留，不得改写；\n"
                    "2. section_revisions 是 JSON 对象，键为需要修改的章节标题（与章节数据中的标题一致），值为该章节修订后的完整正文；不需要改的章节不要出现在 section_revisions；\n"
                    "3. 被点名 introduction/conclusion 的问题通过返回新的 introduction/conclusion 修订；未被点名则保持原文；\n"
                    "4. 不得把正文替换成“资料未提供”来回避问题；保留原有引用来源的含义与链接。\n"
                    f"{f'你必须遵循以下写作要求：{guidelines}' if follow_guidelines else ''}\n"
                    "你必须只返回以下格式的 JSON（不要带 json markdown 代码块）：\n"
                    f"{section_revisions_json}\n"
                ),
            },
        ]

    async def write_sections(self, research_state: dict):
        query = research_state.get("title")
        data = research_state.get("research_data")
        task = research_state.get("task") or {}

        structured_issues = self._structured_critical_issues(research_state)
        if structured_issues:
            prompt = self._structured_revision_prompt(
                research_state, structured_issues
            )
        else:
            follow_guidelines = task.get("follow_guidelines")
            guidelines = task.get("guidelines")
            fact_notes = research_state.get("fact_check_notes")
            fact_notes_str = (
                f"事实核查意见：{fact_notes}。你必须修订引言和结论，以回应这些问题。\n"
                if fact_notes
                else ""
            )
            prompt = [
                {
                    "role": "system",
                    "content": "你是一名研究报告撰写者。你的唯一目标是根据研究发现和信息，"
                    "撰写结构良好、内容优质的研究报告。\n ",
                },
                {
                    "role": "user",
                    "content": f"今天的日期是 {datetime.now().strftime('%Y年%m月%d日')}。"
                    f"查询或主题：{query}\n"
                    f"研究数据：{str(data)}\n"
                    f"{fact_notes_str}"
                    f"你的任务是根据提供的研究数据，为研究报告撰写一份深入、优质、详细的"
                    f"引言和结论。"
                    f"结果中不要包含标题。\n"
                    f"你必须在引言和结论中包含所有相关来源，并使用 markdown 超链接——"
                    f"例如：'这是一段示例文本。([url website](url))'\n\n"
                    f"{f'你必须遵循以下写作要求：{guidelines}' if follow_guidelines else ''}\n"
                    f"你必须只返回以下格式的 JSON（不要带 json markdown 代码块）：\n"
                    f"{sample_json}\n\n",
                },
            ]

        outcome = await call_model(
            prompt,
            task.get("model"),
            response_format="json",
            purpose="ma.write_final",
        )
        if not outcome.ok or not isinstance(outcome.data, dict):
            raise WritingFailed(
                outcome.reason or outcome.error_type or "invalid",
                len(research_state.get("research_data") or {}),
            )
        return outcome.data

    async def revise_headers(self, task: dict, headers: dict):
        prompt = [
            {
                "role": "system",
                "content": """你是一名研究报告撰写者。
你的唯一目标是根据给定写作要求修订标题数据。""",
            },
            {
                "role": "user",
                "content": f"""你的任务是根据给定写作要求修订提供的标题 JSON。
你需要遵循写作要求，但值应为简单字符串，忽略所有 markdown 语法。
你必须只返回与标题数据相同格式的 JSON。
写作要求：{task.get("guidelines")}\n
标题数据：{headers}\n
""",
            },
        ]

        outcome = await call_model(
            prompt,
            task.get("model"),
            response_format="json",
            purpose="ma.revise_headers",
        )
        if not outcome.ok or not isinstance(outcome.data, dict):
            get_event_bus().emit(
                EventKind.WARNING,
                "rewriting_layout",
                "修订标题未完成，保留原标题",
                data={"agent": "WRITER"},
            )
            return {"headers": headers}
        return {"headers": outcome.data}

    async def run(self, research_state: dict):
        emit_progress(
            "writing_report",
            "正在基于研究数据撰写最终研究报告……",
            "WRITER",
        )

        structured_issues = self._structured_critical_issues(research_state)
        research_layout_content = await self.write_sections(research_state)
        if not isinstance(research_layout_content, dict):
            research_layout_content = {}
        layout = dict(research_layout_content)
        section_revisions = layout.pop("section_revisions", None) if structured_issues else None

        if research_state.get("task", {}).get("verbose"):
            research_layout_content_str = json.dumps(
                research_layout_content, indent=2
            )
            emit_progress(
                "research_layout_content",
                research_layout_content_str,
                "WRITER",
            )

        headers = self.get_headers(research_state)
        if research_state.get("task", {}).get("follow_guidelines"):
            emit_progress(
                "rewriting_layout",
                "正在根据写作要求调整报告结构……",
                "WRITER",
            )
            headers = await self.revise_headers(
                task=research_state.get("task"), headers=headers
            )
            headers = headers.get("headers")

        update = {**layout, "headers": headers}
        if structured_issues:
            new_data, applied_sections, dropped = apply_section_revisions(
                research_state.get("research_data") or {},
                section_revisions,
                structured_issues,
            )
            applied: list[dict] = []
            old_intro = str(research_state.get("introduction") or "")
            new_intro = layout.get("introduction")
            if isinstance(new_intro, str) and new_intro != old_intro:
                applied.append(
                    {
                        "location": "introduction",
                        "old_chars": len(old_intro),
                        "new_chars": len(new_intro),
                    }
                )
            old_conclusion = str(research_state.get("conclusion") or "")
            new_conclusion = layout.get("conclusion")
            if isinstance(new_conclusion, str) and new_conclusion != old_conclusion:
                applied.append(
                    {
                        "location": "conclusion",
                        "old_chars": len(old_conclusion),
                        "new_chars": len(new_conclusion),
                    }
                )
            applied.extend(applied_sections)
            update["research_data"] = new_data
            update["section_revision_applied"] = applied
            update["section_revision_dropped"] = dropped
        return update
