import json

from .utils.views import emit_progress
from .utils.llms import call_model
from .utils.fact_issues import (
    classify_fact_issues,
    format_issue_notes,
    parse_fact_check_response,
    structured_fact_check_enabled,
)
from .utils.none_sentinels import is_none_accept_response


FACT_CHECK_RULES = """1. 只依据草稿中已经出现的内容判断，不引入草稿外的知识、不假设未提供资料；
2. location 只能写 introduction、conclusion 或 section:<章节数据里实际存在的章节标题>，不得编造标题；
3. severity 只取 critical / minor / noise：只有事实错误、前后矛盾、引用编号或来源错配、无依据断言才标 critical，措辞风格或素材本身的资料缺口说明不算 critical；
4. 上一轮已提出的问题若仍存在，请保留同一 location 和 claim 表述；已解决不要重复提，不要换同义措辞重复同一问题。"""

STRUCTURED_SAMPLE = """{
  "issues": [
    {
      "location": "section:<章节标题> 或 introduction 或 conclusion",
      "claim": "指出的具体事实问题",
      "evidence": "草稿中对应的依据或矛盾点",
      "severity": "critical | minor | noise",
      "fix_instruction": "希望写作如何修改"
    }
  ],
  "summary": "本次核查的一句话摘要"
}"""


