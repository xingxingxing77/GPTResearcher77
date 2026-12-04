"""GPT Researcher 的报告生成工序。

本模块提供 ReportGenerator 类，负责报告撰写，包括引言、结论与子主题管理。
"""

import json
from typing import Dict, Optional

from ..actions import (
    generate_draft_section_titles,
    generate_report,
    stream_output,
    write_conclusion,
    write_report_introduction,
)
from ..utils.llm import construct_subtopics


class ReportGenerator:
    """基于研究数据生成报告。

    该类负责报告生成的各个方面，包括撰写引言、结论以及管理报告结构。

    Attributes:
        researcher: 所属的 GPTResearcher 实例。
        research_params: 用于报告生成的参数字典。
    """

    def __init__(self, researcher):
        """初始化 ReportGenerator。

        Args:
            researcher: 拥有该生成器的 GPTResearcher 实例。
        """
        self.researcher = researcher
        self.research_params = {
            "query": self.researcher.query,
            "agent_role_prompt": self.researcher.cfg.agent_role or self.researcher.role,
            "report_type": self.researcher.report_type,
            "report_source": self.researcher.report_source,
            "tone": self.researcher.tone,
            "websocket": self.researcher.websocket,
            "cfg": self.researcher.cfg,
            "headers": self.researcher.headers,
        }

    """
    写当前研究任务的报告正文：先把已选图片推送给前端，再把上下文交给
    actions.generate_report 组装提示词并调用 LLM，是 write_report 链路的最后一跳。
    调用方包括 GPTResearcher.write_report、详细报告的子主题撰写以及各类示例/评测脚本。
    注意上下文为空时它不会调用 LLM，而是直接返回一段「未收集到来源」的拒答文案，
    避免生成看似有据可查的空报告。
    """
    async def write_report(self, existing_headers: list = [], relevant_written_contents: list = [], ext_context=None, custom_prompt="", available_images: list = None) -> str:
        """
        撰写报告正文；上下文为空时直接返回拒答文案而不调用 LLM。

        Args:
            existing_headers (list): 已有标题列表。
            relevant_written_contents (list): 相关已写内容列表。
            ext_context (Optional): 外部上下文（如果有）。
            custom_prompt (str): 报告的自定义提示词。
            available_images (list): 可嵌入的预生成图片。

        Returns:
            str: 生成的报告。
        """
        available_images = available_images or []
        
        # 在写报告之前先发送已选图片
        research_images = self.researcher.get_research_images()
        if research_images:
            await stream_output(
                "images",
                "selected_images",
                json.dumps(research_images),
                self.researcher.websocket,
                True,
                research_images
            )

        context = ext_context or self.researcher.context

        # 避免凭空编造报告：若未采集到任何研究内容
        # （所有检索器都返回空/被拦截/被限流），不要默默写出一份看似有据可查的报告，
        # 而是明确拒答，让问题可见。
        _ctx = "\n".join(context) if isinstance(context, list) else str(context or "")
        if not _ctx.strip():
            return (
                f'未能为“{self.researcher.query}”收集到任何来源材料。'
                "没有检索到任何来源（搜索可能没有结果，或请求被拦截），"
                "因此无法生成一份可靠、有出处的研究报告。"
            )
        
        # 记录图片可用情况
        if available_images and self.researcher.verbose:
            await stream_output(
                "logs",
                "images_available",
                f"🖼️ 有 {len(available_images)} 张预生成图片可嵌入报告",
                self.researcher.websocket,
            )
        
        if self.researcher.verbose:
            await stream_output(
                "logs",
                "writing_report",
                f"✍️ 正在为《{self.researcher.query}》撰写报告……",
                self.researcher.websocket,
            )

        report_params = self.research_params.copy()
        if not report_params["agent_role_prompt"]:
            report_params["agent_role_prompt"] = self.researcher.cfg.agent_role or self.researcher.role
        report_params["context"] = context
        report_params["custom_prompt"] = custom_prompt
        report_params["available_images"] = available_images  # 传入预生成的图片

        if self.researcher.report_type == "subtopic_report":
            report_params.update({
                "main_topic": self.researcher.parent_query,
                "existing_headers": existing_headers,
                "relevant_written_contents": relevant_written_contents,
                "cost_callback": self.researcher.add_costs,
            })
        else:
            report_params["cost_callback"] = self.researcher.add_costs

        report = await generate_report(**report_params, **self.researcher.kwargs)

        # plan/65 r2：确定性追加"未覆盖/未完成方面"声明（不调 LLM、不改报告提示词）；
        # 只列方面原文与原因，不列答案，判分器把该小节排除出 S4。
        try:
            cfg = self.researcher.cfg
            if getattr(cfg, "working_memory_ledger", False) and getattr(
                cfg, "working_memory_plan_coverage", True
            ):
                declaration = self.researcher.research_context.coverage_declaration()
                if declaration and report:
                    report = report.rstrip() + "\n\n" + declaration + "\n"
        except Exception:
            pass

        if self.researcher.verbose:
            await stream_output(
                "logs",
                "report_written",
                f"📝 已完成《{self.researcher.query}》的报告撰写",
                self.researcher.websocket,
            )

        return report

    async def write_report_conclusion(self, report_content: str) -> str:
        """
        为报告撰写结论。

        Args:
            report_content (str): 报告内容。

        Returns:
            str: 生成的结论。
        """
        if self.researcher.verbose:
            await stream_output(
                "logs",
                "writing_conclusion",
                f"✍️ 正在为《{self.researcher.query}》撰写结论……",
                self.researcher.websocket,
            )

        conclusion = await write_conclusion(
            query=self.researcher.query,
            context=report_content,
            config=self.researcher.cfg,
            agent_role_prompt=self.researcher.cfg.agent_role or self.researcher.role,
            cost_callback=self.researcher.add_costs,
            websocket=self.researcher.websocket,
            prompt_family=self.researcher.prompt_family,
            **self.researcher.kwargs
        )

        if self.researcher.verbose:
            await stream_output(
                "logs",
                "conclusion_written",
                f"📝 已完成《{self.researcher.query}》的结论撰写",
                self.researcher.websocket,
            )

        return conclusion

    async def write_introduction(self):
        """撰写报告的引言部分。"""
        if self.researcher.verbose:
            await stream_output(
                "logs",
                "writing_introduction",
                f"✍️ 正在为《{self.researcher.query}》撰写引言……",
                self.researcher.websocket,
            )

        introduction = await write_report_introduction(
            query=self.researcher.query,
            context=self.researcher.context,
            agent_role_prompt=self.researcher.cfg.agent_role or self.researcher.role,
            config=self.researcher.cfg,
            websocket=self.researcher.websocket,
            cost_callback=self.researcher.add_costs,
            prompt_family=self.researcher.prompt_family,
            **self.researcher.kwargs
        )

        if self.researcher.verbose:
            await stream_output(
                "logs",
                "introduction_written",
                f"📝 已完成《{self.researcher.query}》的引言撰写",
                self.researcher.websocket,
            )

        return introduction

    async def get_subtopics(self):
        """获取研究的子主题。"""
        if self.researcher.verbose:
            await stream_output(
                "logs",
                "generating_subtopics",
                f"🌳 正在为《{self.researcher.query}》生成子主题……",
                self.researcher.websocket,
            )

        subtopics = await construct_subtopics(
            task=self.researcher.query,
            data=self.researcher.context,
            config=self.researcher.cfg,
            subtopics=self.researcher.subtopics,
            prompt_family=self.researcher.prompt_family,
            **self.researcher.kwargs
        )

        if self.researcher.verbose:
            await stream_output(
                "logs",
                "subtopics_generated",
                f"📊 已完成《{self.researcher.query}》的子主题生成",
                self.researcher.websocket,
            )

        return subtopics

    async def get_draft_section_titles(self, current_subtopic: str):
        """为报告生成草稿章节标题。"""
        if self.researcher.verbose:
            await stream_output(
                "logs",
                "generating_draft_sections",
                f"📑 正在为《{self.researcher.query}》生成草稿章节标题……",
                self.researcher.websocket,
            )

        draft_section_titles = await generate_draft_section_titles(
            query=self.researcher.query,
            current_subtopic=current_subtopic,
            context=self.researcher.context,
            role=self.researcher.cfg.agent_role or self.researcher.role,
            websocket=self.researcher.websocket,
            config=self.researcher.cfg,
            cost_callback=self.researcher.add_costs,
            prompt_family=self.researcher.prompt_family,
            **self.researcher.kwargs
        )

        if self.researcher.verbose:
            await stream_output(
                "logs",
                "draft_sections_generated",
                f"🗂️ 已完成《{self.researcher.query}》的草稿章节标题生成",
                self.researcher.websocket,
            )

        return draft_section_titles
