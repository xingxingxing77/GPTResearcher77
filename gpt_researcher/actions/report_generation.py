import asyncio
import re
from typing import List, Dict, Any
from ..config.config import Config
from ..context.renderer import (
    CONTEXT_DATA_DECLARATION,
    CONTEXT_OUTPUT_RULE,
    append_numbered_references,
    render_evidence,
)
from ..events import EventKind, get_event_bus
from ..tools.model_gateway import ModelGateway, ModelTier
from ..utils.logger import get_formatted_logger
from ..utils.logging_config import get_task_json_handler
from ..prompts import PromptFamily, get_prompt_by_report_type
from ..utils.enum import Tone

logger = get_formatted_logger()

_RETURN_GENERATION_FAILURE_NOTICE = True

_GENERATION_FAILURE_NOTICE_RE = re.compile(
    r"^未能为“.+”生成报告正文：写作模型两次都没有返回内容。"
    r"本次研究已收集 \d+ 条来源，可以直接重试。$",
    re.DOTALL,
)


def _generation_failure_notice(query: str, source_count: int) -> str:
    return (
        f"未能为“{query}”生成报告正文：写作模型两次都没有返回内容。"
        f"本次研究已收集 {source_count} 条来源，可以直接重试。"
    )


def _is_generation_failure_notice(text: str) -> bool:
    return isinstance(text, str) and bool(
        _GENERATION_FAILURE_NOTICE_RE.fullmatch(text.strip())
    )


def prepare_report_context(context, cfg):
    context_str = (
        "\n".join(str(item) for item in context)
        if isinstance(context, list)
        else str(context or "")
    )
    return render_evidence(
        context_str,
        max_context_tokens=int(getattr(cfg, "max_context_tokens", 0) or 0),
        source_type="web",
    )


def _prepare_report_context(
    context, cfg, *, purpose: str
) -> tuple[str, list[tuple[str, str]]]:
    rendered = prepare_report_context(context, cfg)
    event_sink = getattr(get_task_json_handler(), "log_event", None)
    if callable(event_sink):
        try:
            event_sink("context.render", {
                "purpose": purpose,
                "entries": rendered.entries,
                "tokens_used": rendered.tokens_used,
                "dropped": len(rendered.dropped),
                "truncated": rendered.truncated,
            })
        except Exception as exc:
            logger.warning("context.render trace 写出失败（已忽略）：%s", exc)
    return rendered.text, rendered.sources


async def write_report_introduction(
    query: str,
    context: str,
    agent_role_prompt: str,
    config: Config,
    websocket=None,
    cost_callback: callable = None,
    prompt_family: type[PromptFamily] | PromptFamily = PromptFamily,
    **kwargs
) -> str:
    try:
        rendered_text, _ = _prepare_report_context(context, config, purpose="introduction")
        gateway = ModelGateway(config, events=None)
        outcome = await gateway.text(
            ModelTier.SMART,
            [
                {"role": "system", "content": f"{agent_role_prompt}"},
                {"role": "user", "content": prompt_family.generate_report_introduction(
                    question=query,
                    research_summary=rendered_text,
                    language=config.language
                )},
            ],
            purpose="report.introduction",
            model=config.smart_llm_model,
            temperature=0.25,
            llm_provider=config.smart_llm_provider,
            stream=True,
            websocket=websocket,
            max_tokens=config.smart_token_limit,
            llm_kwargs=config.llm_kwargs,
            cost_callback=cost_callback,
            **kwargs
        )
        if not outcome.ok:
            logger.error(
                f"生成报告引言时出错：{outcome.error_type or outcome.reason}"
            )
            return ""
        return outcome.text
    except Exception as e:
        logger.error(f"生成报告引言时出错：{e}")
    return ""


