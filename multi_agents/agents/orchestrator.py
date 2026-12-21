import os
import time
import datetime
from langgraph.graph import StateGraph, END
# from langgraph.checkpoint.memory import MemorySaver
from .utils.views import emit_progress
from gpt_researcher.events import (
    EventKind,
    TimelineSink,
    WebSocketSink,
    bind_event_bus,
    get_event_bus,
    has_task_bus,
    new_event_bus,
    reset_event_bus,
)
from ..memory.research import ResearchState
from .editor import PlanningFailed
from .writer import WritingFailed


def _planning_failure_notice(query: str) -> str:
    return f"未能为“{query}”生成报告：规划报告章节的模型调用没有成功。可以直接重试。"


def _writing_failure_notice(query: str, section_count: int) -> str:
    return (
        f"未能为“{query}”生成报告：撰写终稿的模型调用没有成功。"
        f"已完成 {section_count} 个章节的研究，可以直接重试。"
    )
from .utils.utils import sanitize_filename
from .plan_review import (
    DEFAULT_MAX_PLAN_REVISIONS,
    route_human_feedback,
)
from .fact_review import (
    DEFAULT_MAX_FACT_CHECK_REVISIONS,
    route_fact_check,
)

# 导入智能体类
from . import \
    WriterAgent, \
    EditorAgent, \
    PublisherAgent, \
    ResearchAgent, \
    HumanAgent, \
    FactCheckerAgent, \
    VisualizerAgent


