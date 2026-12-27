from typing import List, Dict, Any, Optional, Set
import asyncio
import logging
import re
import time
from datetime import datetime, timedelta

import json_repair

from gpt_researcher.llm_provider.generic.base import ReasoningEfforts
from ..context.packer import Budget, Packable, pack
from ..tools.model_gateway import ModelGateway, ModelTier
from ..utils.enum import ReportType, ReportSource, Tone
from ..actions.query_processing import get_search_results
from ..events import get_event_bus_for

logger = logging.getLogger(__name__)

# 深度研究上下文的 token 预算缺省值（决策 D1：安全护栏，非主动约束）
_DEFAULT_CONTEXT_TOKEN_BUDGET = 1_000_000

JSON_BLOCK_PATTERNS = [
    re.compile(
        r"```(?:json)?\s*(?P<payload>[\s\S]*?)```",
        re.IGNORECASE,
    ),
    re.compile(r"(?P<payload>\[[\s\S]*\])"),
    re.compile(r"(?P<payload>\{[\s\S]*\})"),
]

QUERY_LINE_PATTERN = re.compile(
    r"^(?:[-*]|\d+[.)])?\s*Query:\s*(?P<query>.+)$",
    re.IGNORECASE,
)
GOAL_LINE_PATTERN = re.compile(
    r"^(?:[-*]|\d+[.)])?\s*(?:Goal|Research Goal):\s*(?P<goal>.+)$",
    re.IGNORECASE,
)
QUESTION_LINE_PATTERN = re.compile(
    r"^(?:[-*]|\d+[.)])?\s*(?:Question:\s*)?(?P<question>.+\?)$",
    re.IGNORECASE,
)
LEARNING_LINE_PATTERN = re.compile(
    r"^(?:[-*]|\d+[.)])?\s*Learning(?:\s*\[(?P<citation>[^\]]+)\])?:\s*(?P<learning>.+)$",
    re.IGNORECASE,
)
URL_PATTERN = re.compile(r"https?://[^\s\]\)>\",;]+")


def _extract_json_payloads(response: str) -> list[str]:
    candidates: list[str] = []
    seen: set[str] = set()

    for pattern in JSON_BLOCK_PATTERNS:
        for match in pattern.finditer(response):
            candidate = match.group("payload").strip()
            if candidate and candidate not in seen:
                candidates.append(candidate)
                seen.add(candidate)

    return candidates


def _load_repaired_json(response: str) -> Any:
    for candidate in [response.strip(), *_extract_json_payloads(response)]:
        if not candidate:
            continue
        try:
            return json_repair.loads(candidate)
        except Exception as exc:
            logger.debug(
                "json_repair 解析候选内容失败（%d 字符）：%s",
                len(candidate), exc,
            )
            continue
    return None


def parse_search_queries_response(response: str, num_queries: int) -> List[Dict[str, str]]:
    parsed = _load_repaired_json(response)
    candidate_queries = parsed
    if isinstance(parsed, dict):
        candidate_queries = parsed.get("queries") or parsed.get("searchQueries") or parsed.get("items")

    if isinstance(candidate_queries, list):
        queries = [
            {
                "query": item["query"].strip(),
                "researchGoal": item["researchGoal"].strip(),
            }
            for item in candidate_queries
            if isinstance(item, dict) and item.get("query") and item.get("researchGoal")
        ]
        if queries:
            return queries[:num_queries]

    queries: List[Dict[str, str]] = []
    current_query: Dict[str, str] = {}

    for raw_line in response.replace("```json", "").replace("```", "").splitlines():
        line = raw_line.strip()
        if not line:
            continue

        query_match = QUERY_LINE_PATTERN.match(line)
        goal_match = GOAL_LINE_PATTERN.match(line)

        if query_match:
            if current_query.get("query") and current_query.get("researchGoal"):
                queries.append(current_query)
            current_query = {"query": query_match.group("query").strip()}
        elif goal_match and current_query.get("query"):
            current_query["researchGoal"] = goal_match.group("goal").strip()

    if current_query.get("query") and current_query.get("researchGoal"):
        queries.append(current_query)

    return queries[:num_queries]


