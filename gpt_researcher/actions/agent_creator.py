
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
    query = f"{parent_query} - {query}" if parent_query else f"{query}"
    response = None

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
        except Exception:  # noqa: BLE001
            return None
    return None


async def handle_json_error(response: str | None):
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
    if not response:
        return None
    json_match = re.search(r"{.*}", response, re.DOTALL)
    if json_match:
        return json_match.group(0)
    return None
