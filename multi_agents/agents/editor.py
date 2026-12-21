from datetime import datetime
import asyncio
from typing import Any, Dict, List

from langgraph.graph import StateGraph, END

from .utils.views import emit_progress
from .utils.llms import call_model
from gpt_researcher.utils.workers import gather_limited


def _max_parallel_sections() -> int:
    from gpt_researcher.config import Config

    try:
        value = getattr(Config(), "max_parallel_sections", 4)
    except Exception:  # noqa: BLE001
        value = 4
    return 4 if value is None else int(value)


class PlanningFailed(RuntimeError):
    """规划章节的模型调用失败。"""

    def __init__(self, reason: str):
        self.reason = str(reason or "model_failed")
        super().__init__(f"规划章节失败：{self.reason}")
from ..memory.draft import DraftState
from .draft_review import route_draft_review
from . import ResearchAgent, ReviewerAgent, ReviserAgent


class EditorAgent:
    """负责编辑与管理代码的智能体。"""

    def __init__(self, websocket=None, stream_output=None, tone=None, headers=None):
        self.websocket = websocket
        self.stream_output = stream_output
        self.tone = tone
        self.headers = headers or {}

    async def plan_research(self, research_state: Dict[str, Any]) -> Dict[str, Any]:
        """
        根据初步研究与任务参数规划研究大纲。

        :param research_state: 包含研究状态信息的字典
        :return: 包含标题、日期与规划章节的字典
        """
        # 获取初次研究的长文本
        initial_research = research_state.get("initial_research")
        task = research_state.get("task")
        include_human_feedback = task.get("include_human_feedback")
        feedback_history = research_state.get("human_feedback_history") or []
        max_sections = task.get("max_sections")

        prompt = self._create_planning_prompt(
            initial_research, include_human_feedback, feedback_history, max_sections)

        emit_progress(
            "planning_research",
            "正在基于初步研究规划报告大纲……",
            "EDITOR",
            to_frontend=False,
        )
        outcome = await call_model(
            prompt=prompt,
            model=task.get("model"),
            response_format="json",
            purpose="ma.plan_sections",
        )
        if not outcome.ok or not isinstance(outcome.data, dict):
            raise PlanningFailed(outcome.reason or outcome.error_type or "invalid")
        plan = outcome.data

        return {
            "title": plan.get("title"),
            "date": plan.get("date"),
            "sections": plan.get("sections"),
        }

    """
    为每个章节并行跑一个完整的草稿子图（researcher→reviewer→reviser 循环），
    最终只把每个子图的 draft 收集成 research_data 返回；审阅/修订的中间状态不向上传播。
    它并发调用的是图而不是单次搜索，章节数就是并发数。
    """
    async def run_parallel_research(self, research_state: Dict[str, Any]) -> Dict[str, Any]:
        """
        为每个章节并行跑「研究→审阅→修订」子图，返回各章节草稿。

        已存在于 research_data 的章节（标题不变）直接跳过，只重跑新增或改名的章节。

        :param research_state: 包含研究状态信息的字典
        :return: 包含研究结果的字典
        """
        workflow = self._create_workflow()
        chain = workflow.compile()

        queries = research_state.get("sections") or []
        title = research_state.get("title")
        existing = research_state.get("research_data") or {}
        pending = [query for query in queries if query not in existing]

        self._log_parallel_research(queries)

        results = await gather_limited(
            [
                (
                    lambda query=query: chain.ainvoke(
                        self._create_task_input(research_state, query, title),
                        config={"tags": ["gpt-researcher"]},
                    )
                )
                for query in pending
            ],
            _max_parallel_sections(),
        )
        drafts: Dict[str, Any] = {}
        snapshots: List[dict] = []
        for result in results:
            drafts.update(result.get("draft") or {})
            snapshots.extend(result.get("task_memory_snapshots") or [])

        update: Dict[str, Any] = {"research_data": drafts}
        if snapshots:
            update["task_memory_snapshots"] = snapshots
        return update

    # 构建含人工反馈的提示词
    def _create_planning_prompt(self, initial_research: str, include_human_feedback: bool,
                                human_feedback_history: List[str], max_sections: int) -> List[Dict[str, str]]:
        """创建用于研究规划的提示词。"""
        return [
            {
                "role": "system",
                "content": "你是一名研究编辑。你的目标是全程监督研究项目，从启动到完成。你的主要任务是"
                           "根据初步研究摘要规划文章章节结构。\n ",
            },
            {
                "role": "user",
                "content": self._format_planning_instructions(initial_research, include_human_feedback,
                                                              human_feedback_history, max_sections),
            },
        ]

    def _format_planning_instructions(self, initial_research: str, include_human_feedback: bool,
                                      human_feedback_history: List[str], max_sections: int) -> str:
        """格式化研究规划的说明文本。"""
        today = datetime.now().strftime('%Y年%m月%d日')
        history = [fb for fb in (human_feedback_history or []) if fb]
        feedback_instruction = (
            "历次人工反馈（必须全部满足，后一轮优先于前一轮）：\n"
            + "\n".join(f"{i}. {fb}" for i, fb in enumerate(history, 1))
            + "\n除反馈中点名的章节外，其余章节标题必须原样保留，不得改写、合并或删除。"
            if include_human_feedback and history
            else ''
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


    def _initialize_agents(self) -> Dict[str, Any]:
        """初始化研究、审阅与修订技能。"""
        return {
            "research": ResearchAgent(self.websocket, self.stream_output, self.tone, self.headers),
            "reviewer": ReviewerAgent(self.websocket, self.stream_output, self.headers),
            "reviser": ReviserAgent(self.websocket, self.stream_output, self.headers),
        }

    def _route_draft_review(self, draft):
        """章节子图的分流裁判：通过则结束该章节，否则退回修订。"""
        return route_draft_review(draft)

    def _create_workflow(self) -> StateGraph:
        """创建工作流。"""
        agents = self._initialize_agents()
        workflow = StateGraph(DraftState)

        workflow.add_node("researcher", agents["research"].run_depth_research)
        workflow.add_node("reviewer", agents["reviewer"].run)
        workflow.add_node("reviser", agents["reviser"].run)

        workflow.set_entry_point("researcher")
        workflow.add_edge("researcher", "reviewer")
        workflow.add_edge("reviser", "reviewer")
        workflow.add_conditional_edges(
            "reviewer",
            self._route_draft_review,
            {"accept": END, "revise": "reviser"},
        )

        return workflow

    def _log_parallel_research(self, queries: List[str]) -> None:
        """记录并行研究任务的开始。"""
        emit_progress(
            "parallel_research",
            f"正在对以下查询并行开展研究：{queries}",
            "EDITOR",
        )

    def _create_task_input(self, research_state: Dict[str, Any], query: str, title: str) -> Dict[str, Any]:
        """构造单个研究任务的输入。"""
        return {
            "task": research_state.get("task"),
            "topic": query,
            "title": title,
            "headers": self.headers,
        }
