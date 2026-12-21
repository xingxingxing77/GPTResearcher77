from typing import List, Dict, Any, Optional, Set
from fastapi import WebSocket
import asyncio
import logging
from gpt_researcher import GPTResearcher
from gpt_researcher.llm_provider.generic.base import ReasoningEfforts
from gpt_researcher.stages.deep_research import (
    parse_follow_up_questions_response,
    parse_research_results_response,
    parse_search_queries_response,
)
from gpt_researcher.tools.model_gateway import ModelGateway, ModelTier
from gpt_researcher.utils.enum import ReportType, ReportSource, Tone

logger = logging.getLogger(__name__)

# 模型常量
GPT4_MODEL = "gpt-4o"  # For standard tasks
O3_MINI_MODEL = "o3-mini"  # For reasoning tasks
LLM_PROVIDER = "openai"

class ResearchProgress:
    def __init__(self, total_depth: int, total_breadth: int):
        self.current_depth = total_depth
        self.total_depth = total_depth
        self.current_breadth = total_breadth
        self.total_breadth = total_breadth
        self.current_query: Optional[str] = None
        self.total_queries = 0
        self.completed_queries = 0

class DeepResearch:
    def __init__(
        self,
        query: str,
        breadth: int = 4,
        depth: int = 2,
        websocket: Optional[WebSocket] = None,
        tone: Tone = Tone.Objective,
        config_path: Optional[str] = None,
        headers: Optional[Dict] = None,
        concurrency_limit: int = 2  # Match TypeScript version
    ):
        self.query = query
        self.breadth = breadth
        self.depth = depth
        self.websocket = websocket
        self.tone = tone
        self.config_path = config_path
        self.headers = headers or {}
        self.visited_urls: Set[str] = set()
        self.learnings: List[str] = []
        self.concurrency_limit = concurrency_limit

    async def generate_feedback(self, query: str, num_questions: int = 3) -> List[str]:
        """生成追问问题，以明确研究方向"""
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一名帮助厘清研究方向的资深研究者。"
                    "只返回有效的 JSON。"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"根据用户给出的查询，提出一些后续问题以厘清研究方向。"
                    f"最多返回 {num_questions} 个问题；如果原始查询已经足够清楚，可以少返回一些。\n\n"
                    '只返回一个 JSON 对象，使用以下精确结构：\n{"questions": ["<问题 1>", "<问题 2>"]}\n\n'
                    f"查询：{query}"
                ),
            },
        ]

        gateway = ModelGateway(None, events=None)
        outcome = await gateway.text(
            ModelTier.SMART,
            messages,
            purpose="example.deep_research.feedback",
            llm_provider=LLM_PROVIDER,
            model=O3_MINI_MODEL,  # Using reasoning model for better question generation
            temperature=0.7,
            max_tokens=500,
            reasoning_effort=ReasoningEfforts.High.value
        )
        if not outcome.ok:
            raise RuntimeError(f"未能从 {LLM_PROVIDER} API 获取响应")
        response = outcome.text

        return parse_follow_up_questions_response(response, num_questions)

    async def generate_serp_queries(self, query: str, num_queries: int = 3) -> List[Dict[str, str]]:
        """为研究生成 SERP 查询"""
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一名擅长生成搜索查询的资深研究者。"
                    "只返回有效的 JSON。不要包含 markdown、代码块、项目符号、编号或额外说明。"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"根据以下提示，生成 {num_queries} 条不重复的搜索查询，以充分研究该主题。"
                    "每条查询都要给出一个研究目标。\n\n"
                    '只返回一个 JSON 对象数组，使用以下精确结构：\n'
                    '[{"query": "<搜索查询>", "researchGoal": "<研究目标>"}]\n\n'
                    f"提示：{query}"
                ),
            },
        ]

        gateway = ModelGateway(None, events=None)
        outcome = await gateway.text(
            ModelTier.SMART,
            messages,
            purpose="example.deep_research.queries",
            llm_provider=LLM_PROVIDER,
            model=GPT4_MODEL,  # Using GPT-4 for general task
            temperature=0.7,
            max_tokens=1000
        )
        if not outcome.ok:
            raise RuntimeError(f"未能从 {LLM_PROVIDER} API 获取响应")
        response = outcome.text

        return parse_search_queries_response(response, num_queries)

    async def process_serp_result(self, query: str, context: str, num_learnings: int = 3) -> Dict[str, List[str]]:
        """处理研究结果，提取要点与后续问题"""
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一名分析搜索结果的资深研究者。"
                    "只返回有效的 JSON。"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"根据以下查询 '{query}' 的研究结果，提取关键学习点并提出"
                    "后续问题。每条学习点都应尽可能附上来源 URL 引用。\n\n"
                    '只返回一个 JSON 对象，使用以下精确结构：\n'
                    '{"learnings": [{"insight": "<见解>", "sourceUrl": "<url 或空字符串>"}], '
                    '"followUpQuestions": ["<问题 1>", "<问题 2>"]}\n\n'
                    f"研究结果：\n{context}"
                ),
            },
        ]

        gateway = ModelGateway(None, events=None)
        outcome = await gateway.text(
            ModelTier.SMART,
            messages,
            purpose="example.deep_research.results",
            llm_provider=LLM_PROVIDER,
            model=O3_MINI_MODEL,  # Using reasoning model for analysis
            temperature=0.7,
            max_tokens=1000,
            reasoning_effort=ReasoningEfforts.High.value
        )
        if not outcome.ok:
            raise RuntimeError(f"未能从 {LLM_PROVIDER} API 获取响应")
        response = outcome.text

        return parse_research_results_response(response, num_learnings)

    async def deep_research(
        self,
        query: str,
        breadth: int,
        depth: int,
        learnings: List[str] = None,
        citations: Dict[str, str] = None,
        visited_urls: Set[str] = None,
        on_progress = None
    ) -> Dict[str, Any]:
        """执行深度迭代研究"""
        if learnings is None:
            learnings = []
        if citations is None:
            citations = {}
        if visited_urls is None:
            visited_urls = set()

        progress = ResearchProgress(depth, breadth)

        if on_progress:
            on_progress(progress)

        # 生成搜索查询
        serp_queries = await self.generate_serp_queries(query, num_queries=breadth)
        progress.total_queries = len(serp_queries)

        all_learnings = learnings.copy()
        all_citations = citations.copy()
        all_visited_urls = visited_urls.copy()

        # 按并发上限处理查询
        semaphore = asyncio.Semaphore(self.concurrency_limit)

        async def process_query(serp_query: Dict[str, str]) -> Optional[Dict[str, Any]]:
            async with semaphore:
                try:
                    progress.current_query = serp_query['query']
                    if on_progress:
                        on_progress(progress)

                    # 为该查询初始化研究者
                    researcher = GPTResearcher(
                        query=serp_query['query'],
                        report_type=ReportType.ResearchReport.value,
                        report_source=ReportSource.Web.value,
                        tone=self.tone,
                        websocket=self.websocket,
                        config_path=self.config_path,
                        headers=self.headers
                    )

                    # 执行研究
                    await researcher.conduct_research()

                    # 获取结果
                    context = researcher.context
                    visited = set(researcher.visited_urls)

                    # 处理结果
                    results = await self.process_serp_result(
                        query=serp_query['query'],
                        context=context
                    )

                    # 更新进度
                    progress.completed_queries += 1
                    if on_progress:
                        on_progress(progress)

                    return {
                        'learnings': results['learnings'],
                        'visited_urls': visited,
                        'followUpQuestions': results['followUpQuestions'],
                        'researchGoal': serp_query['researchGoal'],
                        'citations': results['citations']
                    }

                except Exception as e:
                    logger.error(f"处理查询“{serp_query['query']}”时出错：{str(e)}")
                    return None

        # 按上限并发处理查询
        tasks = [process_query(query) for query in serp_queries]
        results = await asyncio.gather(*tasks)
        results = [r for r in results if r is not None]  # Filter out failed queries

        # 汇总所有结果
        for result in results:
            all_learnings.extend(result['learnings'])
            all_visited_urls.update(set(result['visited_urls']))
            all_citations.update(result['citations'])

            # 若需要继续深入
            if depth > 1:
                new_breadth = max(2, breadth // 2)
                new_depth = depth - 1

                # 根据研究目标与追问问题构造下一轮查询
                next_query = f"""
                Previous research goal: {result['researchGoal']}
                Follow-up questions: {' '.join(result['followUpQuestions'])}
                """

                # 递归研究
                deeper_results = await self.deep_research(
                    query=next_query,
                    breadth=new_breadth,
                    depth=new_depth,
                    learnings=all_learnings,
                    citations=all_citations,
                    visited_urls=all_visited_urls,
                    on_progress=on_progress
                )

                all_learnings = deeper_results['learnings']
                all_visited_urls = set(deeper_results['visited_urls'])
                all_citations.update(deeper_results['citations'])

        return {
            'learnings': list(set(all_learnings)),
            'visited_urls': list(all_visited_urls),
            'citations': all_citations
        }

    async def run(self, on_progress=None) -> str:
        """执行深度研究流程并生成最终报告"""
        # 获取初始反馈
        follow_up_questions = await self.generate_feedback(self.query)

        # 收集回答（实际场景中通常来自用户交互）
        answers = ["自动继续研究"] * len(follow_up_questions)

        # 合并查询与问答
        qa_pairs = " ".join([f"问：{q}\n答：{a}" for q, a in zip(follow_up_questions, answers)])
        combined_query = f"""
        初始查询：{self.query}
        后续问题与回答：
        {qa_pairs}
        """

        # 执行深度研究
        results = await self.deep_research(
            query=combined_query,
            breadth=self.breadth,
            depth=self.depth,
            on_progress=on_progress
        )

        # 生成最终报告
        researcher = GPTResearcher(
            query=self.query,
            report_type=ReportType.DetailedReport.value,
            report_source=ReportSource.Web.value,
            tone=self.tone,
            websocket=self.websocket,
            config_path=self.config_path,
            headers=self.headers
        )

        # 准备带引用的上下文
        context_with_citations = []
        for learning in results['learnings']:
            citation = results['citations'].get(learning, '')
            if citation:
                context_with_citations.append(f"{learning} [Source: {citation}]")
            else:
                context_with_citations.append(learning)

        # 为最终报告设置增强后的上下文
        researcher.research_context.set_result("\n".join(context_with_citations))
        researcher.visited_urls = set(results['visited_urls'])

        # 生成报告
        report = await researcher.write_report()
        return report
