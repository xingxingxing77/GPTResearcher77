from datetime import datetime
import json5 as json
from .utils.views import print_agent_output
from .utils.llms import call_model

sample_json = """
{
  "table_of_contents": "基于研究标题和子标题、使用 Markdown 语法（用 '-'）生成的目录",
  "introduction": "用 Markdown 语法撰写、包含相关来源超链接引用的深入引言",
  "conclusion": "基于全部研究数据、用 Markdown 语法撰写并包含相关来源超链接引用的结论",
  "sources": ["- 标题, 年份, 作者 [source url](source)"]
}
"""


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

    async def write_sections(self, research_state: dict):
        query = research_state.get("title")
        data = research_state.get("research_data")
        task = research_state.get("task")
        follow_guidelines = task.get("follow_guidelines")
        guidelines = task.get("guidelines")

        fact_notes = research_state.get('fact_check_notes')
        fact_notes_str = f"事实核查意见：{fact_notes}。你必须修订引言和结论，以回应这些问题。\n" if fact_notes else ""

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

        response = await call_model(
            prompt,
            task.get("model"),
            response_format="json",
        )
        return response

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

        response = await call_model(
            prompt,
            task.get("model"),
            response_format="json",
        )
        return {"headers": response}

    async def run(self, research_state: dict):
        if self.websocket and self.stream_output:
            await self.stream_output(
                "logs",
                "writing_report",
                f"正在基于研究数据撰写最终研究报告……",
                self.websocket,
            )
        else:
            print_agent_output(
                f"正在基于研究数据撰写最终研究报告……",
                agent="WRITER",
            )

        research_layout_content = await self.write_sections(research_state)

        if research_state.get("task").get("verbose"):
            if self.websocket and self.stream_output:
                research_layout_content_str = json.dumps(
                    research_layout_content, indent=2
                )
                await self.stream_output(
                    "logs",
                    "research_layout_content",
                    research_layout_content_str,
                    self.websocket,
                )
            else:
                print_agent_output(research_layout_content, agent="WRITER")

        headers = self.get_headers(research_state)
        if research_state.get("task").get("follow_guidelines"):
            if self.websocket and self.stream_output:
                await self.stream_output(
                    "logs",
                    "rewriting_layout",
                    "正在根据写作要求调整报告结构……",
                    self.websocket,
                )
            else:
                print_agent_output(
                    "正在根据写作要求调整报告结构……", agent="WRITER"
                )
            headers = await self.revise_headers(
                task=research_state.get("task"), headers=headers
            )
            headers = headers.get("headers")

        return {**research_layout_content, "headers": headers}