def parse_follow_up_questions_response(response: str, num_questions: int) -> List[str]:
    parsed = _load_repaired_json(response)
    candidate_questions = parsed
    if isinstance(parsed, dict):
        candidate_questions = parsed.get("questions") or parsed.get("followUpQuestions") or parsed.get("items")

    if isinstance(candidate_questions, list):
        questions = [str(item).strip() for item in candidate_questions if str(item).strip()]
        if questions:
            return questions[:num_questions]

    questions: List[str] = []
    for raw_line in response.replace("```json", "").replace("```", "").splitlines():
        line = raw_line.strip()
        if not line:
            continue

        question_match = QUESTION_LINE_PATTERN.match(line)
        if question_match:
            questions.append(question_match.group("question").strip())

    return questions[:num_questions]


def _collect_deep_research_urls(sources, visited_urls) -> List[str]:
    """聚合深层研究的来源 URL：优先 results['sources']，再用 visited_urls 补齐。"""
    urls: List[str] = []
    for source in sources or []:
        if isinstance(source, dict):
            url = source.get("url") or source.get("href") or ""
        else:
            url = str(source or "")
        url = str(url).strip()
        if url and url not in urls:
            urls.append(url)
    for url in sorted(str(item) for item in (visited_urls or [])):
        url = url.strip()
        if url and url not in urls:
            urls.append(url)
    return urls


def _trim_context_items(context_list: List[Any], budget_tokens: int) -> List[Any]:
    """按 token 预算裁剪上下文条目（M2 起取代失效的词数裁剪，见 plan/11）。

    语义与旧 trim 逐分支对齐，仅计数换成 token 精确（契约 C8/C11/C12）：
    从新到旧贪心装入；首个溢出条目若尚无保留项则按预算截断保留，
    其后更旧的条目全部记入 dropped。未截断条目原样返回（保留原始类型）。
    """
    items = [
        Packable(
            key=index,
            text=" ".join(str(part) for part in item) if isinstance(item, list) else str(item),
        )
        for index, item in enumerate(context_list)
    ]
    result = pack(items, Budget(total_input=budget_tokens))
    if result.dropped:
        logger.info(
            "上下文按 token 预算裁剪：%d → %d 项（丢弃 %d 项，原因：%s）",
            len(context_list), len(result.kept), len(result.dropped),
            sorted({reason for _, reason in result.dropped}),
        )
    kept: List[Any] = []
    for packed in result.kept:
        original = context_list[packed.key]
        if isinstance(original, list) or str(original) == packed.text:
            kept.append(original)
        else:
            kept.append(packed.text)  # 被截断的首条
    return kept


def parse_research_results_response(response: str, num_learnings: int) -> Dict[str, Any]:
    parsed = _load_repaired_json(response)

    if isinstance(parsed, dict):
        learnings_payload = parsed.get("learnings", [])
        follow_up_payload = parsed.get("followUpQuestions") or parsed.get("questions") or []
        learnings: List[str] = []
        citations: Dict[str, str] = {}

        if isinstance(learnings_payload, list):
            for item in learnings_payload:
                if isinstance(item, dict):
                    learning = str(item.get("insight") or item.get("learning") or "").strip()
                    citation = str(item.get("sourceUrl") or item.get("citation") or "").strip()
                else:
                    learning = str(item).strip()
                    citation = ""

                if learning:
                    learnings.append(learning)
                    if citation:
                        citations[learning] = citation

        questions = [str(item).strip() for item in follow_up_payload if str(item).strip()]
        if learnings or questions:
            return {
                "learnings": learnings[:num_learnings],
                "followUpQuestions": questions[:num_learnings],
                "citations": citations,
            }

    learnings: List[str] = []
    questions: List[str] = []
    citations: Dict[str, str] = {}

    for raw_line in response.replace("```json", "").replace("```", "").splitlines():
        line = raw_line.strip()
        if not line:
            continue

        learning_match = LEARNING_LINE_PATTERN.match(line)
        question_match = QUESTION_LINE_PATTERN.match(line)

        if learning_match:
            learning = learning_match.group("learning").strip()
            citation = (learning_match.group("citation") or "").strip()
            if not citation:
                url_match = URL_PATTERN.search(learning)
                if url_match:
                    citation = url_match.group(0)
                    learning = learning.replace(citation, "").strip(" -")
            if learning:
                learnings.append(learning)
                if citation:
                    citations[learning] = citation
        elif question_match:
            questions.append(question_match.group("question").strip())

    return {
        "learnings": learnings[:num_learnings],
        "followUpQuestions": questions[:num_learnings],
        "citations": citations,
    }


