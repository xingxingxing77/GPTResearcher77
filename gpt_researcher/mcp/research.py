"""
MCP 研究执行技能

作为技能组件，使用选中的 MCP 工具执行研究。
"""
import logging
from typing import List, Dict

from ..tools.adapters.mcp import McpLoopTool
from ..tools.contract import ToolStatus, normalize_tool_payload
from ..tools.executor import RunContext, ToolExecutor
from ..tools.model_gateway import ModelGateway, ModelTier
from ..tools.tool_loop import run_tool_loop

logger = logging.getLogger(__name__)


class MCPResearchSkill:
    """
    使用选中的 MCP 工具执行研究。
    
    职责：
    - 通过统一的工具循环与已绑定工具执行研究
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

    def _get_gateway(self) -> ModelGateway:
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

    def _run_context(self) -> RunContext:
        if self.researcher is not None:
            ctx = RunContext.from_researcher(self.researcher)
            if ctx.cfg is None:
                ctx.cfg = self.cfg
            return ctx
        return RunContext(cfg=self.cfg)

    async def conduct_research_with_tools(self, query: str, selected_tools: List) -> List[Dict[str, str]]:
        """
        通过统一工具循环执行一轮 MCP 工具调用，只返回工具产出的结果条目。
        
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
            # 在此导入以避免循环依赖
            from ..prompts import PromptFamily

            research_prompt = PromptFamily.generate_mcp_research_prompt(query, selected_tools)
            loop_tools = [McpLoopTool(tool) for tool in selected_tools]
            loop_result = await run_tool_loop(
                self._get_gateway(),
                ToolExecutor(None),
                self._run_context(),
                messages=[{"role": "user", "content": research_prompt}],
                tools=loop_tools,
                max_rounds=1,
                purpose="mcp.research",
                tier=ModelTier.STRATEGIC,
                finalize_without_tools=False,
            )

            research_results: List[Dict[str, str]] = []
            for round_ in loop_result.rounds:
                for call, result in zip(round_.calls, round_.results):
                    tool_name = call.get("name", "unknown")
                    if result.status is ToolStatus.OK:
                        if result.raw:
                            formatted_results = normalize_tool_payload(tool_name, result.raw)
                            research_results.extend(formatted_results)
                            logger.info(f"工具 {tool_name} 返回 {len(formatted_results)} 条格式化结果")
                        else:
                            logger.warning(f"工具 {tool_name} 返回空结果")
                    else:
                        logger.error(
                            f"执行工具 {tool_name} 时出错：{result.error or result.status.value}"
                        )

            logger.info(f"研究完成，共获得 {len(research_results)} 条结果")
            return research_results

        except Exception as e:
            logger.error(f"使用工具的 LLM 研究出错：{e}")
            return []
