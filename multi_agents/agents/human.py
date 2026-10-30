import json

from .plan_review import is_no_feedback


class HumanAgent:
    def __init__(self, websocket=None, stream_output=None, headers=None):
        self.websocket = websocket
        self.stream_output = stream_output
        self.headers = headers or {}

    async def review_plan(self, research_state: dict):
        print(f"人工反馈 WebSocket：{self.websocket}")
        print(f"人工反馈 stream_output：{self.stream_output}")
        task = research_state.get("task")
        layout = research_state.get("sections")

        user_feedback = None

        if task.get("include_human_feedback"):
            # 若提供了 websocket（例如来自 Web 应用），则把响应流式发送给用户
            if self.websocket and self.stream_output:
                try:
                    await self.stream_output(
                        "human_feedback",
                        "request",
                        f"对这份研究主题计划有什么反馈吗？{layout}。如果没有，请回复“无”。",
                        self.websocket,
                    )
                    # 因为 websocket 在 websocket_manager 中被包裹在 CustomLogsHandler 内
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
            # 否则在控制台提示用户输入反馈
            else:
                user_feedback = input(
                    f"对这份计划有什么反馈吗？{layout}。如果没有，请回复“无”。\n>> "
                )

        if user_feedback and is_no_feedback(user_feedback):
            user_feedback = None

        plan_revision_count = research_state.get("plan_revision_count", 0)
        if user_feedback:
            plan_revision_count += 1

        print(f"返回前的人工反馈：{user_feedback}")

        return {
            "human_feedback": user_feedback,
            "plan_revision_count": plan_revision_count,
        }