class ResearchProgress:
    def __init__(self, total_depth: int, total_breadth: int):
        self.current_depth = 1  # 从 1 开始递增至 total_depth
        self.total_depth = total_depth
        self.current_breadth = 0  # 从 0 开始，随查询完成计数直至 total_breadth
        self.total_breadth = total_breadth
        self.current_query: Optional[str] = None
        self.total_queries = 0
        self.completed_queries = 0


class DeepResearchSkill:
    def __init__(self, researcher):
        self.researcher = researcher
        self.breadth = getattr(researcher.cfg, 'deep_research_breadth', 4)
        self.depth = getattr(researcher.cfg, 'deep_research_depth', 2)
        self.concurrency_limit = getattr(researcher.cfg, 'deep_research_concurrency', 2)
        self.websocket = researcher.websocket
        self.tone = researcher.tone
        self.config_path = researcher.cfg.config_path if hasattr(researcher.cfg, 'config_path') else None
        self.headers = researcher.headers or {}
        self.visited_urls = researcher.visited_urls
        self.learnings = []
        self.research_sources = []  # 记录所有研究来源
        self.context = []  # 记录所有上下文

    async def generate_search_queries(self, query: str, num_queries: int = 3) -> List[Dict[str, str]]:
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
                    "只返回一个 JSON 对象数组，使用以下精确结构：\n"
                    '[{"query": "<搜索查询>", "researchGoal": "<研究目标>"}]\n\n'
                    f"提示：{query}"
                ),
            },
        ]

        gateway = ModelGateway(self.researcher.cfg, events=None)
        outcome = await gateway.text(
            ModelTier.STRATEGIC,
            messages,
            purpose="deep_research.queries",
            llm_provider=self.researcher.cfg.strategic_llm_provider,
            model=self.researcher.cfg.strategic_llm_model,
            reasoning_effort=self.researcher.cfg.reasoning_effort,
            temperature=0.4,
            max_tokens=4000,
        )
        if not outcome.ok:
            raise RuntimeError(
                f"未能从 {self.researcher.cfg.strategic_llm_provider} API 获取响应"
            )
        response = outcome.text

        return parse_search_queries_response(response, num_queries)

    """
    为深度研究生成「追问」：先对所有已配置检索器真实发起一次原查询搜索，
    把结果连同当前时间交给 LLM，产出覆盖不同方面/时间范围的问题列表。
    唯一调用方是 DeepResearchSkill.run，但它不会把问题抛给用户，而是统一用
    「自动继续研究」作答，拼成扩展查询后交给 deep_research。
    注意这里的多检索器搜索会真实产生网络请求和成本，属于规划阶段的前置开销。
    """
    async def generate_research_plan(self, query: str, num_questions: int = 3) -> List[str]:
        """先生成一轮多检索器搜索，再据此产出用于扩展查询的追问问题。"""
        # 先从所有检索器获取初始搜索结果，用于引导查询生成
        all_search_results = []
        for retriever in self.researcher.retrievers:
            try:
                results = await get_search_results(
                    query,
                    retriever,
                    researcher=self.researcher
                )
                all_search_results.extend(results)
            except Exception as e:
                logger.warning(f"检索器 {retriever.__name__} 出错：{e}")
        search_results = all_search_results
        logger.info(f"已获得初始网络知识：{len(search_results)} 条结果")

        # 获取当前时间作为上下文
        current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        messages = [
            {
                "role": "system",
                "content": (
                    "你是一名资深研究者。你的任务是分析原始查询和搜索结果，"
                    "然后生成有针对性的问题，覆盖主题的不同方面和时间范围。"
                    "只返回有效的 JSON。"
                ),
            },
            {"role": "user",
             "content": f"""原始查询：{query}

当前时间：{current_time}

搜索结果：
{search_results}

基于这些结果、原始查询和当前时间，生成 {num_questions} 个不重复的问题。每个问题应覆盖主题的不同方面或时间范围，并考虑截至 {current_time} 的最新进展。

只返回一个 JSON 对象，使用以下精确结构：
{{"questions": ["<问题 1>", "<问题 2>"]}}"""}
        ]

        gateway = ModelGateway(self.researcher.cfg, events=None)
        outcome = await gateway.text(
            ModelTier.STRATEGIC,
            messages,
            purpose="deep_research.plan",
            llm_provider=self.researcher.cfg.strategic_llm_provider,
            model=self.researcher.cfg.strategic_llm_model,
            reasoning_effort=ReasoningEfforts.High.value,
            temperature=0.4,
            max_tokens=4000,
        )
        if not outcome.ok:
            raise RuntimeError(
                f"未能从 {self.researcher.cfg.strategic_llm_provider} API 获取响应"
            )
        response = outcome.text

        return parse_follow_up_questions_response(response, num_questions)

    async def process_research_results(self, query: str, context: str, num_learnings: int = 3) -> Dict[str, List[str]]:
        """处理研究结果，提取要点与后续问题"""
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一名分析搜索结果的资深研究者。"
                    "只返回有效的 JSON。"
                ),
            },
            {"role": "user",
             "content": (
                 f"根据以下查询 '{query}' 的研究结果，提取关键学习点并提出"
                 "后续问题。每条学习点都应尽可能附上来源 URL 引用。\n\n"
                 "只返回一个 JSON 对象，使用以下精确结构：\n"
                 '{"learnings": [{"insight": "<见解>", "sourceUrl": "<url 或空字符串>"}], '
                 '"followUpQuestions": ["<问题 1>", "<问题 2>"]}\n\n'
                 f"研究结果：\n{context}"
             )}
        ]

        gateway = ModelGateway(self.researcher.cfg, events=None)
        outcome = await gateway.text(
            ModelTier.STRATEGIC,
            messages,
            purpose="deep_research.results",
            llm_provider=self.researcher.cfg.strategic_llm_provider,
            model=self.researcher.cfg.strategic_llm_model,
            temperature=0.4,
            reasoning_effort=ReasoningEfforts.High.value,
        )
        if not outcome.ok:
            raise RuntimeError(
                f"未能从 {self.researcher.cfg.strategic_llm_provider} API 获取响应"
            )
        response = outcome.text

        return parse_research_results_response(response, num_learnings)

    async def deep_research(
            self,
            query: str,
            breadth: int,
            depth: int,
            on_progress=None
    ) -> Dict[str, Any]:
        """递归执行一层深度研究（M5：累加器收敛到共享账本）。

        学习点/引用经账本 note_learning()（幂等，替代旧的跨层 dict 传递与
        set 去重）；已访问 URL 经 record_visit()；追问经 add_open_question()。
        返回值只剩本层的 context 与 sources。
        """
        ledger = self.researcher.research_context
        events = get_event_bus_for(self.researcher)
        events.progress(
            "deep_research",
            f"\n📊 深度研究：depth={depth}, breadth={breadth}, query={query[:100]}...",
        )

        progress = ResearchProgress(depth, breadth)

        if on_progress:
            on_progress(progress)

        # 生成搜索查询
        events.progress("deep_research", f"🔎 正在生成 {breadth} 条搜索查询……")
        serp_queries = await self.generate_search_queries(query, num_queries=breadth)
        events.progress(
            "deep_research",
            f"✅ 已生成 {len(serp_queries)} 条查询：{[q['query'] for q in serp_queries]}",
        )
        progress.total_queries = len(serp_queries)
        if not serp_queries:
            logger.warning("深度研究未生成任何搜索查询，停止继续下探。")
            return {'context': [], 'sources': []}

        all_context = []
        all_sources = []

        # 按并发上限处理查询
        semaphore = asyncio.Semaphore(self.concurrency_limit)

        async def process_query(serp_query: Dict[str, str]) -> Optional[Dict[str, Any]]:
            async with semaphore:
                try:
                    progress.current_query = serp_query['query']
                    if on_progress:
                        on_progress(progress)

                    from .. import GPTResearcher
                    researcher = GPTResearcher(
                        query=serp_query['query'],
                        report_type=ReportType.ResearchReport.value,
                        report_source=ReportSource.Web.value,
                        tone=self.tone,
                        parent_query=getattr(self.researcher, "query", ""),
                        websocket=self.websocket,
                        config_path=self.config_path,
                        headers=self.headers,
                        visited_urls=self.visited_urls,
                        # 将 MCP 配置传递给嵌套研究者
                        mcp_configs=self.researcher.mcp_configs,
                        mcp_strategy=self.researcher.mcp_strategy
                    )
                    # 嵌套研究者不读写长期记忆；顶层由 DeepResearchSkill.run 负责
                    researcher._memory_is_sub_research = True

                    # 执行研究
                    context = await researcher.conduct_research()

                    # 获取结果与已访问 URL
                    visited = researcher.visited_urls
                    sources = researcher.research_sources

                    # 处理结果，提取要点与引用
                    results = await self.process_research_results(
                        query=serp_query['query'],
                        context=context
                    )

                    # 更新进度
                    progress.completed_queries += 1
                    progress.current_breadth += 1
                    if on_progress:
                        on_progress(progress)

                    return {
                        'visited_urls': list(visited),
                        'followUpQuestions': results['followUpQuestions'],
                        'researchGoal': serp_query['researchGoal'],
                        'learnings': results['learnings'],
                        'citations': results['citations'],
                        'context': "\n".join(context) if isinstance(context, list) else (context or ""),
                        'sources': sources if sources else []
                    }

                except Exception as e:
                    import traceback
                    error_details = traceback.format_exc()
                    logger.error(f"处理查询“{serp_query['query']}”时出错：{str(e)}")
                    logger.error("深度研究出错：%s\n%s", str(e), error_details)
                    return None

        # 按上限并发处理查询
        tasks = [process_query(query) for query in serp_queries]
        results = await asyncio.gather(*tasks)
        results = [r for r in results if r is not None]

        # 根据成功的查询数更新广度进度
        progress.current_breadth = len(results)
        if on_progress:
            on_progress(progress)

        # #1579：若该层所有分支均失败（API key 错误、断网、
        # 检索器故障等），则直接停止，而不是从空的目标/空要点中
        # 无限生成后续问题。
        if not results:
            logger.warning(
                "深度研究在 depth=%s 未获得成功的查询结果，停止继续下探。",
                depth,
            )
            events.progress(
                "deep_research",
                f"\n深度研究：depth={depth} 未获得成功结果，停止以避免无限运行。",
            )
            return {'context': [], 'sources': []}

        # 汇总所有结果：学习点/引用/URL 入账本，上下文与来源保留在层内
        for result in results:
            for learning in result['learnings']:
                ledger.note_learning(learning, result['citations'].get(learning) or None)
            ledger.record_visit(result['visited_urls'])
            for question in result['followUpQuestions']:
                ledger.add_open_question(question)
            if result['context']:
                # 使用 extend 而非 append：CURATE_SOURCES=True 时 result['context'] 是
                # List[dict]。append() 会把它嵌成单个元素，导致后续
                # "\n".join() 报 "expected str instance, dict found"。
                ctx = result['context']
                if isinstance(ctx, list):
                    all_context.extend(ctx)
                else:
                    all_context.append(ctx)
            if result['sources']:
                all_sources.extend(result['sources'])

            # 若需要继续深入
            if depth > 1:
                new_breadth = max(2, breadth // 2)
                new_depth = depth - 1
                progress.current_depth += 1

                # 根据研究目标与追问问题构造下一轮查询
                next_query = f"""
                上一轮研究目标：{result['researchGoal']}
                后续问题：{' '.join(result['followUpQuestions'])}
                """

                # 递归研究（累加器已在账本中，无需再跨层传递）
                deeper_results = await self.deep_research(
                    query=next_query,
                    breadth=new_breadth,
                    depth=new_depth,
                    on_progress=on_progress
                )

                if deeper_results.get('context'):
                    all_context.extend(deeper_results['context'])
                if deeper_results.get('sources'):
                    all_sources.extend(deeper_results['sources'])

        # 更新类级统计
        self.context.extend(all_context)
        self.research_sources.extend(all_sources)

        # 裁剪上下文以控制在 token 预算内（M2：token 精确，取代失效的词数裁剪）
        trimmed_context = _trim_context_items(
            all_context,
            int(getattr(self.researcher.cfg, "deep_research_max_context_tokens", 0) or 0)
            or _DEFAULT_CONTEXT_TOKEN_BUDGET,
        )
        logger.info(f"为满足 token 预算，已将上下文从 {len(all_context)} 项裁剪到 {len(trimmed_context)} 项")

        return {
            'context': trimmed_context,
            'sources': all_sources
        }

    """
    深度研究的总入口：先生成追问并统一以「自动继续研究」作答，拼成扩展查询，
    再递归执行 deep_research，最后把学习点、引用与上下文裁剪后写回
    researcher.context / visited_urls / research_sources。
    调用方是 GPTResearcher._handle_deep_research（DeepResearch 报告类型）。
    它不生成报告正文——返回的是上下文字符串，报告仍由后续 write_report 完成。
    """
    async def run(self, on_progress=None) -> str:
        """执行深度研究并返回汇总上下文（不生成报告正文）。"""
        get_event_bus_for(self.researcher).progress(
            "deep_research",
            f"\n🔍 深度研究：开始，breadth={self.breadth}，depth={self.depth}，concurrency={self.concurrency_limit}",
        )
        start_time = time.time()

        conductor = self.researcher.research_conductor
        await conductor._recall_memory()

        # 记录初始成本
        initial_costs = self.researcher.get_costs()

        follow_up_questions = await self.generate_research_plan(self.researcher.query)
        answers = ["自动继续研究"] * len(follow_up_questions)

        qa_pairs = [f"问：{q}\n答：{a}" for q, a in zip(follow_up_questions, answers)]
        combined_query = f"""
        初始查询：{self.researcher.query}\n后续问题与回答：\n
        """ + "\n".join(qa_pairs)

        results = await self.deep_research(
            query=combined_query,
            breadth=self.breadth,
            depth=self.depth,
            on_progress=on_progress
        )

        # 深度研究结束后获取成本
        research_costs = self.researcher.get_costs() - initial_costs

        # 若有日志处理器则记录研究成本
        if self.researcher.log_handler:
            await self.researcher._log_event("research", step="deep_research_costs", details={
                "research_costs": research_costs,
                "total_costs": self.researcher.get_costs()
            })

        # 准备带引用的上下文（M5：学习点/引用在账本中，幂等去重由 note_learning 保证）
        ledger = self.researcher.research_context
        context_with_citations = []
        for learning in ledger.state.learnings:
            if learning.citation_url:
                context_with_citations.append(f"{learning.text} [Source: {learning.citation_url}]")
            else:
                context_with_citations.append(learning.text)

        # 加入所有研究上下文
        if results.get('context'):
            context_with_citations.extend(results['context'])

        # 按 token 预算裁剪最终上下文（M2：token 精确，取代失效的词数裁剪）
        final_context = _trim_context_items(
            context_with_citations,
            int(getattr(self.researcher.cfg, "deep_research_max_context_tokens", 0) or 0)
            or _DEFAULT_CONTEXT_TOKEN_BUDGET,
        )

        # 设置增强后的上下文与已访问 URL
        self.researcher.research_context.set_result("\n".join(
            item if isinstance(item, str)
            else item.get("Content", str(item)) if isinstance(item, dict)
            else str(item)
            for item in final_context
        ))

        memory_free = self.researcher.research_context.text_view()
        prefixed = conductor._prefix_memory(memory_free)
        # 2026-12-27：与普通研究路径一致，本轮网页/文档证据做一次相关度排行。
        final_context_text = await conductor._rank_evidence_relevance(prefixed)
        if final_context_text != memory_free:
            self.researcher.research_context.set_result(final_context_text)
        await conductor._write_episodic_memory(
            memory_free,
            source_urls=_collect_deep_research_urls(
                results.get("sources"), self.researcher.visited_urls
            ),
        )
        # 已访问 URL：嵌套研究者与父实例共享同一个 set 对象（原地更新），无需再赋值

        # 设置研究来源
        if results.get('sources'):
            self.researcher.research_sources = results['sources']

        # 记录总执行时间
        end_time = time.time()
        execution_time = timedelta(seconds=end_time - start_time)
        logger.info(f"研究总执行时间：{execution_time}")
        logger.info(f"研究总费用：${research_costs:.2f}")

        # 返回上下文——报告不在此生成，交由主智能体完成
        return self.researcher.context