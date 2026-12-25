from datetime import datetime
from typing import Any, Dict, Optional, List

from multi_agents.agents.utils.views import print_agent_output
from multi_agents.agents.utils.llms import call_model


class EditorAgent:
    """负责规划研究大纲的智能体。"""

    def __init__(self, websocket=None, stream_output=None, tone=None, headers=None):
        self.websocket = websocket
        self.stream_output = stream_output
        self.tone = tone
        self.headers = headers or {}

    async def plan_research(self, research_state: Dict[str, Any]) -> Dict[str, Any]:
        initial_research = research_state.get("initial_research")
        task = research_state.get("task")
        include_human_feedback = task.get("include_human_feedback")
        human_feedback = research_state.get("human_feedback")
        max_sections = task.get("max_sections")

        prompt = self._create_planning_prompt(
            initial_research, include_human_feedback, human_feedback, max_sections
        )

        print_agent_output(
            "正在基于初步研究规划报告大纲……", agent="EDITOR"
        )
        plan = await call_model(
            prompt=prompt,
            model=task.get("model"),
            response_format="json",
        )

        return {
            "title": plan.get("title"),
            "date": plan.get("date"),
            "sections": plan.get("sections"),
        }

    def _create_planning_prompt(
        self,
        initial_research: str,
        include_human_feedback: bool,
        human_feedback: Optional[str],
        max_sections: int,
    ) -> List[Dict[str, str]]:
        return [
            {
                "role": "system",
                "content": "你是一名研究编辑。你的目标是全程监督研究项目，从启动到完成。你的主要任务是"
                "根据初步研究摘要规划文章章节结构。\n ",
            },
            {
                "role": "user",
                "content": self._format_planning_instructions(
                    initial_research, include_human_feedback, human_feedback, max_sections
                ),
            },
        ]

    def _format_planning_instructions(
        self,
        initial_research: str,
        include_human_feedback: bool,
        human_feedback: Optional[str],
        max_sections: int,
    ) -> str:
        today = datetime.now().strftime("%d/%m/%Y")
        feedback_instruction = (
            f"人工反馈：{human_feedback}。你必须根据人工反馈规划章节。"
            if include_human_feedback and human_feedback and human_feedback != "no"
            else ""
        )

        return f"""今天的日期是 {today}
研究摘要报告：'{initial_research}'
{feedback_instruction}

你的任务是根据以上研究摘要报告，为研究项目生成章节标题大纲。
最多生成 {max_sections} 个章节标题。
你必须只关注相关的子标题研究主题，不要包含引言、结论和参考文献。
你必须只返回一个 JSON，包含字段 'title'（str）和
'sections'（最多 {max_sections} 个章节标题），结构如下：
'{{"title": "研究标题字符串", "date": "今天的日期",
"sections": ["章节标题 1", "章节标题 2", "章节标题 3"]}}'。"""