async def write_conclusion(
    query: str,
    context: str,
    agent_role_prompt: str,
    config: Config,
    websocket=None,
    cost_callback: callable = None,
    prompt_family: type[PromptFamily] | PromptFamily = PromptFamily,
    **kwargs
) -> str:
    try:
        gateway = ModelGateway(config, events=None)
        outcome = await gateway.text(
            ModelTier.SMART,
            [
                {"role": "system", "content": f"{agent_role_prompt}"},
                {
                    "role": "user",
                    "content": prompt_family.generate_report_conclusion(query=query,
                                                                        report_content=context,
                                                                        language=config.language),
                },
            ],
            purpose="report.conclusion",
            model=config.smart_llm_model,
            temperature=0.25,
            llm_provider=config.smart_llm_provider,
            stream=True,
            websocket=websocket,
            max_tokens=config.smart_token_limit,
            llm_kwargs=config.llm_kwargs,
            cost_callback=cost_callback,
            **kwargs
        )
        if not outcome.ok:
            logger.error(f"撰写结论时出错：{outcome.error_type or outcome.reason}")
            return ""
        return outcome.text
    except Exception as e:
        logger.error(f"撰写结论时出错：{e}")
    return ""


async def summarize_url(
    url: str,
    content: str,
    role: str,
    config: Config,
    websocket=None,
    cost_callback: callable = None,
    **kwargs
) -> str:
    try:
        gateway = ModelGateway(config, events=None)
        outcome = await gateway.text(
            ModelTier.SMART,
            [
                {"role": "system", "content": f"{role}"},
                {"role": "user", "content": f"Summarize the following content from {url}:\n\n{content}"},
            ],
            purpose="report.summarize_url",
            model=config.smart_llm_model,
            temperature=0.25,
            llm_provider=config.smart_llm_provider,
            stream=True,
            websocket=websocket,
            max_tokens=config.smart_token_limit,
            llm_kwargs=config.llm_kwargs,
            cost_callback=cost_callback,
            **kwargs
        )
        if not outcome.ok:
            logger.error(f"总结 URL 时出错：{outcome.error_type or outcome.reason}")
            return ""
        return outcome.text
    except Exception as e:
        logger.error(f"总结 URL 时出错：{e}")
    return ""


"""
详细报告是按子话题逐个撰写的。本函数先让模型「预告」当前子话题打算用哪些章节标题，
调用方（detailed_report.py）再拿这批预告标题去和已写过的小节做相似匹配，捞回重复内容，
连同已有标题一起塞进写报告的提示词，约束模型「别复用这些标题、别重复这些内容」。
也就是说：这里的返回值不是报告正文的标题本身，而是子话题之间防重复用的「查重锚点」。
"""
async def generate_draft_section_titles(
    query: str,
    current_subtopic: str,
    context: str,
    role: str,
    config: Config,
    websocket=None,
    cost_callback: callable = None,
    prompt_family: type[PromptFamily] | PromptFamily = PromptFamily,
    **kwargs
) -> List[str]:
    try:
        gateway = ModelGateway(config, events=None)
        outcome = await gateway.text(
            ModelTier.SMART,
            [
                {"role": "system", "content": f"{role}"},
                {"role": "user", "content": prompt_family.generate_draft_titles_prompt(
                    current_subtopic, query, context)},
            ],
            purpose="report.section_titles",
            model=config.smart_llm_model,
            temperature=0.25,
            llm_provider=config.smart_llm_provider,
            stream=True,
            websocket=None,
            max_tokens=config.smart_token_limit,
            llm_kwargs=config.llm_kwargs,
            cost_callback=cost_callback,
            **kwargs
        )
        if not outcome.ok:
            logger.error(
                f"生成草稿章节标题时出错：{outcome.error_type or outcome.reason}"
            )
            return []
        return outcome.text.split("\n")
    except Exception as e:
        logger.error(f"生成草稿章节标题时出错：{e}")
    return []