class FactCheckerAgent:
    def __init__(self, websocket=None, stream_output=None, headers=None):
        self.websocket = websocket
        self.stream_output = stream_output
        self.headers = headers or {}
        self._last_call_failed = False

    @staticmethod
    def _draft_text(research_state: dict) -> str:
        intro = research_state.get("introduction", "")
        conclusion = research_state.get("conclusion", "")
        data = research_state.get("research_data", {})
        return f"引言：\n{intro}\n\n章节数据：\n{data}\n\n结论：\n{conclusion}"

    def _legacy_prompt(self, research_state: dict) -> list:
        draft = self._draft_text(research_state)
        return [
            {
                "role": "system",
                "content": "你是一名严谨的事实核查智能体。你的目标是审阅研究报告草稿，依据提供的研究上下文识别潜在的事实错误、幻觉或前后不一致，并判断是否需要退回给撰写者修订。",
            },
            {
                "role": "user",
                "content": f"请核查以下草稿的事实准确性：\n\n{draft}\n\n如果发现关键错误，请列出这些问题，以便撰写者修订草稿。如果草稿事实无误，请只返回字符串 'None'。如果通过核查，不要返回其他任何文本。",
            },
        ]

    def _structured_prompt(
        self, research_state: dict, previous_issues: list | None = None
    ) -> list:
        draft = self._draft_text(research_state)
        previous = [item for item in (previous_issues or []) if isinstance(item, dict)]
        previous_text = json.dumps(previous, ensure_ascii=False) if previous else "无"
        return [
            {
                "role": "system",
                "content": "你是一名严谨的事实核查智能体。你的目标是审阅研究报告草稿，识别潜在的事实错误、幻觉或前后不一致，并按结构化清单输出可定位、可修订的问题。",
            },
            {
                "role": "user",
                "content": (
                    f"请核查以下报告草稿的事实准确性：\n\n{draft}\n\n"
                    f"上一轮问题清单（用于保持问题指认一致）：\n{previous_text}\n\n"
                    f"核查规则（必须全部遵守）：\n{FACT_CHECK_RULES}\n\n"
                    "只返回一个 JSON 对象，不要输出解释或 markdown 代码块：\n"
                    f"{STRUCTURED_SAMPLE}\n"
                    '没有问题时返回 {"issues": [], "summary": "草稿事实无误"}。'
                ),
            },
        ]

    async def check_facts(
        self,
        research_state: dict,
        previous_issues: list | None = None,
    ):
        task = research_state.get("task") or {}
        if not structured_fact_check_enabled():
            prompt = self._legacy_prompt(research_state)
        else:
            prompt = self._structured_prompt(research_state, previous_issues)
        self._last_call_failed = False
        outcome = await call_model(
            prompt, model=task.get("model"), purpose="ma.fact_check"
        )
        if not outcome.ok:
            self._last_call_failed = True
            return None
        return outcome.text

    async def _stream_log(self, content: str, output: str) -> None:
        emit_progress(content, output, "FACT_CHECKER")

    async def _run_legacy(self, research_state: dict) -> dict:
        review = await self.check_facts(research_state)
        if self._last_call_failed:
            await self._stream_log("fact_checking", "事实核查未完成，按原稿继续")
            return {
                "fact_check_mode": "legacy",
                "fact_check_notes": None,
                "fact_check_summary": "check_failed",
            }
        if is_none_accept_response(review):
            review = None
            await self._stream_log("fact_checking", "草稿已通过事实核查。")
        else:
            await self._stream_log(
                "fact_checking", f"事实核查发现问题：{review}……"
            )
        out = {"fact_check_mode": "legacy", "fact_check_notes": review}
        if review is not None:
            out["fact_check_revision_count"] = (
                int(research_state.get("fact_check_revision_count") or 0) + 1
            )
        return out

    def _legacy_fallback_output(self, research_state: dict, review) -> dict:
        review_text = None
        if review is not None and not is_none_accept_response(str(review)):
            review_text = str(review)
        out = {
            "fact_check_mode": "legacy_fallback",
            "fact_check_notes": review_text,
            "fact_check_summary": "structured_parse_failed",
            "fact_check_issues": [],
            "previous_fact_check_issues": [],
            "unresolved_fact_issues": list(
                research_state.get("unresolved_fact_issues") or []
            ),
        }
        if review_text is not None:
            out["fact_check_revision_count"] = (
                int(research_state.get("fact_check_revision_count") or 0) + 1
            )
        return out

    async def run(self, research_state: dict):
        await self._stream_log("fact_checking", "正在核查汇总草稿中的事实……")

        if not structured_fact_check_enabled():
            return await self._run_legacy(research_state)

        previous_issues = [
            item
            for item in (research_state.get("fact_check_issues") or [])
            if isinstance(item, dict)
        ]
        review = await self.check_facts(research_state, previous_issues=previous_issues)
        if self._last_call_failed:
            out = {
                "fact_check_mode": "structured",
                "fact_check_notes": None,
                "fact_check_issues": [],
                "previous_fact_check_issues": previous_issues,
                "unresolved_fact_issues": list(
                    research_state.get("unresolved_fact_issues") or []
                ),
                "fact_check_summary": "check_failed",
            }
            await self._stream_log("fact_checking", "事实核查未完成，按原稿继续")
            return out
        issues, summary, parsed = parse_fact_check_response(review)
        if not parsed:
            out = self._legacy_fallback_output(research_state, review)
            await self._stream_log(
                "fact_checking", "事实核查结构化解析失败，回退旧文本逻辑。"
            )
            if out.get("fact_check_notes"):
                await self._stream_log(
                    "fact_checking",
                    f"事实核查发现问题：{out['fact_check_notes']}……",
                )
            else:
                await self._stream_log("fact_checking", "草稿已通过事实核查。")
            return out

        active, _new_unresolved, merged_unresolved = classify_fact_issues(
            issues,
            previous_issues,
            research_state.get("unresolved_fact_issues") or [],
        )
        notes = format_issue_notes(active, summary) if active else None
        out = {
            "fact_check_mode": "structured",
            "fact_check_issues": issues,
            "previous_fact_check_issues": previous_issues,
            "unresolved_fact_issues": merged_unresolved,
            "fact_check_summary": summary,
            "fact_check_notes": notes,
        }
        if active:
            out["fact_check_revision_count"] = (
                int(research_state.get("fact_check_revision_count") or 0) + 1
            )
            await self._stream_log(
                "fact_checking", f"事实核查发现问题：{notes}……"
            )
        else:
            await self._stream_log("fact_checking", "草稿已通过事实核查。")
        return out
