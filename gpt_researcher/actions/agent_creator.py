"""GPT Researcher 的智能体创建与选择工具。

本模块提供根据查询类型自动选择并配置合适研究智能体的函数。
"""

import json
import logging
import re

import json_repair

from ..prompts import PromptFamily
from ..tools.model_gateway import ModelGateway, ModelTier

logger = logging.getLogger(__name__)

DEFAULT_AGENT_NAME = "默认智能体"
DEFAULT_ROLE_PROMPT = (
    "你是一名具有批判性思维的 AI 研究助理。你的唯一目标是根据给定文本撰写结构良好、客观、具有批判性且广受认可的报告。"
)


async def choose_agent(
    query,
    cfg,
    parent_query=None,
    cost_callback: callable = None,
    headers=None,
    prompt_family: type[PromptFamily] | PromptFamily = PromptFamily,
    **kwargs
):
    """
    自动选择智能体
    Args:
        parent_query: 某些情况下研究是针对主查询的某个子主题开展的。
            父查询能让智能体了解主上下文，以便更好地推理。
        query: 原始查询
        cfg: 配置
        cost_callback: 用于统计 LLM 成本的回调
        prompt_family: 提示词家族

    Returns:
        agent: 智能体名称
        agent_role_prompt: 智能体角色提示词
    """
    query = f"{parent_query} - {query}" if parent_query else f"{query}"
    response = None  # 初始化 response，确保其已定义

    gateway = ModelGateway(cfg, events=None)
    try:
        outcome = await gateway.text(
            ModelTier.SMART,
            [
                {"role": "system", "content": f"{prompt_family.auto_agent_instructions()}"},
                {"role": "user", "content": f"task: {query}"},
            ],
            purpose="agent.select_role",
            model=cfg.smart_llm_model,
            temperature=0.15,
            llm_provider=cfg.smart_llm_provider,
            llm_kwargs=cfg.llm_kwargs,
            cost_callback=cost_callback,
            **kwargs
        )
        response = outcome.text if outcome.ok else None

        agent_dict = json.loads(response)
        return agent_dict["server"], agent_dict["agent_role_prompt"]

    except Exception as e:
        return await handle_json_error(response)


def _coerce_agent_dict(value, *, max_string_unwraps: int = 2):
    """把解析结果规范化为角色字典：最多解开 max_string_unwraps 层字符串包裹（直接传入时计层）；

    handle_json_error 会先经 json_repair 解析一次，因此整体可处理两层 JSON 字符串包裹。
    字段须为非空字符串（去空白后非空）。
    """
    current = value
    for depth in range(max_string_unwraps + 1):
        if isinstance(current, dict):
            server = current.get("server")
            role = current.get("agent_role_prompt")
            if (
                isinstance(server, str)
                and server.strip()
                and isinstance(role, str)
                and role.strip()
            ):
                return current
            return None
        if not isinstance(current, str):
            return None
        if depth >= max_string_unwraps:
            return None
        try:
            current = json_repair.loads(current)
        except Exception:  # noqa: BLE001 —— 解不开字符串时交给后续兜底
            return None
    return None


async def handle_json_error(response: str | None):
    """处理 LLM 响应中的 JSON 解析错误。

    当 JSON 格式异常时，使用 json_repair 和正则提取作为兜底，
    尽量恢复出智能体信息。

    Args:
        response: 初次 JSON 解析失败的 LLM 响应字符串。

    Returns:
        (agent_name, agent_role_prompt) 元组。若所有解析尝试都失败，
        则返回默认智能体。
    """
    try:
        parsed = json_repair.loads(response)
        agent_dict = _coerce_agent_dict(parsed)
        if agent_dict is not None:
            return agent_dict["server"], agent_dict["agent_role_prompt"]
    except Exception as e:
        error_type = type(e).__name__
        error_msg = str(e)
        logger.warning(
            f"使用 json_repair 解析智能体 JSON 失败：{error_type}: {error_msg}",
            exc_info=True
        )
        if response:
            logger.debug(f"解析失败的 LLM 响应：{response[:500]}...")

    json_string = extract_json_with_regex(response)
    if json_string:
        try:
            json_data = _coerce_agent_dict(json.loads(json_string))
            if json_data is not None:
                return json_data["server"], json_data["agent_role_prompt"]
        except json.JSONDecodeError as e:
            logger.warning(
                f"从正则提取结果中解析 JSON 失败：{str(e)}",
                exc_info=True
            )

    logger.info("LLM 响应中未找到有效 JSON，回退到默认智能体。")
    return DEFAULT_AGENT_NAME, DEFAULT_ROLE_PROMPT


def extract_json_with_regex(response: str | None) -> str | None:
    """使用正则从字符串中提取 JSON 对象。

    尝试在响应字符串中找到第一个 JSON 对象。

    Args:
        response: 待搜索 JSON 内容的字符串。

    Returns:
        找到时返回提取出的 JSON 字符串，否则返回 None。
    """
    if not response:
        return None
    # 贪婪匹配 ``{.*}``，使匹配范围从第一个 ``{`` 一直到响应中最后一个 ``}``，
    # 从而捕获完整对象。非贪婪的 ``{.*?}`` 会在第一个 ``}`` 处停止，
    # 导致多字段对象，或字符串值中包含 ``}``（例如 agent_role_prompt 里
    # 提到 "{markets}"）时被截断成非法 JSON。
    json_match = re.search(r"{.*}", response, re.DOTALL)
    if json_match:
        return json_match.group(0)
    return None
