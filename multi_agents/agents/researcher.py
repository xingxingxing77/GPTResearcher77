from gpt_researcher import GPTResearcher
from colorama import Fore, Style
from .utils.views import print_agent_output


# browser 节点执行 run_initial_research：它只读参数 + 播报，
# 然后 await research()；由 research() 新建 GPTResearcher（类型走默认值 research_report）、
# 跑完「定角色→预热搜索→出子查询→并发搜索抓取→压缩→写稿」，把返回的报告文本存进 state["initial_research"]，交给 planner。
class ResearchAgent:
    def __init__(self, websocket=None, stream_output=None, tone=None, headers=None):
        self.websocket = websocket
        self.stream_output = stream_output
        self.headers = headers or {}
        self.tone = tone

    async def research(self, query: str, research_report: str = "research_report",
                       parent_query: str = "", verbose=True, source="web", tone=None, headers=None):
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
                                   headers=self.headers)
        # 针对给定查询执行研究
        await researcher.conduct_research()
        # 撰写报告
        report = await researcher.write_report()

        return report

    async def run_subtopic_research(self, parent_query: str, subtopic: str, verbose: bool = True, source="web", headers=None):
        try:
            report = await self.research(
                parent_query=parent_query,
                query=subtopic,
                research_report="subtopic_report",
                verbose=verbose,
                source=source,
                tone=self.tone,
                headers=None)
        except Exception as e:
            print(f"{Fore.RED}研究主题 {subtopic} 时出错：{e}{Style.RESET_ALL}")
            report = None
        return {subtopic: report}


    # 从状态中取出query，跑一遍检索加初稿的完成研究，把结果返回状态字典交给下一个节点
    async def run_initial_research(self, research_state: dict):
        task = research_state.get("task")
        query = task.get("query")
        source = task.get("source", "web")

        if self.websocket and self.stream_output:
            await self.stream_output("logs", "initial_research", f"正在对以下查询开展初步研究：{query}", self.websocket)
        else:
            print_agent_output(f"正在对以下查询开展初步研究：{query}", agent="RESEARCHER")
        return {"task": task,
                "initial_research": await self.research(
                    query=query,
                    verbose=task.get("verbose"),
                    source=source,
                    tone=self.tone,
                    headers=self.headers)}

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
        research_draft = await self.run_subtopic_research(
            parent_query=parent_query,
            subtopic=topic,
            verbose=verbose,
            source=source,
            headers=self.headers)
        return {"draft": research_draft}