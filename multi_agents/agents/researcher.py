import logging

from gpt_researcher import GPTResearcher
from colorama import Fore, Style
from .utils.views import print_agent_output

logger = logging.getLogger(__name__)


# browser 节点执行 run_initial_research：它只读参数 + 播报，
# 然后 await research()；由 research() 新建 GPTResearcher（类型走默认值 research_report）、
# 跑完「定角色→预热搜索→出子查询→并发搜索抓取→压缩→写稿」，把返回的报告文本存进 state["initial_research"]，交给 planner。
class ResearchAgent:
    def __init__(self, websocket=None, stream_output=None, tone=None, headers=None):
        self.websocket = websocket
        self.stream_output = stream_output
        self.headers = headers or {}
        self.tone = tone

    @staticmethod
    def _task_identity(task: dict | None) -> dict:
        """plan/99：从任务配置取出会话身份与上一轮复用载荷（缺省为空）。"""
        task = task if isinstance(task, dict) else {}
        reuse = task.get("session_reuse")
        return {
            "research_id": str(task.get("research_id") or ""),
            "session_id": str(task.get("session_id") or ""),
            "parent_research_id": str(task.get("parent_research_id") or ""),
            "session_reuse": reuse if isinstance(reuse, dict) else None,
        }

    async def _research_with_snapshot(
        self,
        query: str,
        research_report: str = "research_report",
        parent_query: str = "",
        verbose: bool = True,
        source: str = "web",
        tone=None,
        headers=None,
        identity: dict | None = None,
    ) -> tuple[str, dict | None]:
        """plan/99：创建 GPTResearcher 并返回报告与本次任务记忆快照（只读导出）。"""
        identity = identity if isinstance(identity, dict) else {}
        # 初始化研究者
        # 每次研究都创建一个全新的实例，每个实例对应一个子主题，通过实例将子主题的状态隔离，防止子主题之间的内容相互污染
        # 每个子主题中会拆多个子查询进行并发查询，最后会全部回写
        researcher = GPTResearcher(query=query,
                                   report_type=research_report,
                                   parent_query=parent_query,
                                   verbose=verbose,
                                   report_source=source,
                                   tone=tone,
                                   websocket=self.websocket,
                                   headers=self.headers,
                                   session_reuse=identity.get("session_reuse"))
        # 针对给定查询执行研究
        await researcher.conduct_research()
        # 撰写报告
        report = await researcher.write_report()

        snapshot = None
        try:
            exporter = getattr(researcher, "export_task_memory", None)
            if callable(exporter):
                research_id = str(identity.get("research_id") or "")
                session_id = str(identity.get("session_id") or research_id or "")
                parent_research_id = str(identity.get("parent_research_id") or "")
                snapshot = exporter(
                    research_id=research_id,
                    session_id=session_id,
                    parent_research_id=parent_research_id,
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("导出多智能体子研究任务记忆失败：%s", exc)
        return report, snapshot if isinstance(snapshot, dict) else None

    async def research(self, query: str, research_report: str = "research_report",
                       parent_query: str = "", verbose=True, source="web", tone=None, headers=None):
        report, _ = await self._research_with_snapshot(
            query=query,
            research_report=research_report,
            parent_query=parent_query,
            verbose=verbose,
            source=source,
            tone=tone,
            headers=headers,
        )
        return report

    async def _run_subtopic_with_snapshot(
        self,
        parent_query: str,
        subtopic: str,
        verbose: bool = True,
        source="web",
        headers=None,
        identity: dict | None = None,
    ) -> tuple[dict, dict | None]:
        try:
            report, snapshot = await self._research_with_snapshot(
                parent_query=parent_query,
                query=subtopic,
                research_report="subtopic_report",
                verbose=verbose,
                source=source,
                tone=self.tone,
                headers=None,
                identity=identity,
            )
        except Exception as e:
            print(f"{Fore.RED}研究主题 {subtopic} 时出错：{e}{Style.RESET_ALL}")
            report, snapshot = None, None
        return {subtopic: report}, snapshot

    async def run_subtopic_research(self, parent_query: str, subtopic: str, verbose: bool = True, source="web", headers=None):
        research_draft, _ = await self._run_subtopic_with_snapshot(
            parent_query=parent_query,
            subtopic=subtopic,
            verbose=verbose,
            source=source,
            headers=headers,
        )
        return research_draft

    # 从状态中取出query，跑一遍检索加初稿的完成研究，把结果返回状态字典交给下一个节点
    async def run_initial_research(self, research_state: dict):
        task = research_state.get("task")
        query = task.get("query")
        source = task.get("source", "web")

        if self.websocket and self.stream_output:
            await self.stream_output("logs", "initial_research", f"正在对以下查询开展初步研究：{query}", self.websocket)
        else:
            print_agent_output(f"正在对以下查询开展初步研究：{query}", agent="RESEARCHER")
        report, snapshot = await self._research_with_snapshot(
            query=query,
            verbose=task.get("verbose"),
            source=source,
            tone=self.tone,
            headers=self.headers,
            identity=self._task_identity(task),
        )
        update = {"task": task, "initial_research": report}
        if snapshot is not None:
            update["task_memory_snapshots"] = [snapshot]
        return update

    """
    单个章节的深度研究节点：从 draft_state 取出 topic 和父查询，
    新建一个 subtopic_report 类型的 GPTResearcher 跑完整研究 + 写作，
    返回 {"draft": {subtopic: report}} 供后续 reviewer/reviser 子图消费。
    它不是只做检索——这个节点内部已经调用 write_report 产出了该章节初稿。
    """
    async def run_depth_research(self, draft_state: dict):
        task = draft_state.get("task")
        topic = draft_state.get("topic")
        parent_query = task.get("query")
        source = task.get("source", "web")
        verbose = task.get("verbose")
        if self.websocket and self.stream_output:
            await self.stream_output("logs", "depth_research", f"正在对以下报告主题开展深度研究：{topic}", self.websocket)
        else:
            print_agent_output(f"正在对以下报告主题开展深度研究：{topic}", agent="RESEARCHER")
        research_draft, snapshot = await self._run_subtopic_with_snapshot(
            parent_query=parent_query,
            subtopic=topic,
            verbose=verbose,
            source=source,
            headers=self.headers,
            identity=self._task_identity(task),
        )
        update = {"draft": research_draft}
        if snapshot is not None:
            update["task_memory_snapshots"] = [snapshot]
        return update
