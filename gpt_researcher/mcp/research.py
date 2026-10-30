"""
MCP 研究执行技能

作为技能组件，使用选中的 MCP 工具执行研究。
"""
import asyncio
import logging
from typing import List, Dict, Any

logger = logging.getLogger(__name__)


class MCPResearchSkill:
    """
    使用选中的 MCP 工具执行研究。
    
    职责：
    - 通过 LLM 与已绑定工具执行研究
    - 将工具结果整理为标准格式
    - 管理工具执行与错误处理
    """

    def __init__(self, cfg, researcher=None):
        """
        初始化 MCP 研究技能。
        
        Args:
            cfg: 包含 LLM 设置的配置对象
            researcher: 用于成本统计的研究者实例
        """
        self.cfg = cfg
        self.researcher = researcher

    """
    MCP 研究的执行阶段：把选中的工具绑定到战略 LLM，发一次研究提示词，
    执行模型在本轮请求的所有工具调用，再把每条工具结果格式化成搜索结果。
    它只跑一轮工具调用，不做「调用→再推理→再调用」的循环；随后还会把
    LLM 本次的文本分析作为一条 href=mcp://llm_analysis 的结果一起返回。
    调用方是 MCPRetriever.search_async 的阶段 3。
    """
    async def conduct_research_with_tools(self, query: str, selected_tools: List) -> List[Dict[str, str]]:
        """
        执行一轮 MCP 工具调用，并把 LLM 分析一并作为结果返回。
        
        Args:
            query: 研究查询
            selected_tools: 选中的 MCP 工具列表
            
        Returns:
            List[Dict[str, str]]: 标准格式的研究结果
        """
        if not selected_tools:
            logger.warning("没有可用于研究的工具")
            return []
            
        logger.info(f"正使用 {len(selected_tools)} 个选中的工具开展研究")
        
        try:
            from ..llm_provider.generic.base import GenericLLMProvider
            
            # 使用配置创建 LLM 提供商
            provider_kwargs = {
                'model': self.cfg.strategic_llm_model,
                **self.cfg.llm_kwargs
            }
            
            llm_provider = GenericLLMProvider.from_provider(
                self.cfg.strategic_llm_provider, 
                **provider_kwargs
            )
            
            # 将工具绑定到 LLM
            llm_with_tools = llm_provider.llm.bind_tools(selected_tools)
            
            # 在此导入以避免循环依赖
            from ..prompts import PromptFamily
            
            # 构造研究提示词
            research_prompt = PromptFamily.generate_mcp_research_prompt(query, selected_tools)

            # 创建消息
            messages = [{"role": "user", "content": research_prompt}]
            
            # 使用工具调用 LLM
            logger.info("LLM 正使用已绑定的工具开展研究……")
            response = await llm_with_tools.ainvoke(messages)
            
            # 处理工具调用与结果
            research_results = []
            
            # 检查 LLM 是否发起了工具调用
            if hasattr(response, 'tool_calls') and response.tool_calls:
                logger.info(f"LLM 发起了 {len(response.tool_calls)} 次工具调用")
                
                # 逐个处理工具调用
                for i, tool_call in enumerate(response.tool_calls, 1):
                    tool_name = tool_call.get("name", "unknown")
                    tool_args = tool_call.get("args", {})
                    
                    logger.info(f"正在执行工具 {i}/{len(response.tool_calls)}：{tool_name}")
                    
                    # 记录工具参数，保持透明
                    if tool_args:
                        args_str = ", ".join([f"{k}={v}" for k, v in tool_args.items()])
                        logger.debug(f"工具参数：{args_str}")
                    
                    try:
                        # 按名称查找工具
                        tool = next((t for t in selected_tools if t.name == tool_name), None)
                        if not tool:
                            logger.warning(f"选中的工具中未找到 {tool_name}")
                            continue
                        
                        # 执行工具
                        if hasattr(tool, 'ainvoke'):
                            result = await tool.ainvoke(tool_args)
                        elif hasattr(tool, 'invoke'):
                            result = tool.invoke(tool_args)
                        else:
                            result = await tool(tool_args) if asyncio.iscoroutinefunction(tool) else tool(tool_args)
                        
                        # 记录工具实际返回内容，便于排查
                        if result:
                            result_preview = str(result)[:500] + "..." if len(str(result)) > 500 else str(result)
                            logger.debug(f"工具 {tool_name} 响应片段：{result_preview}")
                            
                            # 处理结果
                            formatted_results = self._process_tool_result(tool_name, result)
                            research_results.extend(formatted_results)
                            logger.info(f"工具 {tool_name} 返回 {len(formatted_results)} 条格式化结果")
                            
                            # 记录每条格式化结果的细节
                            for j, formatted_result in enumerate(formatted_results):
                                title = formatted_result.get("title", "无标题")
                                content_preview = formatted_result.get("body", "")[:200] + "..." if len(formatted_result.get("body", "")) > 200 else formatted_result.get("body", "")
                                logger.debug(f"结果 {j+1}：'{title}' - 内容：{content_preview}")
                        else:
                            logger.warning(f"工具 {tool_name} 返回空结果")
                            
                    except Exception as e:
                        logger.error(f"执行工具 {tool_name} 时出错：{e}")
                        continue
                        
            # 同时把 LLM 自身的分析/响应作为一条结果
            if hasattr(response, 'content') and response.content:
                llm_analysis = {
                    "title": f"LLM 分析：{query}",
                    "href": "mcp://llm_analysis",
                    "body": response.content
                }
                research_results.append(llm_analysis)
                
                # 记录 LLM 分析内容
                analysis_preview = response.content[:300] + "..." if len(response.content) > 300 else response.content
                logger.debug(f"LLM 分析：{analysis_preview}")
                logger.info("已将 LLM 分析加入结果")
            
            logger.info(f"研究完成，共获得 {len(research_results)} 条结果")
            return research_results
            
        except Exception as e:
            logger.error(f"使用工具的 LLM 研究出错：{e}")
            return []

    def _process_tool_result(self, tool_name: str, result: Any) -> List[Dict[str, str]]:
        """
        将工具结果整理为搜索结果格式。
        
        Args:
            tool_name: 产生该结果的工具名称
            result: 工具返回结果
            
        Returns:
            List[Dict[str, str]]: 格式化后的搜索结果
        """
        search_results = []
        
        try:
            # 1) 优先处理带 structured_content/content 的 MCP 结果封装
            if isinstance(result, dict) and ("structured_content" in result or "content" in result):
                search_results = []
                # 存在 structured_content 时优先使用
                structured = result.get("structured_content")
                if isinstance(structured, dict):
                    items = structured.get("results")
                    if isinstance(items, list):
                        for i, item in enumerate(items):
                            if isinstance(item, dict):
                                search_results.append({
                                    "title": item.get("title", f"Result from {tool_name} #{i+1}"),
                                    "href": item.get("href", item.get("url", f"mcp://{tool_name}/{i}")),
                                    "body": item.get("body", item.get("content", str(item)))
                                })
                    # 若没有 items 数组但 structured 是字典，则按单条处理
                    elif isinstance(structured, dict):
                        search_results.append({
                            "title": structured.get("title", f"Result from {tool_name}"),
                            "href": structured.get("href", structured.get("url", f"mcp://{tool_name}")),
                            "body": structured.get("body", structured.get("content", str(structured)))
                        })
                # 没有结果时回退到 content（MCP 规范：{type: text, text: ...} 列表）
                if not search_results:
                    content_field = result.get("content")
                    if isinstance(content_field, list):
                        texts = []
                        for part in content_field:
                            if isinstance(part, dict):
                                if part.get("type") == "text" and isinstance(part.get("text"), str):
                                    texts.append(part["text"])
                                elif "text" in part:
                                    texts.append(str(part.get("text")))
                                else:
                                    # 无法识别的片段，转为字符串
                                    texts.append(str(part))
                            else:
                                texts.append(str(part))
                        body_text = "\n\n".join([t for t in texts if t])
                    elif isinstance(content_field, str):
                        body_text = content_field
                    else:
                        body_text = str(result)
                    search_results.append({
                        "title": f"Result from {tool_name}",
                        "href": f"mcp://{tool_name}",
                        "body": body_text,
                    })
                return search_results

            # 2) 若结果本身是列表，则逐项处理
            if isinstance(result, list):
                # 结果已是列表，逐项处理
                for i, item in enumerate(result):
                    if isinstance(item, dict):
                        # 含必需字段时直接使用
                        if "title" in item and ("content" in item or "body" in item):
                            search_result = {
                                "title": item.get("title", ""),
                                "href": item.get("href", item.get("url", f"mcp://{tool_name}/{i}")),
                                "body": item.get("body", item.get("content", str(item))),
                            }
                            search_results.append(search_result)
                        else:
                            # 用通用标题构造一条搜索结果
                            search_result = {
                                "title": f"Result from {tool_name}",
                                "href": f"mcp://{tool_name}/{i}",
                                "body": str(item),
                            }
                            search_results.append(search_result)
            # 3) 若结果是字典（非 MCP 封装），作为单条搜索结果
            elif isinstance(result, dict):
                # 结果是字典时，作为单条搜索结果
                search_result = {
                    "title": result.get("title", f"Result from {tool_name}"),
                    "href": result.get("href", result.get("url", f"mcp://{tool_name}")),
                    "body": result.get("body", result.get("content", str(result))),
                }
                search_results.append(search_result)
            else:
                # 其他类型统一转为字符串，作为单条搜索结果
                search_result = {
                    "title": f"Result from {tool_name}",
                    "href": f"mcp://{tool_name}",
                    "body": str(result),
                }
                search_results.append(search_result)
                
        except Exception as e:
            logger.error(f"处理来自 {tool_name} 的工具结果时出错：{e}")
            # 回退：构造一条基础结果
            search_result = {
                "title": f"Result from {tool_name}",
                "href": f"mcp://{tool_name}",
                "body": str(result),
            }
            search_results.append(search_result)
        
        return search_results 