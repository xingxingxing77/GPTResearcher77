"""
GPT Researcher 的工具调用 LLM 工具

本模块基于 LangChain 的统一接口，提供与提供商无关的工具调用能力。
任何支持函数调用的 LLM 提供商都可以无缝使用这些工具。
"""

import asyncio
import logging
from typing import Any, Dict, List, Tuple, Callable, Optional
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from langchain_core.tools import tool

from .costs import calculate_llm_cost
from .llm import create_chat_completion

logger = logging.getLogger(__name__)


def _track_response_cost(
    *,
    llm_provider: str | None,
    model: str | None,
    input_payload: Any,
    response_message: Any,
    request_options: Dict[str, Any],
    cost_callback: Callable | None,
) -> None:
    if not cost_callback:
        return

    response_content = getattr(response_message, "content", "") or ""
    llm_costs = calculate_llm_cost(
        llm_provider=llm_provider,
        model=model,
        input_content=str(input_payload),
        output_content=str(response_content),
        response_metadata=getattr(response_message, "response_metadata", None),
        usage_metadata=getattr(response_message, "usage_metadata", None),
        request_options=request_options,
    )
    cost_callback(llm_costs)


async def create_chat_completion_with_tools(
    messages: List[Dict[str, str]],
    tools: List[Callable],
    model: str | None = None,
    temperature: float | None = 0.4,
    max_tokens: int | None = 4000,
    llm_provider: str | None = None,
    llm_kwargs: Dict[str, Any] | None = None,
    cost_callback: Callable = None,
    websocket: Any | None = None,
    **kwargs
) -> Tuple[str, List[Dict[str, Any]]]:
    """
    创建支持跨所有 LLM 提供商的工具调用聊天补全。
    
    该函数使用 LangChain 的 bind_tools() 以提供商无关的方式启用函数调用。
    AI 会自主决定何时以及如何使用工具。
    
    Args:
        messages: 包含 role 和 content 的聊天消息列表
        tools: LangChain 工具函数列表（用 @tool 装饰）
        model: 要使用的模型（来自配置）
        temperature: 生成温度
        max_tokens: 生成的最大 token 数
        llm_provider: LLM 提供商名称（来自配置）
        llm_kwargs: 其他 LLM 关键字参数
        cost_callback: 成本统计回调函数
        websocket: 可选的流式输出 websocket
        **kwargs: 其他参数
        
    Returns:
        (response_content, tool_calls_metadata) 元组
        
    Raises:
        Exception: 工具调用失败时，回退到不启用工具的普通补全
    """
    try:
        from ..llm_provider.generic.base import GenericLLMProvider
        
        # 使用配置创建 LLM 提供商
        provider_kwargs = {
            'model': model,
            **(llm_kwargs or {})
        }
        
        llm_provider_instance = GenericLLMProvider.from_provider(
            llm_provider, 
            **provider_kwargs
        )
        
        # 将消息转换为 LangChain 格式
        lc_messages = []
        for msg in messages:
            if msg["role"] == "system":
                lc_messages.append(SystemMessage(content=msg["content"]))
            elif msg["role"] == "user":
                lc_messages.append(HumanMessage(content=msg["content"]))
            elif msg["role"] == "assistant":
                lc_messages.append(AIMessage(content=msg["content"]))
        
        # 将工具绑定到 LLM —— 所有支持函数调用的 LangChain 提供商均适用
        llm_with_tools = llm_provider_instance.llm.bind_tools(tools)
        
        # 带工具调用 LLM —— 后续会处理完整对话流程
        logger.info(f"正在调用 LLM，可用工具 {len(tools)} 个")
        
        # 工具调用需要处理包含工具返回结果的完整对话
        from langchain_core.messages import ToolMessage
        
        # 首次调用 LLM
        response = await llm_with_tools.ainvoke(lc_messages)
        _track_response_cost(
            llm_provider=llm_provider,
            model=model,
            input_payload=lc_messages,
            response_message=response,
            request_options=provider_kwargs,
            cost_callback=cost_callback,
        )
        
        # 若产生工具调用则逐个处理
        tool_calls_metadata = []
        if hasattr(response, 'tool_calls') and response.tool_calls:
            logger.info(f"LLM 发起了 {len(response.tool_calls)} 次工具调用")
            
            # 将带工具调用的助手响应加入对话
            lc_messages.append(response)
            
            # 执行每个工具调用，并把结果加入对话
            for tool_call in response.tool_calls:
                tool_name = tool_call.get('name', 'unknown')
                tool_args = tool_call.get('args', {})
                tool_id = tool_call.get('id', '')
                
                logger.info(f"调用的工具：{tool_name}")
                if tool_args:
                    args_str = ", ".join([f"{k}={v}" for k, v in tool_args.items()])
                    logger.debug(f"工具参数：{args_str}")
                
                # 查找并执行工具
                tool_result = "工具执行失败"
                for tool in tools:
                    if tool.name == tool_name:
                        try:
                            if hasattr(tool, 'ainvoke'):
                                tool_result = await tool.ainvoke(tool_args)
                            elif hasattr(tool, 'invoke'):
                                tool_result = tool.invoke(tool_args)
                            else:
                                tool_result = await tool(**tool_args) if asyncio.iscoroutinefunction(tool) else tool(**tool_args)
                            break
                        except Exception as e:
                            error_type = type(e).__name__
                            error_msg = str(e)
                            logger.error(
                                f"执行工具 '{tool_name}' 时出错：{error_type}: {error_msg}",
                                exc_info=True
                            )
                            # 给出更易读的错误信息
                            if "timeout" in error_msg.lower() or "timed out" in error_msg.lower():
                                tool_result = f"工具 '{tool_name}' 执行超时。操作耗时过长，请重试或检查网络连接。"
                            elif "connection" in error_msg.lower() or "network" in error_msg.lower():
                                tool_result = f"工具 '{tool_name}' 因网络问题失败。请检查网络连接后重试。"
                            elif "permission" in error_msg.lower() or "access" in error_msg.lower():
                                tool_result = f"工具 '{tool_name}' 因权限不足而失败。请检查 API key 或访问凭证。"
                            else:
                                tool_result = f"工具 '{tool_name}' 发生错误：{error_msg}。更多细节请查看日志。"
                
                # 将工具结果加入对话
                tool_message = ToolMessage(content=str(tool_result), tool_call_id=tool_id)
                lc_messages.append(tool_message)
                
                # 加入元数据
                tool_calls_metadata.append({
                    "tool": tool_name,
                    "args": tool_args,
                    "call_id": tool_id,
                    "result": str(tool_result)[:200] + "..." if len(str(tool_result)) > 200 else str(tool_result)
                })
            
            # 工具执行完后，获取 LLM 的最终响应
            logger.info("工具执行完毕，正在获取 LLM 的最终响应")
            final_response = await llm_with_tools.ainvoke(lc_messages)
             
            # 若提供了回调则统计成本
            _track_response_cost(
                llm_provider=llm_provider,
                model=model,
                input_payload=lc_messages,
                response_message=final_response,
                request_options=provider_kwargs,
                cost_callback=cost_callback,
            )
             
            return final_response.content, tool_calls_metadata
         
        else:
            # 没有工具调用，直接返回普通响应
            return response.content, []
        
    except Exception as e:
        error_type = type(e).__name__
        error_msg = str(e)
        logger.error(
            f"工具调用聊天补全时出错：{error_type}: {error_msg}",
            exc_info=True
        )
        logger.info("回退到不带工具的普通聊天补全")
        
        # 回退到不带工具的普通聊天补全
        response = await create_chat_completion(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            llm_provider=llm_provider,
            llm_kwargs=llm_kwargs,
            cost_callback=cost_callback,
            websocket=websocket,
            **kwargs
        )
        return response, []


