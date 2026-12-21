from .utils.views import emit_progress
from .utils.llms import call_model
import json

sample_revision_notes = """
{
  "draft": "你提交审阅的修订草稿",
  "revision_notes": "你给审阅者的说明，解释你根据审阅意见对草稿所做的修订"
}
"""


class ReviserAgent:
    def __init__(self, websocket=None, stream_output=None, headers=None):
        self.websocket = websocket
        self.stream_output = stream_output
        self.headers = headers or {}

    """
    按审阅意见改写草稿：把当前 draft 与 review 一起交给 LLM，要求返回
    {"draft": 新草稿, "revision_notes": 修订说明}。
    调用方是 ReviserAgent.run（LangGraph 的 reviser 节点），下一站回到 reviewer 复审。
    它不判断是否需要修订——那是 ReviewerAgent 的职责，这里只执行修订。
    """
    async def revise_draft(self, draft_state: dict):
        """
        按审阅意见改写草稿，返回新草稿与修订说明。
        :param draft_state:
        :return:
        """
        review = draft_state.get("review")
        task = draft_state.get("task")
        draft_report = draft_state.get("draft")
        prompt = [
            {
                "role": "system",
                "content": "你是一名资深撰写者。你的目标是根据审阅者的意见修订草稿。",
            },
            {
                "role": "user",
                "content": f"""草稿：\n{draft_report}\n审阅意见：\n{review}\n\n
审阅者要求你修订以下草稿，该草稿由非专家撰写。
如果你决定采纳审阅意见，请撰写新的草稿，并确保回应他们提出的所有要点。
请保持草稿的其他方面不变。
你必须只返回以下格式的 JSON：
{sample_revision_notes}
""",
            },
        ]

        outcome = await call_model(
            prompt,
            model=task.get("model"),
            response_format="json",
            purpose="ma.revise",
        )
        return outcome.data if outcome.ok else None

    async def run(self, draft_state: dict):
        emit_progress(
            "revision_notes", "正在根据反馈重写草稿……", "REVISOR", to_frontend=False
        )
        revision = await self.revise_draft(draft_state)
        if not isinstance(revision, dict) or not revision.get("draft"):
            notes = "修订未完成：模型没有返回内容，保留原稿"
            emit_progress("revision_notes", notes, "REVISOR")
            return {
                "draft": draft_state.get("draft"),
                "revision_notes": notes,
            }

        if draft_state.get("task").get("verbose"):
            emit_progress(
                "revision_notes",
                f"修订说明：{revision.get('revision_notes')}",
                "REVISOR",
            )

        return {
            "draft": revision.get("draft"),
            "revision_notes": revision.get("revision_notes"),
        }
