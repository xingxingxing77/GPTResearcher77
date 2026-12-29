import asyncio
import hashlib
import re
import time
from typing import List, Dict, Set, Optional, Any
from fastapi import WebSocket

from gpt_researcher import GPTResearcher
from gpt_researcher.actions.report_generation import prepare_report_context
from gpt_researcher.context.renderer import append_numbered_references


class DetailedReport:
    def __init__(
        self,
        query: str,
        report_type: str,
        report_source: str,
        source_urls: List[str] = [],
        document_urls: List[str] = [],
        query_domains: List[str] = [],
        config_path: str = None,
        tone: Any = "",
        websocket: WebSocket = None,
        subtopics: List[Dict] = [],
        headers: Optional[Dict] = None,
        complement_source_urls: bool = False,
        mcp_configs=None,
        mcp_strategy=None,
        max_search_results=None,
        session_reuse=None,
    ):
        self.query = query
        self.report_type = report_type
        self.report_source = report_source
        self.source_urls = source_urls
        self.document_urls = document_urls
        self.query_domains = query_domains
        self.config_path = config_path
        self.tone = tone
        self.websocket = websocket
        self.subtopics = subtopics
        self.headers = headers or {}
        self.complement_source_urls = complement_source_urls
        self.max_search_results = max_search_results
        
        self.research_id = self._generate_research_id(query)
        
        gpt_researcher_params = {
            "query": self.query,
            "query_domains": self.query_domains,
            "report_type": "research_report",
            "report_source": self.report_source,
            "source_urls": self.source_urls,
            "document_urls": self.document_urls,
            "config_path": self.config_path,
            "tone": self.tone,
            "websocket": self.websocket,
            "headers": self.headers,
            "complement_source_urls": self.complement_source_urls,
        }

        if mcp_configs is not None:
            gpt_researcher_params["mcp_configs"] = mcp_configs
        if mcp_strategy is not None:
            gpt_researcher_params["mcp_strategy"] = mcp_strategy
        if session_reuse is not None:
            gpt_researcher_params["session_reuse"] = session_reuse

        self.gpt_researcher = GPTResearcher(**gpt_researcher_params)

        if max_search_results is not None:
            self.gpt_researcher.cfg.max_search_results_per_query = int(max_search_results)
        self.existing_headers: List[Dict] = []
        self.global_context: List[str] = []
        self.global_written_sections: List[str] = []
        self.global_urls: Set[str] = set(
            self.source_urls) if self.source_urls else set()

    def _generate_research_id(self, query: str) -> str:
        timestamp = str(int(time.time()))
        query_hash = hashlib.md5(query.encode()).hexdigest()[:8]
        return f"detailed_{timestamp}_{query_hash}"

    def _render_sources(self, context, cfg) -> List[tuple[str, str]]:
        return prepare_report_context(context, cfg).sources

    @staticmethod
    def _remap_citations(report: str, mapping: Dict[int, int]) -> str:
        if not report or not mapping:
            return report
        return re.sub(
            r"\[(\d+)\](?!\()",
            lambda match: f"[{mapping.get(int(match.group(1)), int(match.group(1)))}]",
            report,
        )

    @staticmethod
    def _build_global_sources(
        source_groups: List[List[tuple[str, str]]],
    ) -> tuple[List[tuple[str, str]], List[Dict[int, int]]]:
        global_sources: List[tuple[str, str]] = []
        seen: Dict[str, int] = {}
        mappings: List[Dict[int, int]] = []
        for sources in source_groups:
            mapping: Dict[int, int] = {}
            for local_number, (source, title) in enumerate(sources, start=1):
                if source:
                    key = source
                elif title:
                    key = f"title:{title}"
                else:
                    key = f"anonymous:{len(global_sources) + 1}"
                global_number = seen.get(key)
                if global_number is None:
                    global_number = len(global_sources) + 1
                    seen[key] = global_number
                    global_sources.append((source, title))
                mapping[local_number] = global_number
            mappings.append(mapping)
        return global_sources, mappings

    @staticmethod
    def _strip_trailing_references(report: str) -> str:
        if not report:
            return report
        return re.sub(
            r"(?ims)\n#{1,3}\s+(?:references|参考文献|参考来源)\s*\n.*\Z",
            "",
            report,
        ).rstrip()

    """
    详细报告的总流程：先跑主研究并保存全局上下文/URL，再让 LLM 拆子主题，
    用主上下文写引言，逐个子主题生成章节，最后拼目录 + 结论 + 参考文献。
    它不是 basic_report.run 的加长版：引言只在最前面写一次，
    章节正文由每个子研究者独立产出，再按顺序拼进报告。
    """
    async def run(self) -> str:
        await self._initial_research()
        subtopics = await self._get_all_subtopics()
        report_introduction = await self.gpt_researcher.write_introduction()
        introduction_sources = self._render_sources(
            self.gpt_researcher.context, self.gpt_researcher.cfg
        )
        subtopic_reports = await self._generate_subtopic_reports(subtopics)
        self.gpt_researcher.visited_urls.update(self.global_urls)
        report = await self._construct_detailed_report(
            report_introduction, introduction_sources, subtopic_reports
        )
        return report

    async def _initial_research(self) -> None:
        await self.gpt_researcher.conduct_research()
        self.global_context = self.gpt_researcher.context
        self.global_urls = self.gpt_researcher.visited_urls

    async def _get_all_subtopics(self) -> List[Dict]:
        subtopics_data = await self.gpt_researcher.get_subtopics()

        all_subtopics = []
        if subtopics_data and subtopics_data.subtopics:
            for subtopic in subtopics_data.subtopics:
                all_subtopics.append({"task": subtopic.task})
        else:
            print(f"子主题数据格式异常：{subtopics_data}")

        return all_subtopics

    async def _generate_subtopic_reports(self, subtopics: List[Dict]) -> List[Dict[str, Any]]:
        subtopic_reports = []

        for subtopic in subtopics:
            result = await self._get_subtopic_report(subtopic)
            if result["report"]:
                subtopic_reports.append(result)

        return subtopic_reports

    def _hashable_context(self, input_context: List[str] | List[dict]):
        context_items = []
        
        for item in input_context:
            if isinstance(item, dict):
                title = item.get("title", "No title")
                content = item.get("body", item.get("content", ""))
                context_str = f"Title: {title}\nContent: {content}"
                context_items.append(context_str)
            else:
                context_items.append(str(item))
        
        return context_items

    """
    详细报告的单个章节流水线：为子主题新建一个 GPTResearcher，共享父研究的
    visited_urls、角色与 MCP 配置，先做该子主题研究，再生成草稿标题并据此
    找回已写章节做去重，最后写出章节正文。
    构造时塞入的 global_context 会被 conduct_research 的新研究结果整体覆盖，
    真正跨章节起作用的是 visited_urls、global_written_sections 与 existing_headers。
    它还会把本章节写回全局状态：追加已写章节、更新 global_context/global_urls、
    记录 existing_headers，供后续章节继续查重。
    """
    async def _get_subtopic_report(self, subtopic: Dict) -> Dict[str, Any]:
        current_subtopic_task = subtopic.get("task")
        subtopic_assistant = GPTResearcher(
            query=current_subtopic_task,
            query_domains=self.query_domains,
            report_type="subtopic_report",
            report_source=self.report_source,
            websocket=self.websocket,
            headers=self.headers,
            parent_query=self.query,
            subtopics=self.subtopics,
            visited_urls=self.global_urls,
            agent=self.gpt_researcher.agent,
            role=self.gpt_researcher.role,
            tone=self.tone,
            complement_source_urls=self.complement_source_urls,
            source_urls=self.source_urls,
            mcp_configs=self.gpt_researcher.mcp_configs,
            mcp_strategy=self.gpt_researcher.mcp_strategy
        )

        if self.max_search_results is not None:
            subtopic_assistant.cfg.max_search_results_per_query = int(self.max_search_results)

        subtopic_assistant.research_context.set_result(list(set(self._hashable_context(self.global_context))))
        await subtopic_assistant.conduct_research()

        draft_section_titles = await subtopic_assistant.get_draft_section_titles(current_subtopic_task)

        if not isinstance(draft_section_titles, str):
            draft_section_titles = str(draft_section_titles)

        parse_draft_section_titles = self.gpt_researcher.extract_headers(draft_section_titles)
        parse_draft_section_titles_text = [header.get(
            "text", "") for header in parse_draft_section_titles]

        relevant_contents = await subtopic_assistant.get_similar_written_contents_by_draft_section_titles(
            current_subtopic_task, parse_draft_section_titles_text, self.global_written_sections
        )

        subtopic_report = await subtopic_assistant.write_report(
            existing_headers=self.existing_headers,
            relevant_written_contents=relevant_contents,
        )

        self.global_written_sections.extend(self.gpt_researcher.extract_sections(subtopic_report))
        self.global_context = list(set(self._hashable_context(subtopic_assistant.context)))
        self.global_urls.update(subtopic_assistant.visited_urls)

        self.existing_headers.append({
            "subtopic task": current_subtopic_task,
            "headers": self.gpt_researcher.extract_headers(subtopic_report),
        })

        sources = self._render_sources(subtopic_assistant.context, subtopic_assistant.cfg)
        return {"topic": subtopic, "report": subtopic_report, "sources": sources}

    async def _construct_detailed_report(
        self,
        introduction: str,
        introduction_sources: List[tuple[str, str]],
        subtopic_reports: List[Dict[str, Any]],
    ) -> str:
        source_groups = [introduction_sources] + [
            item.get("sources", []) for item in subtopic_reports
        ]
        global_sources, mappings = self._build_global_sources(source_groups)

        introduction = self._strip_trailing_references(
            self._remap_citations(introduction, mappings[0])
        )
        report_body = "\n\n\n".join(
            self._strip_trailing_references(
                self._remap_citations(item["report"], mapping)
            )
            for item, mapping in zip(subtopic_reports, mappings[1:])
        )

        toc = self.gpt_researcher.table_of_contents(report_body)
        conclusion = self._strip_trailing_references(
            await self.gpt_researcher.write_report_conclusion(report_body)
        )
        report = f"{introduction}\n\n{toc}\n\n{report_body}\n\n{conclusion}"

        cited = {int(number) for number in re.findall(r"\[(\d+)\](?!\()", report)}
        if any(1 <= number <= len(global_sources) for number in cited):
            return append_numbered_references(report, global_sources)
        return self.gpt_researcher.add_references(
            report, self.gpt_researcher.visited_urls
        )
