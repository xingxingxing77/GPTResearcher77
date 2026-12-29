import json

from .plan_review import is_no_feedback


class HumanAgent:
    def __init__(self, websocket=None, stream_output=None, headers=None):
        self.websocket = websocket
        self.stream_output = stream_output
        self.headers = headers or {}

    """
    人工审核节点：把当前章节计划发给用户，等待反馈并转成 human_feedback 状态。
    Web 链路的取消息方式很特殊——它假定传入的 self.websocket 是 CustomLogsHandler，
    于是通过 self.websocket.websocket.receive_text() 读原始连接；没有连接时退回控制台 input()。
    返回的 human_feedback 决定工作流 accept/revise，plan_revision_count 随状态累积，
    human_feedback_history 由 operator.add 逐轮追加，供 planner 记住此前全部意见。
    """
    async def review_plan(self, research_state: dict):
        print(f"人工反馈 WebSocket：{self.websocket}")
        print(f"人工反馈 stream_output：{self.stream_output}")
        task = research_state.get("task")
        layout = research_state.get("sections")
        prompt_text = (
            "对这份研究主题计划有什么反馈吗？如果没有，请回复“无”。\n"
            f"计划章节：\n{chr(10).join(f'- {s}' for s in (layout or []))}"
        )

        user_feedback = None

        if task.get("include_human_feedback"):
            if self.websocket and self.stream_output:
                try:
                    await self.stream_output(
                        "human_feedback",
                        "request",
                        prompt_text,
                        self.websocket,
                    )
                    response = await self.websocket.websocket.receive_text()
                    print(f"收到回复：{response}", flush=True)
                    response_data = json.loads(response)
                    if response_data.get("type") == "human_feedback":
                        user_feedback = response_data.get("content")
                    else:
                        print(
                            f"意外的响应类型：{response_data.get('type')}",
                            flush=True,
                        )
                except Exception as e:
                    print(f"接收人工反馈时出错：{e}", flush=True)
            else:
                user_feedback = input(f"{prompt_text}\n>> ")

        if user_feedback and is_no_feedback(user_feedback):
            user_feedback = None

        plan_revision_count = research_state.get("plan_revision_count", 0)
        if user_feedback:
            plan_revision_count += 1

        print(f"返回前的人工反馈：{user_feedback}")

        return {
            "human_feedback": user_feedback,
            "human_feedback_history": [user_feedback] if user_feedback else [],
            "plan_revision_count": plan_revision_count,
        }
