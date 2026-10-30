from .utils.views import print_agent_output
from .utils.llms import call_model

class FactCheckerAgent:
    def __init__(self, websocket=None, stream_output=None, headers=None):
        self.websocket = websocket
        self.stream_output = stream_output
        self.headers = headers or {}

    async def check_facts(self, research_state: dict):
        task = research_state.get("task")
        
        # 为事实核查器组装草稿文本
        intro = research_state.get("introduction", "")
        conclusion = research_state.get("conclusion", "")
        data = research_state.get("research_data", [])
        
        draft = f"引言：\n{intro}\n\n章节数据：\n{data}\n\n结论：\n{conclusion}"

        prompt = [
            {
                "role": "system",
                "content": "你是一名严谨的事实核查智能体。你的目标是审阅研究报告草稿，依据提供的研究上下文识别潜在的事实错误、幻觉或前后不一致，并判断是否需要退回给撰写者修订。",
            },
            {
                "role": "user",
                "content": f"请核查以下草稿的事实准确性：\n\n{draft}\n\n如果发现关键错误，请列出这些问题，以便撰写者修订草稿。如果草稿事实无误，请只返回字符串 'None'。如果通过核查，不要返回其他任何文本。"
            }
        ]

        response = await call_model(prompt, model=task.get("model"))
        return response

    async def run(self, research_state: dict):
        if self.websocket and self.stream_output:
            await self.stream_output(
                "logs",
                "fact_checking",
                f"正在核查汇总草稿中的事实……",
                self.websocket,
            )
        else:
            print_agent_output(f"正在核查汇总草稿中的事实……", agent="FACT_CHECKER")

        review = await self.check_facts(research_state)

        from .utils.none_sentinels import is_none_accept_response

        if is_none_accept_response(review):
            review = None
            if self.websocket and self.stream_output:
                await self.stream_output("logs", "fact_checking", "草稿已通过事实核查。", self.websocket)
            else:
                print_agent_output("草稿已通过事实核查。", agent="FACT_CHECKER")
        else:
            if self.websocket and self.stream_output:
                await self.stream_output("logs", "fact_checking", f"事实核查发现问题：{review}……", self.websocket)
            else:
                print_agent_output(f"事实核查发现问题：{review}……", agent="FACT_CHECKER")

        out = {"fact_check_notes": review}
        if review is not None:
            out["fact_check_revision_count"] = research_state.get(
                "fact_check_revision_count", 0
            ) + 1
        return out