def create_search_tool(search_function: Callable[[str], Dict]) -> Callable:
    """
    创建一个标准化的搜索工具，供开启工具调用的聊天补全使用。
    
    Args:
        search_function: 接收查询字符串并返回搜索结果的函数
        
    Returns:
        用 @tool 装饰的 LangChain 工具函数
    """
    @tool
    def search_tool(query: str) -> str:
        """Search for current events or online information when you need new knowledge that doesn't exist in the current context"""
        try:
            results = search_function(query)
            if results and 'results' in results:
                search_content = f"Search results for '{query}':\n\n"
                for result in results['results'][:5]:
                    search_content += f"Title: {result.get('title', '')}\n"
                    search_content += f"Content: {result.get('content', '')[:300]}...\n"
                    search_content += f"URL: {result.get('url', '')}\n\n"
                return search_content
            else:
                return f"未找到与 {query} 相关的搜索结果"
        except Exception as e:
            error_type = type(e).__name__
            error_msg = str(e)
            logger.error(
                f"搜索工具出错：{error_type}: {error_msg}",
                exc_info=True
            )
            # 根据错误类型给出有针对性的提示
            if "api" in error_msg.lower() or "key" in error_msg.lower():
                return f"搜索失败：API key 有问题。请确认搜索 API 凭证配置正确。"
            elif "timeout" in error_msg.lower() or "timed out" in error_msg.lower():
                return f"搜索超时。请求耗时过长，请换个查询重试。"
            elif "rate limit" in error_msg.lower() or "quota" in error_msg.lower():
                return f"搜索触发限流。请稍后再试。"
            else:
                return f"搜索发生错误：{error_msg}。请检查搜索提供商配置。"
    
    return search_tool


