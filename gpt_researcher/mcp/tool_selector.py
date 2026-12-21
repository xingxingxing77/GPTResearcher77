"""
MCP 工具选择模块

通过 LLM 分析实现智能的工具选择。
"""
import logging
from typing import List, Any

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class _SelectedTool(BaseModel):
    index: int
    reason: str = ""
    relevance_score: float = 0.0


class _ToolSelection(BaseModel):
    selected_tools: List[_SelectedTool] = Field(default_factory=list)
    selection_reasoning: str = ""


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

    def _get_gateway(self):
        from ..tools.model_gateway import ModelGateway

        researcher = self.researcher
        gateway = getattr(researcher, "gateway", None) if researcher is not None else None
        if isinstance(gateway, ModelGateway):
            if gateway.cost_callback is None and researcher is not None and hasattr(researcher, "add_costs"):
                gateway.bind_cost(researcher.add_costs)
            return gateway
        gateway = ModelGateway(self.cfg, events=None)
        if researcher is not None and hasattr(researcher, "add_costs"):
            gateway.bind_cost(researcher.add_costs)
        return gateway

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
        from ..tools.model_gateway import ModelTier
        
        # 构造智能工具选择的提示词
        prompt = PromptFamily.generate_mcp_tool_selection_prompt(query, tools_info, max_tools)

        try:
            gateway = self._get_gateway()
            outcome = await gateway.json(
                ModelTier.STRATEGIC,
                [{"role": "user", "content": prompt}],
                purpose="mcp.tool_selection",
                schema=_ToolSelection,
                temperature=0.0,  # 低温以保证工具选择稳定
                model=getattr(self.cfg, "strategic_llm_model", None),
                llm_provider=getattr(self.cfg, "strategic_llm_provider", None),
                llm_kwargs=getattr(self.cfg, "llm_kwargs", None),
            )
            if not outcome.ok or not isinstance(outcome.data, _ToolSelection):
                logger.warning("LLM 未返回合法的工具选择结果，使用回退方案")
                return self._fallback_tool_selection(all_tools, max_tools)

            selection_result = outcome.data
            selected_tools = []
            for tool_selection in selection_result.selected_tools:
                tool_index = tool_selection.index
                if tool_index is not None and 0 <= tool_index < len(all_tools):
                    selected_tools.append(all_tools[tool_index])
                    logger.info(
                        f"已选中工具 '{getattr(all_tools[tool_index], 'name', '')}'"
                        f"（得分：{tool_selection.relevance_score}）：{tool_selection.reason}"
                    )
            
            if len(selected_tools) == 0:
                logger.warning("LLM 未选中任何工具，使用回退选择")
                return self._fallback_tool_selection(all_tools, max_tools)
            
            # 记录整体选择理由
            selection_reasoning = selection_result.selection_reasoning or "未提供理由"
            logger.info(f"LLM 选择策略：{selection_reasoning}")
            
            logger.info(f"LLM 为研究选中了 {len(selected_tools)} 个工具")
            return selected_tools
            
        except Exception as e:
            logger.error(f"LLM 工具选择出错：{e}")
            logger.warning("回退到基于模式的选择")
            return self._fallback_tool_selection(all_tools, max_tools)

    async def _call_llm_for_tool_selection(self, prompt: str) -> str:
        """
        复用统一模型入口调用 LLM 进行工具选择（文本响应）。
        
        Args:
            prompt (str): 发给 LLM 的提示词。
            
        Returns:
            str: 生成的文本响应。
        """
        if not self.cfg:
            logger.warning("没有可用于 LLM 调用的配置")
            return ""
            
        try:
            from ..tools.model_gateway import ModelTier

            # 为 LLM 创建消息
            messages = [{"role": "user", "content": prompt}]

            # 使用战略 LLM 进行工具选择（推理更复杂）
            gateway = self._get_gateway()
            outcome = await gateway.text(
                ModelTier.STRATEGIC,
                messages,
                purpose="mcp.tool_selection",
                model=self.cfg.strategic_llm_model,
                temperature=0.0,  # 低温以保证工具选择稳定
                llm_provider=self.cfg.strategic_llm_provider,
                llm_kwargs=self.cfg.llm_kwargs,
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
