from .utils.views import emit_progress
from .utils.llms import call_model

TEMPLATE = """你是一名资深研究文章审阅者。\
你的目标是审阅研究草稿，并只依据具体写作要求向修订者提供反馈。\
"""


class ReviewerAgent:
    def __init__(self, websocket=None, stream_output=None, headers=None):
        self.websocket = websocket
        self.stream_output = stream_output
        self.headers = headers or {}

    async def review_draft(self, draft_state: dict):
        """
        审阅草稿
        :param draft_state:
        :return:
        """
        task = draft_state.get("task")
        guidelines = "- ".join(guideline for guideline in task.get("guidelines"))
        revision_notes = draft_state.get("revision_notes")

        revise_prompt = f"""修订者已根据你之前的审阅意见完成修订，反馈如下：
{revision_notes}\n
由于修订者已根据你之前的反馈完成修订，请只在存在关键问题时提供额外反馈。
如果你认为草稿已经足够好，或只需要非关键修订，请返回 None。
"""

        review_prompt = f"""你的任务是依据具体写作要求审阅一份由非专家撰写的草稿。
如果草稿足够好、可以发布，请接受它；否则请附上修订说明，将其退回修订。
如果没有满足全部写作要求，请给出相应的修订说明。
如果草稿满足全部写作要求，请返回 None。
{revise_prompt if revision_notes else ""}

写作要求：{guidelines}\n草稿：{draft_state.get("draft")}\n
"""
        prompt = [
            {"role": "system", "content": TEMPLATE},
            {"role": "user", "content": review_prompt},
        ]

        outcome = await call_model(
            prompt, model=task.get("model"), purpose="ma.review"
        )
        if not outcome.ok:
            emit_progress(
                "review_feedback", "审阅未完成，保留原稿", "REVIEWER"
            )
            return None
        response = outcome.text

        if task.get("verbose"):
            emit_progress(
                "review_feedback",
                f"审阅意见：{response}……",
                "REVIEWER",
            )

        from .utils.none_sentinels import is_none_accept_response

        if is_none_accept_response(response):
            return None
        return response

    async def run(self, draft_state: dict):
        task = draft_state.get("task")
        guidelines = task.get("guidelines")
        to_follow_guidelines = task.get("follow_guidelines")
        review = None
        if to_follow_guidelines:
            emit_progress(
                "review_feedback", "正在审阅草稿……", "REVIEWER", to_frontend=False
            )

            if task.get("verbose"):
                emit_progress(
                    "review_feedback",
                    f"正在遵循以下写作要求：{guidelines}……",
                    "REVIEWER",
                    to_frontend=False,
                )

            review = await self.review_draft(draft_state)
        else:
            emit_progress(
                "review_feedback", "忽略写作要求……", "REVIEWER", to_frontend=False
            )
        out = {"review": review}
        if review is not None:
            out["draft_revision_count"] = draft_state.get("draft_revision_count", 0) + 1
        return out
