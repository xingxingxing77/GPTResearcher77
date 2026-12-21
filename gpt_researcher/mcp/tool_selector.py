"""
MCP 工具选择模块

通过 LLM 分析实现智能的工具选择。
"""
import asyncio
import json
import logging
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)


class MCPToolSelector:
    """
    通过 LLM 分析实现 MCP 工具的智能选择。
    
    职责：
    - 使用 LLM 分析可用工具
    - 为查询挑选最相关的工具
    - 提供回退选择机制
    """

    def __init__(self, cfg, researcher=None):
        """
        初始化工具选择器。
        
        Args:
            cfg: 包含 LLM 设置的配置对象
            researcher: 用于成本统计的研究者实例
        """
        self.cfg = cfg
        self.researcher = researcher

    async def select_relevant_tools(self, query: str, all_tools: List, max_tools: int = 3) -> List:
        """
        使用 LLM 为研究查询挑选最相关的工具。
        
        Args:
            query: 研究查询
            all_tools: 所有可用工具的列表
            max_tools: 最多选择的工具数量（默认 3）
            
        Returns:
            List: 与查询最相关的选中工具
        """
        if not all_tools:
            return []

        if len(all_tools) < max_tools:
            max_tools = len(all_tools)
            
        logger.info(f"正使用 LLM 从 {len(all_tools)} 个可用工具中挑选最相关的 {max_tools} 个")
        
        # 为 LLM 分析构造工具描述
        tools_info = []
        for i, tool in enumerate(all_tools):
            tool_info = {
                "index": i,
                "name": tool.name,
                "description": tool.description or "暂无描述"
            }
            tools_info.append(tool_info)
        
        # 在此导入以避免循环依赖
        from ..prompts import PromptFamily
        
        # 构造智能工具选择的提示词
        prompt = PromptFamily.generate_mcp_tool_selection_prompt(query, tools_info, max_tools)

        try:
            # 调用 LLM 进行工具选择
            response = await self._call_llm_for_tool_selection(prompt)
            
            if not response:
                logger.warning("LLM 未返回工具选择结果，使用回退方案")
                return self._fallback_tool_selection(all_tools, max_tools)
            
            # 记录 LLM 响应的片段，便于排查
            response_preview = response[:500] + "..." if len(response) > 500 else response
            logger.debug(f"LLM 工具选择响应：{response_preview}")
            
            # 解析 LLM 响应
            try:
                selection_result = json.loads(response)
            except json.JSONDecodeError:
                # 尝试从响应中提取 JSON
                import re
                json_match = re.search(r"\{.*\}", response, re.DOTALL)
                if json_match:
                    try:
                        selection_result = json.loads(json_match.group(0))
                    except json.JSONDecodeError:
                        logger.warning("无法解析提取出的 JSON，使用回退方案")
                        return self._fallback_tool_selection(all_tools, max_tools)
                else:
                    logger.warning("LLM 响应中未找到 JSON，使用回退方案")
                    return self._fallback_tool_selection(all_tools, max_tools)
            
            selected_tools = []
            
            # 处理选中的工具
            for tool_selection in selection_result.get("selected_tools", []):
                tool_index = tool_selection.get("index")
                tool_name = tool_selection.get("name", "")
                reason = tool_selection.get("reason", "")
                relevance_score = tool_selection.get("relevance_score", 0)
                
                if tool_index is not None and 0 <= tool_index < len(all_tools):
                    selected_tools.append(all_tools[tool_index])
                    logger.info(f"已选中工具 '{tool_name}'（得分：{relevance_score}）：{reason}")
            
            if len(selected_tools) == 0:
                logger.warning("LLM 未选中任何工具，使用回退选择")
                return self._fallback_tool_selection(all_tools, max_tools)
            
            # 记录整体选择理由
            selection_reasoning = selection_result.get("selection_reasoning", "未提供理由")
            logger.info(f"LLM 选择策略：{selection_reasoning}")
            
            logger.info(f"LLM 为研究选中了 {len(selected_tools)} 个工具")
            return selected_tools
            
        except Exception as e:
            logger.error(f"LLM 工具选择出错：{e}")
            logger.warning("回退到基于模式的选择")
            return self._fallback_tool_selection(all_tools, max_tools)

    async def _call_llm_for_tool_selection(self, prompt: str) -> str:
        """
        复用 create_chat_completion 调用 LLM 进行工具选择。
        
        Args:
            prompt (str): 发给 LLM 的提示词。
            
        Returns:
            str: 生成的文本响应。
        """
        if not self.cfg:
            logger.warning("没有可用于 LLM 调用的配置")
            return ""
            
        try:
            from ..tools.model_gateway import ModelGateway, ModelTier

            # 为 LLM 创建消息
            messages = [{"role": "user", "content": prompt}]

            # 使用战略 LLM 进行工具选择（推理更复杂）
            gateway = ModelGateway(self.cfg, events=None)
            outcome = await gateway.text(
                ModelTier.STRATEGIC,
                messages,
                purpose="mcp.tool_selection",
                model=self.cfg.strategic_llm_model,
                temperature=0.0,  # 低温以保证工具选择稳定
                llm_provider=self.cfg.strategic_llm_provider,
                max_tokens=4000,
                llm_kwargs=self.cfg.llm_kwargs,
                cost_callback=self.researcher.add_costs if self.researcher and hasattr(self.researcher, 'add_costs') else None,
            )
            if not outcome.ok:
                logger.error(
                    f"调用 LLM 进行工具选择时出错：{outcome.error_type or outcome.reason}"
                )
                return ""
            return outcome.text
        except Exception as e:
            logger.error(f"调用 LLM 进行工具选择时出错：{e}")
            return ""

    def _fallback_tool_selection(self, all_tools: List, max_tools: int) -> List:
        """
        LLM 选择失败时，基于模式匹配的回退选择。
        
        Args:
            all_tools: 所有可用工具的列表
            max_tools: 最多选择的工具数量
            
        Returns:
            List: 选中的工具
        """
        # 定义与研究相关工具的模式
        research_patterns = [
            'search', 'get', 'read', 'fetch', 'find', 'list', 'query', 
            'lookup', 'retrieve', 'browse', 'view', 'show', 'describe'
        ]
        
        scored_tools = []
        
        for tool in all_tools:
            tool_name = tool.name.lower()
            tool_description = (tool.description or "").lower()
            
            # 基于模式匹配计算相关性得分
            score = 0
            for pattern in research_patterns:
                if pattern in tool_name:
                    score += 3
                if pattern in tool_description:
                    score += 1
            
            if score > 0:
                scored_tools.append((tool, score))
        
        # 按得分排序并取前若干个
        scored_tools.sort(key=lambda x: x[1], reverse=True)
        selected_tools = [tool for tool, score in scored_tools[:max_tools]]
        
        for i, (tool, score) in enumerate(scored_tools[:max_tools]):
            logger.info(f"回退选择第 {i+1} 个工具：{tool.name}（得分：{score}）")
        
        return selected_tools 