"""
报告生成的实际执行者：根据 report_type / custom_prompt 选择提示词分支——
subtopic_report 注入已有标题与已写内容，custom_prompt 走用户自定义提示词，
其余走标准报告提示词；有预生成图片时再追加图片嵌入说明。
随后调用 smart LLM 流式生成正文；首次调用异常时会去掉 system 角色再试一次，
两次都失败则不抛异常、返回空字符串。
调用方是 ReportGenerator.write_report，正常返回值就是报告 markdown 正文。
"""
async def generate_report(
    query: str,
    context,
    agent_role_prompt: str,
    report_type: str,
    tone: Tone,
    report_source: str,
    websocket,
    cfg,
    main_topic: str = "",
    existing_headers: list = [],
    relevant_written_contents: list = [],
    cost_callback: callable = None,
    custom_prompt: str = "",
    headers=None,
    prompt_family: type[PromptFamily] | PromptFamily = PromptFamily,
    available_images: list = None,
    extra_system_instruction: str = "",
    **kwargs
):
    available_images = available_images or []
    generate_prompt = get_prompt_by_report_type(report_type, prompt_family)
    report = ""

    context, sources = _prepare_report_context(context, cfg, purpose="report")
    system_prefix = (
        f"{agent_role_prompt}\n\n{CONTEXT_DATA_DECLARATION}\n\n{CONTEXT_OUTPUT_RULE}"
    )
    if extra_system_instruction:
        system_prefix = f"{system_prefix}\n\n{extra_system_instruction}"

    if report_type == "subtopic_report":
        content = f"{generate_prompt(query, existing_headers, relevant_written_contents, main_topic, context, report_format=cfg.report_format, tone=tone, total_words=cfg.total_words, language=cfg.language)}"
    elif custom_prompt:
        content = f"{custom_prompt}\n\nContext: {context}"
    else:
        content = f"{generate_prompt(query, context, report_source, report_format=cfg.report_format, tone=tone, total_words=cfg.total_words, language=cfg.language)}"
    
    if available_images:
        images_info = "\n".join([
            f"- 图片 {i+1}: ![{img.get('title', img.get('alt_text', '插图'))}]({img['url']}) - {img.get('section_hint', '通用')}"
            for i, img in enumerate(available_images)
        ])
        content += f"""

可用图片：
你拥有以下预生成图片。请使用提供的精确 markdown 语法，将它们嵌入报告的相关章节：

{images_info}

请把每张图片单独放在相关章节标题或段落之后的一行。在所有能增加内容价值的地方使用可用图片。"""
    gateway = ModelGateway(cfg, events=None)
    outcome = await gateway.text(
        ModelTier.SMART,
        [
            {"role": "system", "content": system_prefix},
            {"role": "user", "content": content},
        ],
        purpose="report.write",
        model=cfg.smart_llm_model,
        temperature=0.35,
        llm_provider=cfg.smart_llm_provider,
        stream=True,
        websocket=websocket,
        max_tokens=cfg.smart_token_limit,
        llm_kwargs=cfg.llm_kwargs,
        cost_callback=cost_callback,
        **kwargs
    )
    if outcome.ok:
        report = outcome.text
    else:
        outcome = await gateway.text(
            ModelTier.SMART,
            [
                {"role": "user", "content": f"{system_prefix}\n\n{content}"},
            ],
            purpose="report.write",
            model=cfg.smart_llm_model,
            temperature=0.35,
            llm_provider=cfg.smart_llm_provider,
            stream=True,
            websocket=websocket,
            max_tokens=cfg.smart_token_limit,
            llm_kwargs=cfg.llm_kwargs,
            cost_callback=cost_callback,
            **kwargs
        )
        if outcome.ok:
            report = outcome.text
        else:
            logger.error("生成报告时出错：%s", outcome.error_type or outcome.reason)
            if _RETURN_GENERATION_FAILURE_NOTICE:
                report = _generation_failure_notice(query, len(sources))
                get_event_bus().emit(
                    EventKind.WARNING,
                    "report_generation_failed",
                    "报告正文两次都没有返回内容，已返回固定说明。",
                )

    if (
        report
        and report_type != "subtopic_report"
        and not _is_generation_failure_notice(report)
    ):
        report = append_numbered_references(report, sources)
    return report