class ChiefEditorAgent:
    """负责管理与协调编辑任务的智能体。"""

    def __init__(self, task: dict, websocket=None, stream_output=None, tone=None, headers=None):
        self.task = task
        self.websocket = websocket
        self.stream_output = stream_output
        self.headers = headers or {}
        self.tone = tone
        self.task_id = self._generate_task_id()
        self.output_dir = self._create_output_directory()

    def _generate_task_id(self):
        # 目前基于时间，但可以是任意唯一标识
        return int(time.time())

    def _create_output_directory(self):
        output_dir = "./outputs/" + \
            sanitize_filename(
                f"run_{self.task_id}_{self.task.get('query')[0:40]}")

        os.makedirs(output_dir, exist_ok=True)
        return output_dir

    def _initialize_agents(self):
        return {
            "writer": WriterAgent(self.websocket, self.stream_output, self.headers),
            "editor": EditorAgent(self.websocket, self.stream_output, self.tone, self.headers),
            "research": ResearchAgent(self.websocket, self.stream_output, self.tone, self.headers),
            "publisher": PublisherAgent(self.output_dir, self.websocket, self.stream_output, self.headers),
            "human": HumanAgent(self.websocket, self.stream_output, self.headers),
            "fact_checker": FactCheckerAgent(self.websocket, self.stream_output, self.headers),
            "visualizer": VisualizerAgent(self.websocket, self.stream_output, self.headers)
        }

    def _create_workflow(self, agents):
        workflow = StateGraph(ResearchState)

        # 为每个智能体添加节点
        # 初始搜索
        workflow.add_node("browser", agents["research"].run_initial_research)
        # 规划大纲
        workflow.add_node("planner", agents["editor"].plan_research)
        # 并行研究
        workflow.add_node("researcher", agents["editor"].run_parallel_research)
        # 写作
        workflow.add_node("writer", agents["writer"].run)
        # 事实核查
        workflow.add_node("fact_checker", agents["fact_checker"].run)
        # 可视化
        workflow.add_node("visualizer", agents["visualizer"].run)
        # 发布
        workflow.add_node("publisher", agents["publisher"].run)
        # 人工审核
        workflow.add_node("human", agents["human"].review_plan)

        # 添加边
        self._add_workflow_edges(workflow)

        return workflow

    def _add_workflow_edges(self, workflow):
        workflow.add_edge('browser', 'planner')
        workflow.add_edge('planner', 'human')
        workflow.add_edge('researcher', 'writer')
        workflow.add_edge('writer', 'fact_checker')
        workflow.add_edge('visualizer', 'publisher')
        workflow.set_entry_point("browser")
        workflow.add_edge('publisher', END)

        # 人工审核环节：接受则继续研究，否则退回重规划；轮数上限由 max_plan_revisions 控制（null = 不限制）
        workflow.add_conditional_edges(
            'human',
            self._route_human_feedback,
            {"accept": "researcher", "revise": "planner"}
        )

        # 事实核查循环——由 task.max_fact_check_revisions 限制轮数
        workflow.add_conditional_edges(
            'fact_checker',
            self._route_fact_check,
            {"accept": "visualizer", "revise": "writer"}
        )

    def _route_human_feedback(self, review):
        max_plan_revisions = self.task.get(
            "max_plan_revisions", DEFAULT_MAX_PLAN_REVISIONS)
        return route_human_feedback(review, max_plan_revisions)

    def _route_fact_check(self, state):
        """事实核查循环的分流裁判：通过则进可视化，否则退回写作。"""
        max_fact_check_revisions = self.task.get(
            "max_fact_check_revisions", DEFAULT_MAX_FACT_CHECK_REVISIONS)
        return route_fact_check(state, max_fact_check_revisions)

    def init_research_team(self):
        """初始化并创建研究团队的工作流。"""
        agents = self._initialize_agents()
        return self._create_workflow(agents)

    async def _log_research_start(self):
        message = f"正在启动查询“{self.task.get('query')}”的研究流程……"
        emit_progress("starting_research", message, "MASTER")

    """
    多智能体流程的总入口：每次调用都重建并编译 LangGraph 工作流，以 task 为初始状态、
    task_id 为 thread_id 执行，返回最终图状态 dict（报告在 report 字段），不是报告字符串。
    调用方是 multi_agents.main.run_research_task；后端 run_agent 再取 state["report"]。
    注意它不做单任务去重或幂等。
    """
    async def run_research_task(self, task_id=None):
        """
        编译并执行多智能体图，返回最终状态 dict（报告在 report 字段）。

        Args:
            task_id（可选）：要运行的任务 ID。

        Returns:
            Dict: 最终图状态，报告文本在 "report" 字段。
        """
        research_team = self.init_research_team()
        chain = research_team.compile()

        reused_bus = get_event_bus() if has_task_bus() else None
        own_bus = reused_bus is None
        if own_bus:
            bus = new_event_bus(task_id=str(task_id or self.task_id))
        else:
            bus = reused_bus
        timeline = TimelineSink(task_id=str(task_id or self.task_id))
        bus.attach(timeline)
        ws_sink = None
        if own_bus and self.websocket is not None:
            ws_sink = WebSocketSink(
                self.websocket.send_json,
                verbose=bool(self.task.get("verbose")),
            )
            bus.attach(ws_sink)
        token = bind_event_bus(bus) if own_bus else None
        try:
            await self._log_research_start()
            config = {
                "configurable": {
                    "thread_id": task_id,
                    "thread_ts": datetime.datetime.utcnow()
                }
            }
            result = await chain.ainvoke({"task": self.task}, config=config)
        except PlanningFailed as exc:
            result = {
                "task": self.task,
                "report": _planning_failure_notice(self.task.get("query", "")),
                "failure": {"stage": "planner", "reason": exc.reason},
            }
            get_event_bus().emit(EventKind.ERROR, "error", result["report"])
        except WritingFailed as exc:
            result = {
                "task": self.task,
                "report": _writing_failure_notice(
                    self.task.get("query", ""), exc.section_count
                ),
                "failure": {"stage": "writer", "reason": exc.reason},
            }
            get_event_bus().emit(EventKind.ERROR, "error", result["report"])
        finally:
            if ws_sink is not None:
                await ws_sink.drain()
            if own_bus:
                bus.flush()
                reset_event_bus(token)
            else:
                bus.detach(timeline)
        timeline.write(os.path.join(self.output_dir, "timeline.json"))
        result["costs"] = timeline.cost_summary()
        return result