def create_custom_tool(
    name: str,
    description: str, 
    function: Callable,
    parameter_schema: Optional[Dict] = None
) -> Callable:
    """
    创建一个自定义工具，供开启工具调用的聊天补全使用。
    
    Args:
        name: 工具名称
        description: 工具功能描述
        function: 实际执行的函数
        parameter_schema: 可选的函数参数 schema
        
    Returns:
        用 @tool 装饰的 LangChain 工具函数
    """
    @tool
    def custom_tool(*args, **kwargs) -> str:
        try:
            result = function(*args, **kwargs)
            return str(result) if result is not None else "工具执行成功"
        except Exception as e:
            error_type = type(e).__name__
            error_msg = str(e)
            logger.error(
                f"自定义工具 '{name}' 出错：{error_type}: {error_msg}",
                exc_info=True
            )
            # 给出有信息量但不暴露内部细节的错误提示
            if "validation" in error_msg.lower() or "invalid" in error_msg.lower():
                return f"工具 '{name}' 收到无效输入。请检查参数后重试。"
            elif "not found" in error_msg.lower() or "missing" in error_msg.lower():
                return f"工具 '{name}' 未能找到所需资源。请确认输入数据正确。"
            else:
                return f"工具 '{name}' 发生错误：{error_msg}。请检查工具配置。"
    
    # 设置工具元数据
    custom_tool.name = name
    custom_tool.description = description
    
    return custom_tool


# 常见工具模式的工具函数
def get_available_providers_with_tools() -> List[str]:
    """
    获取支持工具调用的 LLM 提供商列表。
    
    Returns:
        支持函数调用的提供商名称列表
    """
    # 以下是已知在 LangChain 中支持函数调用的提供商
    return [
        "openai",
        "anthropic", 
        "google_genai",
        "azure_openai",
        "fireworks",
        "groq",
        # 注意：随着更多提供商支持函数调用，该列表可能扩展
    ]


def supports_tools(provider: str) -> bool:
    """
    检查给定提供商是否支持工具调用。
    
    Args:
        provider: LLM 提供商名称
        
    Returns:
        提供商支持工具时返回 True，否则返回 False
    """
    return provider in get_available_providers_with_tools()
